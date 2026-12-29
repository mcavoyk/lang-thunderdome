//! A node and the pointers that lead to it.

use std::mem;
use std::sync::atomic::{AtomicBool, AtomicU32, Ordering::Relaxed};
use std::sync::{Arc, PoisonError, RwLock, RwLockReadGuard, RwLockWriteGuard};

use graph_core::MAX_EDGES;

/// One allocation, shared by its partition's map and LRU list and by the nodes it has edges with.
///
/// `Arc` frees it when the last of those lets go. The nodes point at each other in cycles, so
/// `detach` and `Lru::remove` must run for a removed node, or it would never be freed.
///
/// Safe Rust needs the lock to change a shared node at all, even in the steps where only one
/// thread can reach it. No thread ever locks a second node to write while it holds one.
pub struct Node {
    pub id: u64,
    pub used: AtomicU32, // the last round that used the node
    pub dead: AtomicBool,
    state: RwLock<State>,
}

#[derive(Default)]
pub struct State {
    pub version: u64, // the last put
    pub payload: Box<[u8]>,
    pub out: Vec<Edge>,           // oldest first
    pub incoming: Vec<Arc<Node>>, // the nodes with an edge to this one, in any order
    // The partition's LRU list.
    prev: Option<Arc<Node>>,
    pub next: Option<Arc<Node>>,
    listed: bool,
}

pub struct Edge {
    pub to: Arc<Node>,
    pub weight: u32,
}

impl Node {
    pub fn new(id: u64, round: u32) -> Arc<Self> {
        Arc::new(Self {
            id,
            used: AtomicU32::new(round),
            dead: AtomicBool::new(false),
            state: RwLock::default(),
        })
    }

    pub fn read(&self) -> RwLockReadGuard<'_, State> {
        self.state.read().unwrap_or_else(PoisonError::into_inner)
    }

    pub fn write(&self) -> RwLockWriteGuard<'_, State> {
        self.state.write().unwrap_or_else(PoisonError::into_inner)
    }

    /// Adds or updates an edge. Only the thread that owns this node's partition calls it.
    pub fn link(self: &Arc<Self>, to: &Arc<Node>, weight: u32) -> bool {
        if Arc::ptr_eq(self, to) {
            return false;
        }
        let mut state = self.write();
        if let Some(edge) = state.out.iter_mut().find(|e| Arc::ptr_eq(&e.to, to)) {
            edge.weight = weight;
            return true;
        }
        let oldest = (state.out.len() == MAX_EDGES).then(|| state.out.remove(0));
        state.out.push(Edge {
            to: Arc::clone(to),
            weight,
        });
        drop(state);
        if let Some(edge) = oldest {
            edge.to.drop_incoming(self);
        }
        to.write().incoming.push(Arc::clone(self));
        true
    }

    /// Removes the edge at the position that `pick` chooses from the number of edges.
    pub fn unlink(&self, pick: impl FnOnce(usize) -> usize) -> bool {
        let mut state = self.write();
        if state.out.is_empty() {
            return false;
        }
        let at = pick(state.out.len());
        let edge = state.out.remove(at);
        drop(state);
        edge.to.drop_incoming(self);
        true
    }

    fn drop_incoming(&self, from: &Node) {
        let mut state = self.write();
        if let Some(at) = state.incoming.iter().position(|n| std::ptr::eq(&**n, from)) {
            state.incoming.swap_remove(at);
        }
    }

    /// Removes every edge from and to this node. Other threads may be detaching its neighbors,
    /// so it takes both lists first. An edge that both ends remove is gone once.
    pub fn detach(&self) {
        let mut state = self.write();
        let (out, incoming) = (mem::take(&mut state.out), mem::take(&mut state.incoming));
        drop(state);
        for edge in out {
            edge.to.drop_incoming(self);
        }
        for from in incoming {
            from.write().out.retain(|e| !std::ptr::eq(&*e.to, self));
        }
    }
}

/// A doubly linked list through the nodes, least recently used first.
#[derive(Default)]
pub struct Lru {
    pub head: Option<Arc<Node>>,
    tail: Option<Arc<Node>>,
}

impl Lru {
    pub fn push(&mut self, node: &Arc<Node>) {
        let last = self.tail.replace(Arc::clone(node));
        match &last {
            Some(last) => last.write().next = Some(Arc::clone(node)),
            None => self.head = Some(Arc::clone(node)),
        }
        let mut state = node.write();
        state.prev = last;
        state.listed = true;
    }

    pub fn remove(&mut self, node: &Node) {
        let mut state = node.write();
        if !mem::take(&mut state.listed) {
            return;
        }
        let (prev, next) = (state.prev.take(), state.next.take());
        drop(state);
        match &prev {
            Some(prev) => prev.write().next = next.clone(),
            None => self.head = next.clone(),
        }
        match &next {
            Some(next) => next.write().prev = prev,
            None => self.tail = prev,
        }
    }
}

/// True for the first caller in a round. Many walks start at the same few nodes, so it looks
/// before writing to the shared cache line.
pub fn first_use(node: &Node, round: u32) -> bool {
    node.used.load(Relaxed) != round && node.used.swap(round, Relaxed) != round
}
