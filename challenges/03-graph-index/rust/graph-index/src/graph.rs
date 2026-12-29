//! The in-memory graph and its rounds.
//!
//! One thread per CPU the process may use (`available_parallelism`) lives as long as the graph
//! runs. Each round is the four steps of SPEC.md section 5, with a barrier after each. In every
//! step the threads take work from a shared counter:
//!
//! 1. Walks: chunks of operations. The other operations are sorted by partition for later.
//! 2. Nodes, 3. Edges, 4. Eviction: whole partitions. A partition's LRU list and outgoing edges
//!    are changed only by the thread that took it. Removing a node or adding an edge also
//!    changes nodes of other partitions, under the lock in each node.

use std::sync::atomic::{AtomicUsize, Ordering::Relaxed};
use std::sync::{Arc, Barrier, Mutex, MutexGuard, PoisonError, RwLock, RwLockReadGuard};
use std::time::Instant;
use std::{array, mem, thread};

use graph_core::{Action, BUCKETS, Op, PARTITIONS, Rng, bucket, fold, fold_bytes, mix, version};
use hashbrown::HashMap;

use crate::node::{Lru, Node, first_use};

/// Operations a thread takes at a time.
const CHUNK: usize = 256;

/// The command line of SPEC.md section 1.
#[derive(Clone, Copy)]
pub struct Config {
    pub seed: u64,
    pub nodes: u32,
    pub ttl: u32,
    pub ops: u32,
}

#[derive(Clone, Copy, Default, Debug, PartialEq, Eq)]
pub struct Counters {
    pub walks: u64,
    pub missed: u64,
    pub visited: u64,
    pub created: u64,
    pub updated: u64,
    pub deleted: u64,
    pub linked: u64,
    pub unlinked: u64,
    pub expired: u64,
    pub evicted: u64,
}

impl Counters {
    fn add(&mut self, o: &Self) {
        self.walks += o.walks;
        self.missed += o.missed;
        self.visited += o.visited;
        self.created += o.created;
        self.updated += o.updated;
        self.deleted += o.deleted;
        self.linked += o.linked;
        self.unlinked += o.unlinked;
        self.expired += o.expired;
        self.evicted += o.evicted;
    }
}

type Index = HashMap<u64, Arc<Node>>;
type Update = (u32, Op);

#[derive(Default)]
struct Partition {
    lru: Lru,
    /// `(id, version)` of puts by the round they expire in, modulo its length.
    expiring: Vec<Vec<(u64, u64)>>,
    // Scratch for the current round.
    updates: Vec<Update>,
    created: Vec<(Arc<Node>, Rng)>,
    used: Vec<Arc<Node>>,
}

/// What a walk returns to its caller.
struct Walked {
    version: u64,
    path: Vec<(u64, u64)>,
    payload: Box<[u8]>,
}

/// What one thread's step 1 found for one partition.
#[derive(Default)]
struct Found {
    node_ops: Vec<Update>,
    edge_ops: Vec<Update>,
    used: Vec<Arc<Node>>,
}

#[repr(align(128))] // so that two workers never write to the same cache line
struct Worker {
    count: Counters,
    sum: u64,
    latencies: Box<[u64]>,
    walked: Vec<Walked>,
}

pub struct Graph {
    config: Config,
    ids: u64,
    capacity: usize,
    round: u32,
    /// Apart from the partitions, so that threads can look up nodes anywhere while they own one.
    index: Vec<RwLock<Index>>,
    parts: Vec<Mutex<Partition>>,
    /// By worker, then partition.
    found: Vec<[Mutex<Found>; PARTITIONS]>,
    workers: Vec<Worker>,
}

fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex.lock().unwrap_or_else(PoisonError::into_inner)
}

fn partition_of(id: u64) -> usize {
    (id % PARTITIONS as u64) as usize
}

/// All partitions' maps, locked for reading during a step that changes none of them.
struct Lookup<'a>(Vec<RwLockReadGuard<'a, Index>>);

impl Lookup<'_> {
    fn find(&self, id: u64) -> Option<&Arc<Node>> {
        self.0[partition_of(id)].get(&id)
    }
}

/// Describes all rounds so far and the graph they left.
#[derive(Debug, PartialEq, Eq)]
pub struct Totals {
    pub checksum: u64,
    pub nodes: u64,
    pub edges: u64,
    pub count: Counters,
}

