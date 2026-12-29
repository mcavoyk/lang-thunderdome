// Package graph is the in-memory graph and its rounds.
//
// Each round runs the four steps of SPEC.md section 5, one after another. In every step, one
// goroutine per CPU the process may use (GOMAXPROCS) takes work from a shared counter:
//
//  1. Walks: chunks of operations. The graph does not change, so walks take no locks. The other
//     operations are sorted by partition for the next steps.
//  2. Nodes, 3. Edges, 4. Eviction: whole partitions. A partition's map, LRU list and outgoing
//     edges belong to the goroutine that took it. Removing a node or adding an edge also changes
//     nodes of other partitions, which is what the lock in each node is for.
//
// Nodes are linked by plain pointers. The garbage collector frees a node once it is out of its
// partition's map and list and out of its neighbors' edge lists.
package graph

import (
	"bytes"
	"cmp"
	"runtime"
	"slices"
	"sync"
	"sync/atomic"
	"time"

	"graph-index/internal/core"
)

const chunk = 256 // operations a goroutine takes at a time

// Config is the command line of SPEC.md section 1.
type Config struct {
	Seed, Nodes, TTL uint64
	Ops              uint32
}

type Counters struct {
	Walks, Missed, Visited, Created, Updated, Deleted, Linked, Unlinked, Expired, Evicted uint64
}

func (c *Counters) add(o *Counters) {
	c.Walks += o.Walks
	c.Missed += o.Missed
	c.Visited += o.Visited
	c.Created += o.Created
	c.Updated += o.Updated
	c.Deleted += o.Deleted
	c.Linked += o.Linked
	c.Unlinked += o.Unlinked
	c.Expired += o.Expired
	c.Evicted += o.Evicted
}

type update struct {
	index uint32
	op    core.Op
}

type newNode struct {
	node *Node
	rng  core.Rng
}

type expiry struct{ id, version uint64 }

type partition struct {
	nodes    map[uint64]*Node
	lru      lruList
	expiring [][]expiry // by round, modulo its length

	// Scratch for the current round.
	updates []update
	created []newNode
	used    []*Node
}

type visit struct{ id, version uint64 }

// result is what a walk returns to its caller.
type result struct {
	version uint64
	path    []visit
	payload []byte
}

type worker struct {
	count     Counters
	sum       uint64
	latencies [core.Buckets]uint64
	results   []result

	// What step 1 found for each partition.
	nodeOps, edgeOps [core.Partitions][]update
	used             [core.Partitions][]*Node
}

type Graph struct {
	config   Config
	ids      uint64
	capacity int
	parts    [core.Partitions]partition
	workers  []*worker
	round    uint32
}

// Source gives the operation at an index of the round.
type Source func(index uint32) core.Op

// New returns an empty graph.
func New(c Config) *Graph {
	g := &Graph{config: c, ids: c.Nodes + c.Nodes/4, capacity: int(c.Nodes / core.Partitions)}
	for i := range g.parts {
		g.parts[i].nodes = make(map[uint64]*Node, g.capacity)
		g.parts[i].expiring = make([][]expiry, c.TTL+1)
	}
	g.resetWorkers()
	return g
}

func (g *Graph) resetWorkers() {
	old := g.workers
	g.workers = make([]*worker, runtime.GOMAXPROCS(0))
	for i := range g.workers {
		g.workers[i] = new(worker)
	}
	for _, w := range old {
		g.workers[0].count.add(&w.count)
		g.workers[0].sum += w.sum
	}
}

// Load runs round 0, then lets go of its oversized scratch space.
func (g *Graph) Load() {
	g.runRound(uint32(g.config.Nodes), func(i uint32) core.Op {
		return core.LoadOp(g.config.Seed, g.config.TTL, i)
	})
	g.resetWorkers()
	for i := range g.parts {
		p := &g.parts[i]
		p.updates, p.created, p.used = nil, nil, nil
	}
}

// Run runs the next rounds.
func (g *Graph) Run(rounds uint32) {
	for range rounds {
		round := g.round
		g.runRound(g.config.Ops, func(i uint32) core.Op {
			return core.RoundOp(g.config.Seed, g.ids, g.config.TTL, round, i)
		})
	}
}

