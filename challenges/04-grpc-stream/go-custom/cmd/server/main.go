// Command server is the custom Go contender: a cleartext gRPC server on 127.0.0.1, with its own gRPC
// library (../../rpc) and message handling written by hand for each call.
package main

import (
	"flag"
	"fmt"
	"log"
	"os"
	"os/signal"
	"syscall"

	"grpc-stream/custom/rpc"
	"grpc-stream/custom/shop"
)

func run(port int) error {
	stop := make(chan os.Signal, 1)
	signal.Notify(stop, syscall.SIGTERM)
	server, err := rpc.Start(port, shop.Methods, shop.New)
	if err != nil {
		return err
	}
	<-stop
	counts, err := server.Stop()
	if err != nil {
		return err
	}
	fmt.Printf("{\"calls\": %d, \"failed\": %d}\n", counts.Calls, counts.Calls-counts.Succeeded)
	return nil
}

func main() {
	port := flag.Int("port", 0, "port to listen on")
	flag.Parse()
	if err := run(*port); err != nil {
		log.Fatal(err)
	}
}