impl Graph {
    pub fn new(config: Config) -> Self {
        let threads = thread::available_parallelism().map_or(1, usize::from);
        let capacity = config.nodes as usize / PARTITIONS;
        let part = || Partition {
            expiring: (0..=config.ttl).map(|_| Vec::new()).collect(),
            ..Partition::default()
        };
        Self {
            config,
            ids: u64::from(config.nodes) + u64::from(config.nodes) / 4,
            capacity,
            round: 0,
            index: (0..PARTITIONS)
                .map(|_| RwLock::new(HashMap::with_capacity(capacity)))
                .collect(),
            parts: (0..PARTITIONS).map(|_| Mutex::new(part())).collect(),
            found: (0..threads)
                .map(|_| array::from_fn(|_| Mutex::default()))
                .collect(),
            workers: (0..threads)
                .map(|_| Worker {
                    count: Counters::default(),
                    sum: 0,
                    latencies: vec![0; BUCKETS].into(),
                    walked: Vec::new(),
                })
                .collect(),
        }
    }

    /// Runs round 0, then lets go of its oversized scratch space.
    pub fn load(&mut self) {
        let Config {
            seed, nodes, ttl, ..
        } = self.config;
        self.run_rounds(1, nodes, &|_, i| graph_core::load_op(seed, ttl, i));
        for found in self.found.iter().flatten() {
            *lock(found) = Found::default();
        }
        for part in &self.parts {
            let mut part = lock(part);
            (part.updates, part.created, part.used) = Default::default();
        }
    }

    /// Runs the next rounds.
    pub fn run(&mut self, rounds: u32) {
        let (Config { seed, ttl, ops, .. }, ids) = (self.config, self.ids);
        self.run_rounds(rounds, ops, &|round, i| {
            graph_core::round_op(seed, ids, ttl, round, i)
        });
    }

    fn run_rounds(&mut self, rounds: u32, ops: u32, source: &(impl Fn(u32, u32) -> Op + Sync)) {
        let mut workers = mem::take(&mut self.workers);
        let steps = Steps {
            graph: self,
            ops: ops as usize,
            source,
            barrier: Barrier::new(workers.len()),
            next: array::from_fn(|_| AtomicUsize::new(0)),
        };
        let first = self.round;
        thread::scope(|scope| {
            for (number, worker) in workers.iter_mut().enumerate() {
                let steps = &steps;
                scope.spawn(move || {
                    for round in first..first + rounds {
                        steps.run_round(worker, number, round);
                    }
                });
            }
        });
        self.workers = workers;
        self.round += rounds;
    }

    /// Forgets the walks timed so far.
    pub fn reset_latencies(&mut self) {
        for worker in &mut self.workers {
            worker.latencies.fill(0);
        }
    }

    /// The number of walks in each latency bucket.
    pub fn latencies(&self) -> Vec<u64> {
        (0..BUCKETS)
            .map(|b| self.workers.iter().map(|w| w.latencies[b]).sum())
            .collect()
    }

    pub fn totals(&self) -> Totals {
        let next = AtomicUsize::new(0);
        let scan = || {
            let (mut sum, mut nodes, mut edges) = (0_u64, 0, 0);
            loop {
                let number = next.fetch_add(1, Relaxed);
                let Some(part) = self.parts.get(number) else {
                    return (sum, nodes, edges);
                };
                let mut h = mix(number as u64);
                let mut at = lock(part).lru.head.clone();
                while let Some(node) = at {
                    let state = node.read();
                    for word in [
                        node.id,
                        state.version,
                        node.used.load(Relaxed).into(),
                        state.incoming.len() as u64,
                    ] {
                        h = fold(h, word);
                    }
                    h = fold_bytes(h, &state.payload);
                    for edge in &state.out {
                        h = fold(fold(h, edge.to.id), edge.weight.into());
                    }
                    nodes += 1;
                    edges += state.out.len() as u64;
                    at = state.next.clone();
                }
                sum = sum.wrapping_add(h);
            }
        };
        let mut totals = Totals {
            checksum: 0,
            nodes: 0,
            edges: 0,
            count: Counters::default(),
        };
        thread::scope(|scope| {
            let threads: Vec<_> = self.workers.iter().map(|_| scope.spawn(scan)).collect();
            for thread in threads {
                let (sum, nodes, edges) = thread
                    .join()
                    .unwrap_or_else(|e| std::panic::resume_unwind(e));
                totals.checksum = totals.checksum.wrapping_add(sum);
                totals.nodes += nodes;
                totals.edges += edges;
            }
        });
        for worker in &self.workers {
            totals.checksum = totals.checksum.wrapping_add(worker.sum);
            totals.count.add(&worker.count);
        }
        totals
    }
}

