// Command graph-index runs seeded operations on an in-memory graph. See SPEC.md.
package main

import (
	"bufio"
	"errors"
	"fmt"
	"os"
	"runtime"
	"strconv"

	"graph-index/internal/core"
	"graph-index/internal/graph"
)

const usage = "usage: graph-index <seed> <nodes> <ttl> <ops-per-round> <warmup-rounds> <rounds>"

func parse(args []string) (c graph.Config, warmup, rounds uint32, err error) {
	if len(args) != 6 {
		return c, 0, 0, errors.New(usage)
	}
	var n [6]uint64
	for i, arg := range args {
		bits := 32
		if i == 0 {
			bits = 64
		}
		if n[i], err = strconv.ParseUint(arg, 10, bits); err != nil {
			return c, 0, 0, fmt.Errorf("%w\n%s", err, usage)
		}
	}
	const limit = 1 << 30
	const longestTTL = 1 << 16
	switch {
	case n[1] == 0 || n[1]%core.Partitions != 0 || n[1] > limit:
		err = errors.New("nodes must be a multiple of 64, from 64 to 2^30")
	case n[2] == 0 || n[2] > longestTTL:
		err = errors.New("ttl must be from 1 to 65536")
	case n[4]+n[5] > limit:
		err = errors.New("there can be at most 2^30 rounds")
	}
	return graph.Config{Seed: n[0], Nodes: n[1], TTL: n[2], Ops: uint32(n[3])}, uint32(n[4]), uint32(n[5]), err
}

// collections counts the garbage collections Go started by itself.
func collections() uint32 {
	var m runtime.MemStats
	runtime.ReadMemStats(&m)
	return m.NumGC - m.NumForcedGC
}

func run(c graph.Config, warmup, rounds uint32) error {
	stdin := bufio.NewReader(os.Stdin)
	// The harness measures between its answer to "ready" and our "done". End of input also counts.
	signal := func(word string) error {
		_, err := fmt.Println(word)
		_, _ = stdin.ReadString('\n')
		return err
	}

	g := graph.New(c)
	g.Load()
	g.Run(warmup)
	g.ResetLatencies()
	before := collections()
	if err := signal("ready"); err != nil {
		return err
	}
	g.Run(rounds)
	finished := collections() - before
	if err := signal("done"); err != nil {
		return err
	}

	t := g.Totals()
	out := bufio.NewWriter(os.Stdout)
	fmt.Fprintf(out, "checksum %016x\nnodes %d\nedges %d\n", t.Checksum, t.Nodes, t.Edges)
	fmt.Fprintf(out, "walks %d\nmissed %d\nvisited %d\n", t.Walks, t.Missed, t.Visited)
	fmt.Fprintf(out, "created %d\nupdated %d\ndeleted %d\n", t.Created, t.Updated, t.Deleted)
	fmt.Fprintf(out, "linked %d\nunlinked %d\n", t.Linked, t.Unlinked)
	fmt.Fprintf(out, "expired %d\nevicted %d\n", t.Expired, t.Evicted)
	// The first collection to finish may have started before the measured part, so it is left out.
	fmt.Fprintf(out, "collections %d\n", max(finished, 1)-1)
	for bucket, n := range g.Latencies() {
		if n > 0 {
			fmt.Fprintf(out, "latency %d %d\n", core.BucketStart(bucket), n)
		}
	}
	return out.Flush()
}

func main() {
	c, warmup, rounds, err := parse(os.Args[1:])
	if err != nil {
		fmt.Fprintln(os.Stderr, "graph-index:", err)
		os.Exit(2)
	}
	if err := run(c, warmup, rounds); err != nil {
		fmt.Fprintln(os.Stderr, "graph-index:", err)
		os.Exit(1)
	}
}
