package graph

import (
	"fmt"
	"runtime"
	"slices"
	"strings"
	"testing"
	"weak"

	"graph-index/internal/core"
)

func put(id uint64, ttl uint32) core.Op {
	return core.Op{Kind: core.Put, ID: id, Arg: ttl, Rng: core.Rng(1900 + id)}
}

func link(from, to uint64, weight uint32) core.Op {
	return core.Op{Kind: core.Link, ID: from, To: to, Arg: weight}
}

func walk(id uint64) core.Op { return core.Op{Kind: core.Walk, ID: id, Arg: 8, Rng: 7} }

func del(id uint64) core.Op { return core.Op{Kind: core.Delete, ID: id} }

func (g *Graph) apply(ops ...core.Op) {
	g.runRound(uint32(len(ops)), func(i uint32) core.Op { return ops[i] })
}

func (g *Graph) describe() string {
	var nodes []*Node
	for i := range g.parts {
		for _, n := range g.parts[i].nodes {
			nodes = append(nodes, n)
		}
	}
	slices.SortFunc(nodes, func(a, b *Node) int { return int(a.id) - int(b.id) })
	var all []string
	for _, n := range nodes {
		var out []string
		for _, e := range n.out {
			out = append(out, fmt.Sprintf("%d:%d", e.to.id, e.weight))
		}
		all = append(all, fmt.Sprintf("%d(used %d)->[%s]", n.id, n.used.Load(), strings.Join(out, ", ")))
	}
	return strings.Join(all, "; ")
}

// The worked example of SPEC.md section 9.
func TestWorkedExample(t *testing.T) {
	g := New(Config{Nodes: 64, TTL: 9})
	for i, round := range []struct {
		ops  []core.Op
		want string
	}{
		{
			[]core.Op{put(1, 9), put(2, 9), put(3, 2), put(4, 9)},
			"1(used 0)->[3:893]; 2(used 0)->[4:684]; 3(used 0)->[]; 4(used 0)->[1:74]",
		},
		{
			[]core.Op{link(1, 2, 10), link(1, 3, 20), link(4, 1, 5), link(1, 2, 11), walk(1)},
			"1(used 1)->[3:20, 2:11]; 2(used 0)->[4:684]; 3(used 0)->[]; 4(used 0)->[1:5]",
		},
		{
			[]core.Op{del(2), walk(1), put(65, 9), link(65, 4, 1), link(3, 65, 2)},
			"4(used 0)->[]; 65(used 2)->[4:1]",
		},
		{
			[]core.Op{put(66, 9), walk(4), link(66, 4, 3), del(4), put(4, 9)},
			"4(used 3)->[]; 65(used 2)->[]; 66(used 3)->[4:3]",
		},
	} {
		g.apply(round.ops...)
		if got := g.describe(); got != round.want {
			t.Fatalf("round %d:\n got %s\nwant %s", i, got, round.want)
		}
	}
	want := Totals{0x2D1549F8243DD015, 3, 1, Counters{
		Walks: 3, Visited: 5, Created: 7, Deleted: 2, Linked: 7, Expired: 1, Evicted: 1,
	}}
	if got := g.Totals(); got != want {
		t.Errorf("got  %+v\nwant %+v", got, want)
	}
}

// Expected value from generator/reference.py 1 640 40 200 0 100.
func TestSeededRun(t *testing.T) {
	g := New(Config{Seed: 1, Nodes: 640, TTL: 40, Ops: 200})
	g.Load()
	g.Run(100)
	if got := g.Totals(); got.Checksum != 0x6539AE15DDB3F604 || got.Nodes != 448 || got.Edges != 1150 {
		t.Errorf("got %+v", got)
	}
}

func TestRemovedNodesAreFreed(t *testing.T) {
	g := New(Config{Nodes: 64, TTL: 2})
	g.apply(put(1, 2), put(2, 1), put(3, 2), put(4, 2))
	g.apply(link(1, 2, 1), link(2, 3, 1), link(3, 1, 1), link(3, 4, 1), link(4, 3, 1), walk(3))
	var removed []weak.Pointer[Node]
	for _, id := range []uint64{1, 3, 4} {
		removed = append(removed, weak.Make(g.find(id)))
	}
	g.apply(del(3), put(65, 2)) // 1 and 4 expire
	runtime.GC()
	for i, node := range removed {
		if node.Value() != nil {
			t.Errorf("removed node #%d is still reachable", i)
		}
	}
	runtime.KeepAlive(g)
}