/// The steps of a round, shared by all threads.
struct Steps<'a, S> {
    graph: &'a Graph,
    ops: usize,
    source: &'a S,
    barrier: Barrier,
    /// The next piece of work in each step.
    next: [AtomicUsize; 4],
}

impl<S: Fn(u32, u32) -> Op + Sync> Steps<'_, S> {
    fn run_round(&self, worker: &mut Worker, number: usize, round: u32) {
        self.walks(worker, number, round);
        self.finish(0);
        self.each_partition(1, |part| self.change_nodes(worker, part, round));
        {
            let lookup = self.lookup();
            self.each_partition(2, |part| self.change_edges(worker, part, &lookup));
        }
        self.each_partition(3, |part| self.evict(worker, part, round));
    }

    /// Waits until every thread has finished the step, then makes it ready for the next round.
    fn finish(&self, step: usize) {
        if self.barrier.wait().is_leader() {
            self.next[(step + 3) % 4].store(0, Relaxed);
        }
    }

    fn each_partition(&self, step: usize, mut work: impl FnMut(usize)) {
        loop {
            let part = self.next[step].fetch_add(1, Relaxed);
            if part >= PARTITIONS {
                break;
            }
            work(part);
        }
        self.finish(step);
    }

    fn lookup(&self) -> Lookup<'_> {
        Lookup(
            self.graph
                .index
                .iter()
                .map(|m| m.read().unwrap_or_else(PoisonError::into_inner))
                .collect(),
        )
    }

    // --- Step 1: walks ---

    fn walks(&self, worker: &mut Worker, number: usize, round: u32) {
        let lookup = self.lookup();
        let mut found: Vec<_> = self.graph.found[number].iter().map(lock).collect();
        for found in &mut found {
            found.node_ops.clear();
            found.edge_ops.clear();
        }
        loop {
            let first = self.next[0].fetch_add(CHUNK, Relaxed);
            if first >= self.ops {
                break;
            }
            for i in first as u32..self.ops.min(first + CHUNK) as u32 {
                let op = (self.source)(round, i);
                let found = &mut found[partition_of(op.id)];
                match op.action {
                    Action::Walk { steps } => {
                        let start = Instant::now();
                        worker.walk(&lookup, found, version(round, i), op.id, steps, op.rng);
                        worker.latencies[bucket(start.elapsed().as_nanos() as u64)] += 1;
                    }
                    Action::Put { .. } | Action::Delete => found.node_ops.push((i, op)),
                    Action::Link { .. } | Action::Unlink => found.edge_ops.push((i, op)),
                }
            }
        }
        for walked in worker.walked.drain(..) {
            let mut h = mix(walked.version);
            for &(id, version) in &walked.path {
                h = fold(fold(h, id), version);
            }
            worker.sum = worker.sum.wrapping_add(fold_bytes(h, &walked.payload));
            worker.count.visited += walked.path.len() as u64;
        }
    }

    // --- Step 2: nodes ---

    /// Collects a partition's operations from all threads, in the order of the round.
    fn gather(
        &self,
        updates: &mut Vec<Update>,
        part: usize,
        from: impl Fn(&Found) -> &Vec<Update>,
    ) {
        updates.clear();
        for found in &self.graph.found {
            updates.extend_from_slice(from(&lock(&found[part])));
        }
        updates.sort_unstable_by_key(|u| u.0);
    }

    fn change_nodes(&self, worker: &mut Worker, number: usize, round: u32) {
        let mut guard = lock(&self.graph.parts[number]);
        let part = &mut *guard;
        let mut index = self.graph.index[number]
            .write()
            .unwrap_or_else(PoisonError::into_inner);
        self.gather(&mut part.updates, number, |f| &f.node_ops);
        let mut updates = mem::take(&mut part.updates);
        for (i, op) in updates.drain(..) {
            if let Action::Put { ttl } = op.action {
                part.put(&mut index, worker, round, version(round, i), &op, ttl);
            } else if part.remove(&mut index, op.id) {
                worker.count.deleted += 1;
            }
        }
        part.updates = updates; // keep its memory for the next step
    }

    // --- Step 3: edges ---

    fn change_edges(&self, worker: &mut Worker, number: usize, lookup: &Lookup<'_>) {
        let mut guard = lock(&self.graph.parts[number]);
        let part = &mut *guard;
        for (node, mut rng) in part.created.drain(..) {
            if node.dead.load(Relaxed) {
                continue;
            }
            for _ in 0..4 + rng.below(9) {
                let (to, weight) = (rng.below(self.graph.ids), rng.below(1000) as u32);
                if let Some(to) = lookup.find(to) {
                    node.link(to, weight);
                }
            }
        }
        self.gather(&mut part.updates, number, |f| &f.edge_ops);
        for (_, op) in &part.updates {
            let Some(node) = lookup.find(op.id) else {
                continue;
            };
            if let Action::Link { to, weight } = op.action {
                if lookup.find(to).is_some_and(|to| node.link(to, weight)) {
                    worker.count.linked += 1;
                }
            } else {
                let mut rng = op.rng;
                if node.unlink(|len| rng.below(len as u64) as usize) {
                    worker.count.unlinked += 1;
                }
            }
        }
    }

    // --- Step 4: eviction ---

    fn evict(&self, worker: &mut Worker, number: usize, round: u32) {
        let mut guard = lock(&self.graph.parts[number]);
        let part = &mut *guard;
        let mut index = self.graph.index[number]
            .write()
            .unwrap_or_else(PoisonError::into_inner);
        for found in &self.graph.found {
            part.used.append(&mut lock(&found[number]).used);
        }
        part.used.sort_unstable_by_key(|n| n.id);
        for node in part.used.drain(..) {
            if !node.dead.load(Relaxed) {
                part.lru.remove(&node);
                part.lru.push(&node);
            }
        }

        let slot = round as usize % part.expiring.len();
        for (id, version) in mem::take(&mut part.expiring[slot]) {
            // A later put or a removal makes the entry void.
            if index.get(&id).is_some_and(|n| n.read().version == version) {
                part.remove(&mut index, id);
                worker.count.expired += 1;
            }
        }
        while index.len() > self.graph.capacity {
            let Some(id) = part.lru.head.as_ref().map(|n| n.id) else {
                break;
            };
            part.remove(&mut index, id);
            worker.count.evicted += 1;
        }
    }
}

