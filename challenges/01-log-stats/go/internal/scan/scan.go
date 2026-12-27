// Package scan reads the folder and shares the work between goroutines.
//
// Every file is cut into ranges of up to 1 MiB, and one goroutine per CPU the
// process may use (GOMAXPROCS) takes the next range from a shared counter. Big
// files are therefore split and small ones never hold anybody up. A line belongs
// to the range its first byte is in, so ranges need no coordination: a goroutine
// skips the end of the previous range's last line and reads past its own end to
// finish its last one. Each goroutine fills its own Stats, merged at the end.
package scan

import (
	"bytes"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"runtime"
	"sync"
	"sync/atomic"

	"log-stats/internal/stats"
)

const (
	rangeSize  = 1 << 20
	bufferSize = 256 << 10 // far longer than any valid line
	tailRead   = 4 << 10   // read size for finishing a line past the end of a range
)

type span struct {
	path       string
	start, end int64
}

func Folder(folder string) (*stats.Stats, error) {
	spans, files, err := plan(folder)
	if err != nil {
		return nil, err
	}

	workers := max(1, min(runtime.GOMAXPROCS(0), len(spans)))
	results := make([]*stats.Stats, workers)
	errs := make([]error, workers)
	var next atomic.Int64
	var failed atomic.Bool
	var wg sync.WaitGroup
	for w := range workers {
		wg.Go(func() {
			s := stats.New()
			results[w] = s
			buf := make([]byte, bufferSize)
			for !failed.Load() {
				i := next.Add(1) - 1
				if i >= int64(len(spans)) {
					return
				}
				if errs[w] = scanSpan(spans[i], buf, s); errs[w] != nil {
					failed.Store(true)
				}
			}
		})
	}
	wg.Wait()

	total := results[0]
	for w := range workers {
		if errs[w] != nil {
			return nil, errs[w]
		}
		if w > 0 {
			total.Merge(results[w])
		}
	}
	total.Files = files
	return total, nil
}

// plan lists the ranges to read. An empty file still gets one, so it is opened.
func plan(folder string) (spans []span, files uint64, err error) {
	entries, err := os.ReadDir(folder)
	if err != nil {
		return nil, 0, err
	}
	for _, entry := range entries {
		path := filepath.Join(folder, entry.Name())
		info, err := os.Stat(path)
		if err != nil {
			return nil, 0, err
		}
		if !info.Mode().IsRegular() {
			return nil, 0, fmt.Errorf("%s: not a regular file", path)
		}
		size := info.Size()
		spans = append(spans, span{path, 0, min(size, rangeSize)})
		for start := int64(rangeSize); start < size; start += rangeSize {
			spans = append(spans, span{path, start, min(size, start+rangeSize)})
		}
	}
	return spans, uint64(len(entries)), nil
}

func scanSpan(sp span, buf []byte, s *stats.Stats) error {
	f, err := os.Open(sp.path)
	if err != nil {
		return err
	}
	defer f.Close()

	base := sp.start // file offset of buf[0]
	filled := 0
	skipping := sp.start > 0 // dropping bytes up to and including the next newline
	if skipping {
		base-- // the range starts on a new line if the byte before it is a newline
	}
	for base < sp.end {
		want := int64(tailRead)
		if at := base + int64(filled); at < sp.end {
			want = sp.end - at
		}
		n, err := f.ReadAt(buf[filled:min(int64(len(buf)), int64(filled)+want)], base+int64(filled))
		if err != nil && err != io.EOF {
			return err
		}
		atEnd := n == 0
		data := buf[:filled+n]
		i := 0
		if skipping {
			newline := bytes.IndexByte(data, '\n')
			if newline < 0 {
				if atEnd {
					return nil
				}
				base += int64(len(data))
				filled = 0
				continue
			}
			i = newline + 1
			skipping = false
		}
		limit := sp.end - base // lines starting here or later belong to the next range
		for int64(i) < limit {
			newline := bytes.IndexByte(data[i:], '\n')
			if newline < 0 {
				break
			}
			s.AddLine(data[i : i+newline])
			i += newline + 1
		}
		if int64(i) >= limit {
			return nil
		}
		if atEnd {
			if i < len(data) {
				s.AddLine(data[i:])
			}
			return nil
		}
		if i == 0 && len(data) == len(buf) {
			s.AddMalformed() // longer than the buffer, so it cannot be valid
			skipping = true
			base += int64(len(data))
			filled = 0
			continue
		}
		filled = copy(buf, data[i:])
		base += int64(i)
	}
	return nil
}