// ResetLatencies forgets the walks timed so far.
func (g *Graph) ResetLatencies() {
	for _, w := range g.workers {
		clear(w.latencies[:])
	}
}

// Latencies counts the walks in each latency bucket.
func (g *Graph) Latencies() []uint64 {
	total := make([]uint64, core.Buckets)
	for _, w := range g.workers {
		for i, n := range w.latencies {
			total[i] += n
		}
	}
	return total
}

func (g *Graph) runRound(ops uint32, source Source) {
	var next atomic.Uint64
	g.parallel(func(w *worker) { g.walks(w, ops, source, &next) })
	g.eachPartition(g.changeNodes)
	g.eachPartition(g.changeEdges)
	g.eachPartition(g.evict)
	g.round++
}

func (g *Graph) parallel(step func(w *worker)) {
	var wg sync.WaitGroup
	for _, w := range g.workers[1:] {
		wg.Go(func() { step(w) })
	}
	step(g.workers[0])
	wg.Wait()
}

func (g *Graph) eachPartition(step func(w *worker, number int)) {
	var next atomic.Int64
	g.parallel(func(w *worker) {
		for {
			number := int(next.Add(1) - 1)
			if number >= core.Partitions {
				return
			}
			step(w, number)
		}
	})
}

func (g *Graph) find(id uint64) *Node { return g.parts[id%core.Partitions].nodes[id] }

// --- Step 1: walks ---

func (g *Graph) walks(w *worker, ops uint32, source Source, next *atomic.Uint64) {
	for p := range core.Partitions {
		w.nodeOps[p], w.edgeOps[p] = w.nodeOps[p][:0], w.edgeOps[p][:0]
	}
	for {
		first := next.Add(chunk) - chunk
		if first >= uint64(ops) {
			break
		}
		for i := uint32(first); i < uint32(min(first+chunk, uint64(ops))); i++ {
			op := source(i)
			p := op.ID % core.Partitions
			switch op.Kind {
			case core.Walk:
				start := time.Now()
				g.walk(w, core.Version(g.round, i), op)
				w.latencies[core.Bucket(uint64(time.Since(start)))]++
			case core.Put, core.Delete:
				w.nodeOps[p] = append(w.nodeOps[p], update{i, op})
			case core.Link, core.Unlink:
				w.edgeOps[p] = append(w.edgeOps[p], update{i, op})
			}
		}
	}
	for i := range w.results {
		r := &w.results[i]
		h := core.Mix(r.version)
		for _, v := range r.path {
			h = core.Fold(core.Fold(h, v.id), v.version)
		}
		w.sum += core.FoldBytes(h, r.payload)
		w.count.Visited += uint64(len(r.path))
	}
	clear(w.results)
	w.results = w.results[:0]
}

func (g *Graph) walk(w *worker, version uint64, op core.Op) {
	w.count.Walks++
	node := g.find(op.ID)
	if node == nil {
		w.count.Missed++
		w.sum += core.Mix(version)
		return
	}
	// Many walks start at the same few nodes, so look before writing to the shared cache line.
	if node.used.Load() != g.round && node.used.Swap(g.round) != g.round {
		p := op.ID % core.Partitions
		w.used[p] = append(w.used[p], node)
	}
	path := make([]visit, 0, op.Arg)
	for {
		path = append(path, visit{node.id, node.version})
		if len(path) == int(op.Arg) || len(node.out) == 0 {
			break
		}
		e := node.out[op.Rng.Below(uint64(len(node.out)))]
		op.Rng.Steer(e.weight)
		node = e.to
	}
	w.results = append(w.results, result{version, path, bytes.Clone(node.payload)})
}

// --- Step 2: nodes ---

// gather collects a partition's operations from all workers, in the order of the round.
func (p *partition) gather(workers []*worker, from func(w *worker) []update) {
	p.updates = p.updates[:0]
	for _, w := range workers {
		p.updates = append(p.updates, from(w)...)
	}
	slices.SortFunc(p.updates, func(a, b update) int { return cmp.Compare(a.index, b.index) })
}

func (g *Graph) changeNodes(w *worker, number int) {
	p := &g.parts[number]
	p.gather(g.workers, func(w *worker) []update { return w.nodeOps[number] })
	for i := range p.updates {
		u := &p.updates[i]
		if u.op.Kind == core.Put {
			g.put(w, p, core.Version(g.round, u.index), &u.op)
		} else if node := p.nodes[u.op.ID]; node != nil {
			p.remove(node)
			w.count.Deleted++
		}
	}
}