impl Worker {
    fn walk(
        &mut self,
        lookup: &Lookup<'_>,
        found: &mut Found,
        version: u64,
        id: u64,
        steps: u32,
        mut rng: Rng,
    ) {
        self.count.walks += 1;
        let Some(start) = lookup.find(id) else {
            self.count.missed += 1;
            self.sum = self.sum.wrapping_add(mix(version));
            return;
        };
        if first_use(start, (version >> 32) as u32) {
            found.used.push(Arc::clone(start));
        }
        let mut path = Vec::with_capacity(steps as usize);
        let mut node = Arc::clone(start);
        let payload = loop {
            let state = node.read();
            path.push((node.id, state.version));
            if path.len() == steps as usize || state.out.is_empty() {
                break state.payload.clone();
            }
            let edge = &state.out[rng.below(state.out.len() as u64) as usize];
            rng.steer(edge.weight);
            let next = Arc::clone(&edge.to);
            drop(state);
            node = next;
        };
        self.walked.push(Walked {
            version,
            path,
            payload,
        });
    }
}

impl Partition {
    fn put(
        &mut self,
        index: &mut Index,
        worker: &mut Worker,
        round: u32,
        version: u64,
        op: &Op,
        ttl: u32,
    ) {
        let mut rng = op.rng;
        let mut payload = vec![0; graph_core::payload_size(&mut rng)].into_boxed_slice();
        graph_core::fill_payload(&mut rng, &mut payload);
        let node = match index.get(&op.id) {
            Some(node) => {
                if first_use(node, round) {
                    self.used.push(Arc::clone(node));
                }
                worker.count.updated += 1;
                node
            }
            None => {
                let node = index
                    .entry(op.id)
                    .insert(Node::new(op.id, round))
                    .into_mut();
                self.created.push((Arc::clone(node), rng));
                self.used.push(Arc::clone(node));
                worker.count.created += 1;
                node
            }
        };
        let mut state = node.write();
        state.version = version;
        state.payload = payload;
        drop(state);
        let slot = (u64::from(round) + u64::from(ttl)) % self.expiring.len() as u64;
        self.expiring[slot as usize].push((op.id, version));
    }

