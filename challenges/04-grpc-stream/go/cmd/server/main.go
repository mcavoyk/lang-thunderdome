// Command server is the Go contender: a cleartext gRPC server on 127.0.0.1.
package main

import (
	"context"
	"flag"
	"fmt"
	"log"
	"net"
	"os"
	"os/signal"
	"sync/atomic"
	"syscall"

	"google.golang.org/grpc"
	"google.golang.org/grpc/tap"

	"grpc-stream/internal/shop"
	pb "grpc-stream/internal/shoppb"
)

// counter counts calls when they arrive, before any decoding, and again when a handler
// succeeds. The difference is every failed call, including those refused before a handler runs.
type counter struct {
	calls, ok atomic.Uint64
}

func (c *counter) arrived(ctx context.Context, _ *tap.Info) (context.Context, error) {
	c.calls.Add(1)
	return ctx, nil
}

func (c *counter) unary(ctx context.Context, req any, _ *grpc.UnaryServerInfo, next grpc.UnaryHandler) (any, error) {
	reply, err := next(ctx, req)
	if err == nil {
		c.ok.Add(1)
	}
	return reply, err
}

func (c *counter) stream(srv any, ss grpc.ServerStream, _ *grpc.StreamServerInfo, next grpc.StreamHandler) error {
	err := next(srv, ss)
	if err == nil {
		c.ok.Add(1)
	}
	return err
}

func main() {
	port := flag.Int("port", 0, "port to listen on")
	flag.Parse()

	listener, err := net.Listen("tcp", fmt.Sprintf("127.0.0.1:%d", *port))
	if err != nil {
		log.Fatal(err)
	}
	var count counter
	server := grpc.NewServer(
		grpc.InitialWindowSize(1<<20),
		grpc.InitialConnWindowSize(4<<20),
		grpc.InTapHandle(count.arrived),
		grpc.UnaryInterceptor(count.unary),
		grpc.StreamInterceptor(count.stream),
	)
	pb.RegisterShopServer(server, shop.Service{})

	stop := make(chan os.Signal, 1)
	signal.Notify(stop, syscall.SIGTERM, os.Interrupt)
	go func() {
		<-stop
		server.Stop()
	}()
	if err := server.Serve(listener); err != nil {
		log.Fatal(err)
	}
	calls := count.calls.Load()
	fmt.Printf("{\"calls\": %d, \"failed\": %d}\n", calls, calls-count.ok.Load())
}
