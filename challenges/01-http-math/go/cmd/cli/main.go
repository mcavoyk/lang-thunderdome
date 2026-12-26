package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"net/url"
	"os"
	"slices"
	"sync"
	"sync/atomic"
	"time"

	"github.com/valyala/fasthttp"
	"github.com/valyala/fastjson"

	"language-test-go/internal/mathcore"
)

type computeRequest struct {
	Seed       uint64 `json:"seed"`
	Iterations uint64 `json:"iterations"`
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

var (
	methodPost      = []byte(fasthttp.MethodPost)
	contentTypeJSON = []byte("application/json")
	parserPool      fastjson.ParserPool
)

func main() {
	rawURL := flag.String("url", "http://127.0.0.1:8080/compute", "server compute endpoint")
	concurrency := flag.Int("concurrency", 32, "number of concurrent workers")
	requests := flag.Int("requests", 2000, "total number of requests")
	seed := flag.Uint64("seed", 42, "seed input")
	iterations := flag.Uint64("iterations", 1000, "math iterations per request")
	flag.Parse()

	parsedURL, err := url.Parse(*rawURL)
	if err != nil || parsedURL.Host == "" {
		fmt.Fprintf(os.Stderr, "invalid url: %s\n", *rawURL)
		os.Exit(1)
	}
	reqURI := parsedURL.RequestURI()
	if reqURI == "" {
		reqURI = "/"
	}

	expected := mathcore.Compute(*seed, *iterations)
	payload, err := json.Marshal(computeRequest{Seed: *seed, Iterations: *iterations})
	if err != nil {
		fmt.Fprintf(os.Stderr, "marshal error: %v\n", err)
		os.Exit(1)
	}

	client := &fasthttp.HostClient{
		Addr:                          parsedURL.Host,
		MaxConns:                      *concurrency * 2,
		NoDefaultUserAgentHeader:      true,
		DisableHeaderNamesNormalizing: true,
		DisablePathNormalizing:        true,
		ReadTimeout:                   30 * time.Second,
		WriteTimeout:                  30 * time.Second,
	}

	latencies := make([]int64, *requests)
	var nextIdx atomic.Int64
	var failCount atomic.Int64
	var wg sync.WaitGroup

	start := time.Now()
	for range *concurrency {
		wg.Add(1)
		go func() {
			defer wg.Done()
			req := fasthttp.AcquireRequest()
			resp := fasthttp.AcquireResponse()
			p := parserPool.Get()
			defer fasthttp.ReleaseRequest(req)
			defer fasthttp.ReleaseResponse(resp)
			defer parserPool.Put(p)

			req.Header.SetMethodBytes(methodPost)
			req.SetRequestURI(reqURI)
			req.Header.SetHost(parsedURL.Host)
			req.Header.SetContentTypeBytes(contentTypeJSON)
			req.SetBodyRaw(payload)

			for {
				idx := int(nextIdx.Add(1) - 1)
				if idx >= *requests {
					return
				}
				t0 := time.Now()
				if err := client.Do(req, resp); err != nil || resp.StatusCode() != fasthttp.StatusOK {
					failCount.Add(1)
					continue
				}
				v, err := p.ParseBytes(resp.Body())
				if err != nil {
					failCount.Add(1)
					continue
				}
				rv := v.Get("result")
				if rv == nil {
					failCount.Add(1)
					continue
				}
				got, err := rv.Uint64()
				if err != nil || got != expected {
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
