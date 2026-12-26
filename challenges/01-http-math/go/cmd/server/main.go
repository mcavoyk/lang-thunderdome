package main

import (
	"bytes"
	"flag"
	"fmt"
	"log"
	"strconv"

	"github.com/valyala/fasthttp"
	"github.com/valyala/fastjson"

	"language-test-go/internal/mathcore"
)

type computeRequest struct {
	Seed       uint64
	Iterations uint64
}

var (
	pathHealth      = []byte("/health")
	pathCompute     = []byte("/compute")
	methodGet       = []byte(fasthttp.MethodGet)
	methodPost      = []byte(fasthttp.MethodPost)
	contentTypeText = []byte("text/plain")
	contentTypeJSON = []byte("application/json")
	bodyOK          = []byte("ok")
	respPrefix      = []byte(`{"result":`)

	parserPool fastjson.ParserPool
)

func handleRequest(ctx *fasthttp.RequestCtx) {
	path := ctx.Path()
	method := ctx.Method()

	if bytes.Equal(path, pathCompute) && bytes.Equal(method, methodPost) {
		p := parserPool.Get()
		v, err := p.ParseBytes(ctx.PostBody())
		if err != nil {
			parserPool.Put(p)
			ctx.SetStatusCode(fasthttp.StatusBadRequest)
			return
		}
		sv := v.Get("seed")
		iv := v.Get("iterations")
		if sv == nil || iv == nil {
			parserPool.Put(p)
			ctx.SetStatusCode(fasthttp.StatusBadRequest)
			return
		}
		seed, err1 := sv.Uint64()
		iters, err2 := iv.Uint64()
		parserPool.Put(p)
		if err1 != nil || err2 != nil {
			ctx.SetStatusCode(fasthttp.StatusBadRequest)
			return
		}

		req := computeRequest{Seed: seed, Iterations: iters}
		// SERVER_EDIT_MARKER
		res := mathcore.Compute(req.Seed, req.Iterations)

		var buf [48]byte
		out := append(buf[:0], respPrefix...)
		out = strconv.AppendUint(out, res, 10)
		out = append(out, '}')

		ctx.SetStatusCode(fasthttp.StatusOK)
		ctx.SetContentTypeBytes(contentTypeJSON)
		ctx.SetBody(out)
		return
	}

	if bytes.Equal(path, pathHealth) && bytes.Equal(method, methodGet) {
		ctx.SetStatusCode(fasthttp.StatusOK)
		ctx.SetContentTypeBytes(contentTypeText)
		ctx.SetBody(bodyOK)
		return
	}

	ctx.SetStatusCode(fasthttp.StatusNotFound)
}

func main() {
	port := flag.Int("port", 8080, "port to listen on")
	flag.Parse()

	addr := fmt.Sprintf("127.0.0.1:%d", *port)
	srv := &fasthttp.Server{
		Handler:                       handleRequest,
		NoDefaultServerHeader:         true,
		NoDefaultDate:                 true,
		NoDefaultContentType:          true,
		DisableHeaderNamesNormalizing: true,
		TCPKeepalive:                  true,
	}
	log.Printf("go math-server listening on %s", addr)
	if err := srv.ListenAndServe(addr); err != nil {
		log.Fatal(err)
	}
}