    /// Takes a node out of everything that points to it, which frees it.
    fn remove(&mut self, index: &mut Index, id: u64) -> bool {
        let Some(node) = index.remove(&id) else {
            return false;
        };
        self.lru.remove(&node);
        node.dead.store(true, Relaxed);
        node.detach();
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn op(id: u64, action: Action, rng: u64) -> Op {
        Op {
            id,
            action,
            rng: Rng(rng),
        }
    }
    fn put(id: u64, ttl: u32) -> Op {
        op(id, Action::Put { ttl }, 1900 + id)
    }
    fn link(from: u64, to: u64, weight: u32) -> Op {
        op(from, Action::Link { to, weight }, 0)
    }
    fn walk(id: u64) -> Op {
        op(id, Action::Walk { steps: 8 }, 7)
    }
    fn delete(id: u64) -> Op {
        op(id, Action::Delete, 0)
    }

    fn graph(nodes: u32, ttl: u32) -> Graph {
        Graph::new(Config {
            seed: 1,
            nodes,
            ttl,
            ops: 200,
        })
    }

    fn apply(graph: &mut Graph, ops: &[Op]) {
        graph.run_rounds(1, ops.len() as u32, &|_, i| ops[i as usize]);
    }

    fn node(graph: &Graph, id: u64) -> Option<Arc<Node>> {
        graph.index[partition_of(id)].read().ok()?.get(&id).cloned()
    }

    fn describe(graph: &Graph) -> String {
        let nodes = (0..100).filter_map(|id| node(graph, id)).map(|n| {
            let out: Vec<_> = n
                .read()
                .out
                .iter()
                .map(|e| format!("{}:{}", e.to.id, e.weight))
                .collect();
            format!(
                "{}(used {})->[{}]",
                n.id,
                n.used.load(Relaxed),
                out.join(", ")
            )
        });
        nodes.collect::<Vec<_>>().join("; ")
    }

    /// The worked example of SPEC.md section 9.
    #[test]
    fn worked_example() {
        let mut g = graph(64, 9);
        let rounds: [(&[Op], &str); 4] = [
            (
                &[put(1, 9), put(2, 9), put(3, 2), put(4, 9)],
                "1(used 0)->[3:893]; 2(used 0)->[4:684]; 3(used 0)->[]; 4(used 0)->[1:74]",
            ),
            (
                &[
                    link(1, 2, 10),
                    link(1, 3, 20),
                    link(4, 1, 5),
                    link(1, 2, 11),
                    walk(1),
                ],
                "1(used 1)->[3:20, 2:11]; 2(used 0)->[4:684]; 3(used 0)->[]; 4(used 0)->[1:5]",
            ),
            (
                &[
                    delete(2),
                    walk(1),
                    put(65, 9),
                    link(65, 4, 1),
                    link(3, 65, 2),
                ],
                "4(used 0)->[]; 65(used 2)->[4:1]",
            ),
            (
                &[put(66, 9), walk(4), link(66, 4, 3), delete(4), put(4, 9)],
                "4(used 3)->[]; 65(used 2)->[]; 66(used 3)->[4:3]",
            ),
        ];
        for (ops, want) in rounds {
            apply(&mut g, ops);
            assert_eq!(describe(&g), want);
        }
        let count = Counters {
            walks: 3,
            visited: 5,
            created: 7,
            deleted: 2,
            linked: 7,
            expired: 1,
            evicted: 1,
            ..Default::default()
        };
        assert_eq!(
            g.totals(),
            Totals {
                checksum: 0x2d15_49f8_243d_d015,
                nodes: 3,
                edges: 1,
                count
            }
        );
    }

    /// Expected values from `generator/reference.py 1 640 40 200 0 100`.
    #[test]
    fn seeded_run() {
        let mut g = graph(640, 40);
        g.load();
        g.run(100);
        let t = g.totals();
        assert_eq!(
            (t.checksum, t.nodes, t.edges),
            (0x6539_ae15_ddb3_f604, 448, 1150)
        );
    }

    #[test]
    fn removed_nodes_are_freed() {
        let mut g = graph(64, 2);
        apply(&mut g, &[put(1, 2), put(2, 1), put(3, 2), put(4, 2)]);
        apply(
            &mut g,
            &[
                link(1, 2, 1),
                link(2, 3, 1),
                link(3, 1, 1),
                link(3, 4, 1),
                link(4, 3, 1),
                walk(3),
            ],
        );
        let removed: Vec<_> = [1, 3, 4]
            .iter()
            .filter_map(|&id| node(&g, id))
            .map(|n| Arc::downgrade(&n))
            .collect();
        assert_eq!(removed.len(), 3);
        apply(&mut g, &[delete(3), put(65, 2)]); // 1 and 4 expire
        for node in removed {
            assert_eq!(node.strong_count(), 0);
        }
    }
}
