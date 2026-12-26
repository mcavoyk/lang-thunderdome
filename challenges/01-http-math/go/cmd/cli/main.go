package main

import (
	"bytes"
	"encoding/json"
	"flag"
	"fmt"
	"net"
	"net/url"
	"os"
	"runtime"
	"slices"
	"strconv"
	"sync"
	"sync/atomic"
	"time"

	"github.com/valyala/fastjson"
	"golang.org/x/sys/unix"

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
	crlf2            = []byte("\r\n\r\n")
	crlf             = []byte("\r\n")
	hdrContentLength = []byte("content-length")
	status200        = []byte(" 200 ")
)

func equalFoldASCII(a, b []byte) bool {
	if len(a) != len(b) {
		return false
	}
	for i := range a {
		ca, cb := a[i], b[i]
		if ca >= 'A' && ca <= 'Z' {
			ca += 'a' - 'A'
		}
		if cb >= 'A' && cb <= 'Z' {
			cb += 'a' - 'A'
		}
		if ca != cb {
			return false
		}
	}
	return true
}

func trimSpaceBytes(b []byte) []byte {
	for len(b) > 0 && (b[0] == ' ' || b[0] == '\t') {
		b = b[1:]
	}
	for len(b) > 0 && (b[len(b)-1] == ' ' || b[len(b)-1] == '\t') {
		b = b[:len(b)-1]
	}
	return b
}

func dialUnixTCP(sa *unix.SockaddrInet4) (int, error) {
	fd, err := unix.Socket(unix.AF_INET, unix.SOCK_STREAM|unix.SOCK_CLOEXEC, 0)
	if err != nil {
		return -1, err
	}
	_ = unix.SetsockoptInt(fd, unix.IPPROTO_TCP, unix.TCP_NODELAY, 1)
	if err := unix.Connect(fd, sa); err != nil {
		_ = unix.Close(fd)
		return -1, err
	}
	return fd, nil
}

func writeAll(fd int, data []byte) error {
	for len(data) > 0 {
		n, err := unix.Write(fd, data)
		if err != nil {
			if err == unix.EINTR {
				continue
			}
			return err
		}
		data = data[n:]
	}
	return nil
}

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

	tcpAddr, err := net.ResolveTCPAddr("tcp4", parsedURL.Host)
	if err != nil {
		fmt.Fprintf(os.Stderr, "resolve error: %v\n", err)
		os.Exit(1)
	}
	var sa unix.SockaddrInet4
	sa.Port = tcpAddr.Port
	copy(sa.Addr[:], tcpAddr.IP.To4())

	expected := mathcore.Compute(*seed, *iterations)
	payload, err := json.Marshal(computeRequest{Seed: *seed, Iterations: *iterations})
	if err != nil {
		fmt.Fprintf(os.Stderr, "marshal error: %v\n", err)
		os.Exit(1)
	}

	reqBytes := fmt.Appendf(
		nil,
		"POST %s HTTP/1.1\r\nHost: %s\r\nContent-Type: application/json\r\nContent-Length: %d\r\nConnection: keep-alive\r\n\r\n%s",
		reqURI,
		parsedURL.Host,
		len(payload),
		payload,
	)

	latencies := make([]int64, *requests)
	var nextIdx atomic.Int64
	var failCount atomic.Int64
	var wg sync.WaitGroup

	start := time.Now()
	for range *concurrency {
		wg.Add(1)
		go func() {
			runtime.LockOSThread()
			defer runtime.UnlockOSThread()
			defer wg.Done()

			fd := -1
			var parser fastjson.Parser
			buf := make([]byte, 4096)
			bufLen := 0

			closeFD := func() {
				if fd >= 0 {
					_ = unix.Close(fd)
					fd = -1
					bufLen = 0
				}
			}
			defer closeFD()

			for {
				idx := int(nextIdx.Add(1) - 1)
				if idx >= *requests {
					return
				}

				t0 := time.Now()
				if fd < 0 {
					c, err := dialUnixTCP(&sa)
					if err != nil {
						failCount.Add(1)
						continue
					}
					fd = c
					bufLen = 0
				}

				if err := writeAll(fd, reqBytes); err != nil {
					closeFD()
					failCount.Add(1)
					continue
				}

				// Read until full HTTP/1.1 headers arrive.
				hdrEnd := -1
				readFailed := false
				for {
					hdrEnd = bytes.Index(buf[:bufLen], crlf2)
					if hdrEnd >= 0 {
						break
					}
					if bufLen == len(buf) {
						next := make([]byte, len(buf)*2)
						copy(next, buf[:bufLen])
						buf = next
					}
					n, err := unix.Read(fd, buf[bufLen:])
					if err != nil {
						if err == unix.EINTR {
							continue
						}
						readFailed = true
						break
					}
					if n == 0 {
						readFailed = true
						break
					}
					bufLen += n
				}
				if readFailed {
					closeFD()
					failCount.Add(1)
					continue
				}

				head := buf[:hdrEnd]
				lineEnd := bytes.Index(head, crlf)
				var statusLine, hdrBlock []byte
				if lineEnd < 0 {
					statusLine = head
				} else {
					statusLine = head[:lineEnd]
					hdrBlock = head[lineEnd+2:]
				}
				if !bytes.Contains(statusLine, status200) {
					closeFD()
					failCount.Add(1)
					continue
				}

				contentLen := -1
				for len(hdrBlock) > 0 {
					nl := bytes.Index(hdrBlock, crlf)
					var line []byte
					if nl < 0 {
						line = hdrBlock
						hdrBlock = nil
					} else {
						line = hdrBlock[:nl]
						hdrBlock = hdrBlock[nl+2:]
					}
					colon := bytes.IndexByte(line, ':')
					if colon > 0 && equalFoldASCII(trimSpaceBytes(line[:colon]), hdrContentLength) {
						if cl, perr := strconv.Atoi(string(trimSpaceBytes(line[colon+1:]))); perr == nil {
							contentLen = cl
						}
					}
				}
				if contentLen <= 0 {
					closeFD()
					failCount.Add(1)
					continue
				}

				totalLen := hdrEnd + 4 + contentLen
				if totalLen > len(buf) {
					next := make([]byte, totalLen)
					copy(next, buf[:bufLen])
					buf = next
				}
				for bufLen < totalLen {
					n, err := unix.Read(fd, buf[bufLen:])
					if err != nil {
						if err == unix.EINTR {
							continue
						}
						readFailed = true
						break
					}
					if n == 0 {
						readFailed = true
						break
					}
					bufLen += n
				}
				if readFailed {
					closeFD()
					failCount.Add(1)
					continue
				}

				body := buf[hdrEnd+4 : totalLen]
				v, err := parser.ParseBytes(body)
				if bufLen > totalLen {
					copy(buf, buf[totalLen:bufLen])
					bufLen -= totalLen
				} else {
					bufLen = 0
				}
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