func (g *Graph) put(w *worker, p *partition, version uint64, op *core.Op) {
	rng := op.Rng
	payload := make([]byte, core.PayloadSize(&rng))
	core.FillPayload(&rng, payload)
	node := p.nodes[op.ID]
	if node == nil {
		node = &Node{id: op.ID}
		p.nodes[op.ID] = node
		p.created = append(p.created, newNode{node, rng})
		p.used = append(p.used, node)
		w.count.Created++
	} else {
		if node.used.Load() != g.round {
			p.used = append(p.used, node)
		}
		w.count.Updated++
	}
	node.used.Store(g.round)
	node.version, node.payload = version, payload
	slot := &p.expiring[(uint64(g.round)+uint64(op.Arg))%uint64(len(p.expiring))]
	*slot = append(*slot, expiry{op.ID, version})
}

// remove takes a node out of everything that points to it.
func (p *partition) remove(n *Node) {
	delete(p.nodes, n.id)
	p.lru.remove(n)
	n.dead = true
	n.detach()
}

// --- Step 3: edges ---

func (g *Graph) changeEdges(w *worker, number int) {
	p := &g.parts[number]
	for _, c := range p.created {
		if c.node.dead {
			continue
		}
		for range 4 + c.rng.Below(9) {
			to, weight := c.rng.Below(g.ids), uint32(c.rng.Below(1000))
			c.node.link(g.find(to), weight)
		}
	}
	clear(p.created)
	p.created = p.created[:0]

	p.gather(g.workers, func(w *worker) []update { return w.edgeOps[number] })
	for i := range p.updates {
		op := &p.updates[i].op
		node := p.nodes[op.ID]
		if node == nil {
			continue
		}
		if op.Kind == core.Link {
			if node.link(g.find(op.To), op.Arg) {
				w.count.Linked++
			}
		} else if len(node.out) > 0 {
			node.unlink(int(op.Rng.Below(uint64(len(node.out)))))
			w.count.Unlinked++
		}
	}
}

// --- Step 4: eviction ---

func (g *Graph) evict(w *worker, number int) {
	p := &g.parts[number]
	for _, other := range g.workers {
		p.used = append(p.used, other.used[number]...)
		clear(other.used[number])
		other.used[number] = other.used[number][:0]
	}
	slices.SortFunc(p.used, func(a, b *Node) int { return cmp.Compare(a.id, b.id) })
	for _, node := range p.used {
		if !node.dead {
			p.lru.remove(node)
			p.lru.push(node)
		}
	}
	clear(p.used)
	p.used = p.used[:0]

	slot := &p.expiring[uint64(g.round)%uint64(len(p.expiring))]
	for _, e := range *slot {
		// A later put or a removal makes the entry void.
		if node := p.nodes[e.id]; node != nil && node.version == e.version {
			p.remove(node)
			w.count.Expired++
		}
	}
	*slot = nil
	for len(p.nodes) > g.capacity {
		p.remove(p.lru.head)
		w.count.Evicted++
	}
}

// --- Report ---

// Totals describes all rounds so far and the graph they left.
type Totals struct {
	Checksum, Nodes, Edges uint64
	Counters
}

func (g *Graph) Totals() Totals {
	var sum, nodes, edges atomic.Uint64
	g.eachPartition(func(_ *worker, number int) {
		h := core.Mix(uint64(number))
		for n := g.parts[number].lru.head; n != nil; n = n.next {
			h = core.Fold(core.Fold(h, n.id), n.version)
			h = core.Fold(core.Fold(h, uint64(n.used.Load())), uint64(len(n.in)))
			h = core.FoldBytes(h, n.payload)
			for _, e := range n.out {
				h = core.Fold(core.Fold(h, e.to.id), uint64(e.weight))
			}
			nodes.Add(1)
			edges.Add(uint64(len(n.out)))
		}
		sum.Add(h)
	})
	t := Totals{Checksum: sum.Load(), Nodes: nodes.Load(), Edges: edges.Load()}
	for _, w := range g.workers {
		t.Checksum += w.sum
		t.Counters.add(&w.count)
	}
	return t
}
