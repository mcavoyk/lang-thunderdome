package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"log"
	"net/http"

	"language-test-go/internal/mathcore"
)

type computeRequest struct {
	Seed       uint64 `json:"seed"`
	Iterations uint64 `json:"iterations"`
}

type computeResponse struct {
	Result uint64 `json:"result"`
}

func main() {
	port := flag.Int("port", 8080, "port to listen on")
	flag.Parse()

	mux := http.NewServeMux()
	mux.HandleFunc("GET /health", func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusOK)
		_, _ = w.Write([]byte("ok"))
	})
	mux.HandleFunc("POST /compute", func(w http.ResponseWriter, r *http.Request) {
		var req computeRequest
		if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
			http.Error(w, "bad json", http.StatusBadRequest)
			return
		}
		// SERVER_EDIT_MARKER
		res := mathcore.Compute(req.Seed, req.Iterations)
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(computeResponse{Result: res})
	})

	addr := fmt.Sprintf("127.0.0.1:%d", *port)
	srv := &http.Server{
		Addr:    addr,
		Handler: mux,
	}
	log.Printf("go math-server listening on %s", addr)
	if err := srv.ListenAndServe(); err != nil {
		log.Fatal(err)
	}
}
