package main

import (
	"bytes"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"net/http"
	"os"
	"slices"
	"sync"
	"sync/atomic"
	"time"

	"language-test-go/internal/mathcore"
)

type computeRequest struct {
	Seed       uint64 `json:"seed"`
	Iterations uint64 `json:"iterations"`
}

type computeResponse struct {
	Result uint64 `json:"result"`
}

type summary struct {
	Requests    int     `json:"requests"`
	Concurrency int     `json:"concurrency"`
	Iterations  uint64  `json:"iterations"`
	ElapsedMs   float64 `json:"elapsed_ms"`
	RPS         float64 `json:"rps"`
	P50Us       int64   `json:"p50_us"`
	P99Us       int64   `json:"p99_us"`
	Result      uint64  `json:"result"`
}

func main() {
	url := flag.String("url", "http://127.0.0.1:8080/compute", "server compute endpoint")
	concurrency := flag.Int("concurrency", 32, "number of concurrent workers")
	requests := flag.Int("requests", 2000, "total number of requests")
	seed := flag.Uint64("seed", 42, "seed input")
	iterations := flag.Uint64("iterations", 1000, "math iterations per request")
	flag.Parse()

	expected := mathcore.Compute(*seed, *iterations)
	payload, err := json.Marshal(computeRequest{Seed: *seed, Iterations: *iterations})
	if err != nil {
		fmt.Fprintf(os.Stderr, "marshal error: %v\n", err)
		os.Exit(1)
	}

	transport := &http.Transport{
		MaxIdleConns:        *concurrency * 2,
		MaxIdleConnsPerHost: *concurrency * 2,
		MaxConnsPerHost:     *concurrency * 2,
	}
	client := &http.Client{Transport: transport, Timeout: 30 * time.Second}

	latencies := make([]int64, *requests)
	var nextIdx atomic.Int64
	var failCount atomic.Int64
	var wg sync.WaitGroup

	start := time.Now()
	for range *concurrency {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for {
				idx := int(nextIdx.Add(1) - 1)
				if idx >= *requests {
					return
				}
				t0 := time.Now()
				resp, err := client.Post(*url, "application/json", bytes.NewReader(payload))
				if err != nil {
					failCount.Add(1)
					continue
				}
				body, err := io.ReadAll(resp.Body)
				_ = resp.Body.Close()
				if err != nil || resp.StatusCode != http.StatusOK {
					failCount.Add(1)
					continue
				}
				var out computeResponse
				if err := json.Unmarshal(body, &out); err != nil || out.Result != expected {
					failCount.Add(1)
					continue
				}
				latencies[idx] = time.Since(t0).Microseconds()
			}
		}()
	}
	wg.Wait()
	elapsed := time.Since(start)

	if failCount.Load() > 0 {
		fmt.Fprintf(os.Stderr, "failed %d/%d requests\n", failCount.Load(), *requests)
		os.Exit(1)
	}

	slices.Sort(latencies)
	p50 := latencies[len(latencies)/2]
	p99 := latencies[(len(latencies)*99)/100]
	elapsedMs := float64(elapsed.Microseconds()) / 1000.0
	rps := float64(*requests) / elapsed.Seconds()

	out, _ := json.Marshal(summary{
		Requests:    *requests,
		Concurrency: *concurrency,
		Iterations:  *iterations,
		ElapsedMs:   elapsedMs,
		RPS:         rps,
		P50Us:       p50,
		P99Us:       p99,
		Result:      expected,
	})
	fmt.Println(string(out))
}
