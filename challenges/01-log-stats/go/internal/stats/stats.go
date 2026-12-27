// Package stats collects parsed lines into groups and prints the report.
package stats

import (
	"bytes"
	"fmt"
	"math/bits"
	"slices"
	"strconv"
	"strings"

	"log-stats/internal/parser"
)

const buckets = 432

type group struct {
	count   uint64
	errors  uint64
	bytes   uint64
	latency uint64
	max     uint32
	hist    [buckets]uint64
}

// Stats is one worker's partial result.
type Stats struct {
	Files     uint64
	malformed uint64
	first     uint64
	last      uint64
	levels    [4]uint64
	groups    map[string]*group
	key       parser.Key
}

func New() *Stats {
	return &Stats{first: ^uint64(0), groups: make(map[string]*group)}
}

func bucketOf(v uint32) int {
	if v < 16 {
		return int(v)
	}
	e := bits.Len32(v) - 1
	return 16 + (e-4)*16 + int(v>>(e-4)&15)
}

func bucketFloor(bucket int) uint64 {
	if bucket < 16 {
		return uint64(bucket)
	}
	return uint64(16+(bucket-16)%16) << ((bucket - 16) / 16)
}

// AddMalformed counts a line that is known to be malformed without parsing it.
func (s *Stats) AddMalformed() { s.malformed++ }

func (s *Stats) AddLine(line []byte) {
	rec, ok := parser.Parse(line, &s.key)
	if !ok {
		s.malformed++
		return
	}
	s.first = min(s.first, rec.Time)
	s.last = max(s.last, rec.Time)
	s.levels[rec.Level]++
	g := s.groups[string(s.key.Bytes())] // no allocation for a lookup
	if g == nil {
		g = new(group)
		s.groups[string(s.key.Bytes())] = g
	}
	g.count++
	if rec.Status >= 500 {
		g.errors++
	}
	g.bytes += uint64(rec.Size)
	g.latency += uint64(rec.Latency)
	g.max = max(g.max, rec.Latency)
	g.hist[bucketOf(rec.Latency)]++
}

func (s *Stats) Merge(o *Stats) {
	s.Files += o.Files
	s.malformed += o.malformed
	s.first = min(s.first, o.first)
	s.last = max(s.last, o.last)
	for i, n := range o.levels {
		s.levels[i] += n
	}
	for key, theirs := range o.groups {
		ours := s.groups[key]
		if ours == nil {
			s.groups[key] = theirs
			continue
		}
		ours.count += theirs.count
		ours.errors += theirs.errors
		ours.bytes += theirs.bytes
		ours.latency += theirs.latency
		ours.max = max(ours.max, theirs.max)
		for i, n := range theirs.hist {
			ours.hist[i] += n
		}
	}
}

func (g *group) p99() uint64 {
	rank := (g.count*99 + 99) / 100
	seen := uint64(0)
	for i, n := range g.hist {
		seen += n
		if seen >= rank {
			return bucketFloor(i)
		}
	}
	return 0
}

func formatTime(t uint64) string {
	d := fmt.Sprintf("%017d", t)
	return d[:4] + "-" + d[4:6] + "-" + d[6:8] + "T" + d[8:10] + ":" + d[10:12] + ":" + d[12:14] + "." + d[14:] + "Z"
}

func (s *Stats) Report() []byte {
	type row struct {
		key string
		*group
	}
	rows := make([]row, 0, len(s.groups))
	valid := uint64(0)
	for key, g := range s.groups {
		rows = append(rows, row{key, g})
		valid += g.count
	}
	slices.SortFunc(rows, func(a, b row) int {
		if a.count != b.count {
			if a.count > b.count {
				return -1
			}
			return 1
		}
		return strings.Compare(a.key, b.key)
	})

	first, last := "-", "-"
	if valid > 0 {
		first, last = formatTime(s.first), formatTime(s.last)
	}
	var out bytes.Buffer
	fmt.Fprintf(&out, "files\t%d\nlines\t%d\nvalid\t%d\nmalformed\t%d\nfirst\t%s\nlast\t%s\n",
		s.Files, valid+s.malformed, valid, s.malformed, first, last)
	for i, name := range parser.Levels {
		fmt.Fprintf(&out, "%s\t%d\n", name, s.levels[i])
	}
	out.WriteString("service\tmethod\troute\tcount\terrors\tbytes\tavg_us\tp99_us\tmax_us\n")
	for _, r := range rows {
		out.WriteString(r.key)
		for _, v := range [...]uint64{r.count, r.errors, r.bytes, r.latency / r.count, r.p99(), uint64(r.max)} {
			out.WriteByte('\t')
			out.Write(strconv.AppendUint(out.AvailableBuffer(), v, 10))
		}
		out.WriteByte('\n')
	}
	return out.Bytes()
}
