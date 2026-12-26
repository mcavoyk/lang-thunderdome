package main

import (
	"bytes"
	"flag"
	"fmt"
	"log"
	"strconv"

	"github.com/panjf2000/gnet/v2"
	"github.com/valyala/fastjson"

	"language-test-go/internal/mathcore"
)

type computeRequest struct {
	Seed       uint64
	Iterations uint64
}

type connState struct {
	parser fastjson.Parser
	outBuf []byte
}

var (
	crlf2       = []byte("\r\n\r\n")
	crlf        = []byte("\r\n")
	pathHealth  = []byte("/health")
	pathCompute = []byte("/compute")
	methodGet   = []byte("GET")
	methodPost  = []byte("POST")

	respHealth = []byte("HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 2\r\nConnection: keep-alive\r\n\r\nok")
	resp404    = []byte("HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: keep-alive\r\n\r\n")
	resp400    = []byte("HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\nConnection: keep-alive\r\n\r\n")

	respOKPrefix = []byte("HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: ")
	respOKMid    = []byte("\r\nConnection: keep-alive\r\n\r\n")
	jsonPrefix   = []byte(`{"result":`)
)

type mathServer struct {
	gnet.BuiltinEventEngine
	addr string
}

func (s *mathServer) OnBoot(_ gnet.Engine) gnet.Action {
	log.Printf("go math-server listening on %s (gnet v2)", s.addr)
	return gnet.None
}

func (s *mathServer) OnOpen(c gnet.Conn) ([]byte, gnet.Action) {
	c.SetContext(&connState{
		outBuf: make([]byte, 0, 256),
	})
	return nil, gnet.None
}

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

func parseUintBytes(b []byte) (int, bool) {
	if len(b) == 0 {
		return 0, false
	}
	n := 0
	for _, ch := range b {
		if ch < '0' || ch > '9' {
			return 0, false
		}
		n = n*10 + int(ch-'0')
	}
	return n, true
}

var (
	hdrContentLength = []byte("content-length")
	hdrConnection    = []byte("connection")
	valClose         = []byte("close")
)

func (s *mathServer) OnTraffic(c gnet.Conn) gnet.Action {
	st, ok := c.Context().(*connState)
	if !ok || st == nil {
		st = &connState{outBuf: make([]byte, 0, 256)}
		c.SetContext(st)
	}

	buf, err := c.Peek(-1)
	if err != nil || len(buf) == 0 {
		return gnet.None
	}

	consumed := 0
	st.outBuf = st.outBuf[:0]
	closeAfter := false

	for len(buf) > 0 {
		hdrEnd := bytes.Index(buf, crlf2)
		if hdrEnd < 0 {
			break
		}

		head := buf[:hdrEnd]
		lineEnd := bytes.Index(head, crlf)
		var reqLine, hdrBlock []byte
		if lineEnd < 0 {
			reqLine = head
		} else {
			reqLine = head[:lineEnd]
			hdrBlock = head[lineEnd+2:]
		}

		sp1 := bytes.IndexByte(reqLine, ' ')
		if sp1 <= 0 {
			_, _ = c.Discard(len(buf) + consumed)
			_, _ = c.Write(resp400)
			return gnet.Close
		}
		method := reqLine[:sp1]
		rest := reqLine[sp1+1:]
		sp2 := bytes.IndexByte(rest, ' ')
		if sp2 <= 0 {
			_, _ = c.Discard(len(buf) + consumed)
			_, _ = c.Write(resp400)
			return gnet.Close
		}
		target := rest[:sp2]
		if q := bytes.IndexByte(target, '?'); q >= 0 {
			target = target[:q]
		}

		contentLen := 0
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
			if colon <= 0 {
				continue
			}
			k := trimSpaceBytes(line[:colon])
			v := trimSpaceBytes(line[colon+1:])
			if equalFoldASCII(k, hdrContentLength) {
				if cl, ok := parseUintBytes(v); ok {
					contentLen = cl
				}
			} else if equalFoldASCII(k, hdrConnection) {
				if equalFoldASCII(v, valClose) {
					closeAfter = true
				}
			}
		}

		totalLen := hdrEnd + 4 + contentLen
		if len(buf) < totalLen {
			break
		}
		body := buf[hdrEnd+4 : totalLen]
		buf = buf[totalLen:]
		consumed += totalLen

		if bytes.Equal(target, pathCompute) && bytes.Equal(method, methodPost) {
			v, perr := st.parser.ParseBytes(body)
			if perr != nil {
				st.outBuf = append(st.outBuf, resp400...)
				continue
			}
			sv := v.Get("seed")
			iv := v.Get("iterations")
			if sv == nil || iv == nil {
				st.outBuf = append(st.outBuf, resp400...)
				continue
			}
			seed, err1 := sv.Uint64()
			iters, err2 := iv.Uint64()
			if err1 != nil || err2 != nil {
				st.outBuf = append(st.outBuf, resp400...)
				continue
			}

			req := computeRequest{Seed: seed, Iterations: iters}
			// SERVER_EDIT_MARKER
			res := mathcore.Compute(req.Seed, req.Iterations)

			var bodyBuf [48]byte
			jsonBody := append(bodyBuf[:0], jsonPrefix...)
			jsonBody = strconv.AppendUint(jsonBody, res, 10)
			jsonBody = append(jsonBody, '}')

			st.outBuf = append(st.outBuf, respOKPrefix...)
			st.outBuf = strconv.AppendInt(st.outBuf, int64(len(jsonBody)), 10)
			st.outBuf = append(st.outBuf, respOKMid...)
			st.outBuf = append(st.outBuf, jsonBody...)
		} else if bytes.Equal(target, pathHealth) && bytes.Equal(method, methodGet) {
			st.outBuf = append(st.outBuf, respHealth...)
		} else {
			st.outBuf = append(st.outBuf, resp404...)
		}

		if closeAfter {
			break
		}
	}

	if consumed > 0 {
		_, _ = c.Discard(consumed)
	}
	if len(st.outBuf) > 0 {
		_, _ = c.Write(st.outBuf)
	}
	if closeAfter {
		return gnet.Close
	}
	return gnet.None
}

func main() {
	port := flag.Int("port", 8080, "port to listen on")
	flag.Parse()

	addr := fmt.Sprintf("127.0.0.1:%d", *port)
	srv := &mathServer{addr: addr}
	err := gnet.Run(
		srv,
		"tcp://"+addr,
		gnet.WithMulticore(true),
		gnet.WithReusePort(true),
		gnet.WithTCPNoDelay(gnet.TCPNoDelay),
	)
	if err != nil {
		log.Fatal(err)
	}
}
