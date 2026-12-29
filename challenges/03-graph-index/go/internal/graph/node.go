package graph

import (
	"slices"
	"sync"
	"sync/atomic"

	"graph-index/internal/core"
)

// Node is one allocation, reached only through pointers: from its partition's map and LRU list,
// and from the nodes it has edges with.
//
// Which goroutine may touch a field depends on the step (see graph.go). mu is needed only where
// two partitions can reach the same node's edge lists at once.
type Node struct {
	id      uint64
	version uint64 // the last put
	payload []byte

	mu  sync.Mutex
	out []edge  // oldest first
	in  []*Node // the nodes with an edge to this one, in any order

	// The partition's LRU list.
	prev, next *Node
	used       atomic.Uint32 // the last round that used the node
	listed     bool
	dead       bool
}

type edge struct {
	to     *Node
	weight uint32
}

// link adds or updates an edge. Only the partition that owns n calls it, so n.out needs no lock.
func (n *Node) link(to *Node, weight uint32) bool {
	if to == nil || to == n {
		return false
	}
	for i := range n.out {
		if n.out[i].to == to {
			n.out[i].weight = weight
			return true
		}
	}
	if len(n.out) == core.MaxEdges {
		n.unlink(0)
	}
	n.out = append(n.out, edge{to, weight})
	to.mu.Lock()
	to.in = append(to.in, n)
	to.mu.Unlock()
	return true
}

// unlink removes the edge at position i, under the same rule as link.
func (n *Node) unlink(i int) {
	to := n.out[i].to
	n.out = slices.Delete(n.out, i, i+1)
	to.dropIn(n)
}

func (n *Node) dropIn(from *Node) {
	n.mu.Lock()
	defer n.mu.Unlock()
	if i := slices.Index(n.in, from); i >= 0 {
		last := len(n.in) - 1
		n.in[i] = n.in[last]
		n.in[last] = nil
		n.in = n.in[:last]
	}
}

func (n *Node) dropOut(to *Node) {
	n.mu.Lock()
	defer n.mu.Unlock()
	n.out = slices.DeleteFunc(n.out, func(e edge) bool { return e.to == to })
}

// detach removes every edge from and to n. Other partitions may be detaching its neighbors, so
// it takes both lists first and never holds two locks. An edge both ends remove is gone once.
func (n *Node) detach() {
	n.mu.Lock()
	out, in := n.out, n.in
	n.out, n.in = nil, nil
	n.mu.Unlock()
	for _, e := range out {
		e.to.dropIn(n)
	}
	for _, from := range in {
		from.dropOut(n)
	}
}

// lruList is a doubly linked list through the nodes, least recently used first.
type lruList struct {
	head, tail *Node
}

func (l *lruList) push(n *Node) {
	n.prev, n.next, n.listed = l.tail, nil, true
	if l.tail == nil {
		l.head = n
	} else {
		l.tail.next = n
	}
	l.tail = n
}

func (l *lruList) remove(n *Node) {
	if !n.listed {
		return
	}
	if n.prev == nil {
		l.head = n.next
	} else {
		n.prev.next = n.next
	}
	if n.next == nil {
		l.tail = n.prev
	} else {
		n.next.prev = n.prev
	}
	n.prev, n.next, n.listed = nil, nil, false
}
