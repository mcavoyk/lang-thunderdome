#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PATH="$HOME/.blood/bin:$HOME/.cargo/bin:$HOME/.forge/bin:$HOME/.ftlc/bin:$PATH"
export BLOOD_CC="${BLOOD_CC:-clang}"

now_ms() {
  python3 -c 'import time; print(time.monotonic_ns() // 1_000_000)'
}

fmt_mb() {
  awk -v b="$1" 'BEGIN { printf "%.2f MB", b / 1048576 }'
}

echo "============================================================"
echo "1. RELEASE BINARY SIZES (MB, 2 decimals)"
echo "============================================================"
printf "%-22s %12s %12s\n" "Target" "math-server" "math-cli"
printf "%-22s %12s %12s\n" "------" "-----------" "--------"
for pair in \
  "Go 1.27|$ROOT/go/bin/math-server|$ROOT/go/bin/math-cli" \
  "Rust (LLVM)|$ROOT/rust/target-llvm/release/math-server|$ROOT/rust/target-llvm/release/math-cli" \
  "Rust (Forge)|$ROOT/rust/target-forge/release/math-server|$ROOT/rust/target-forge/release/math-cli" \
  "Blood 0.0.23|$ROOT/blood/bin/math-server|$ROOT/blood/bin/math-cli" \
  "C++ (g++)|$ROOT/cpp/bin-gpp/math-server|$ROOT/cpp/bin-gpp/math-cli" \
  "C++ (ftlc)|$ROOT/cpp/bin-ftlc/math-server|$ROOT/cpp/bin-ftlc/math-cli"
do
  IFS='|' read -r label srv cli <<< "$pair"
  sb=$(stat -c%s "$srv")
  cb=$(stat -c%s "$cli")
  printf "%-22s %12s %12s\n" "$label" "$(fmt_mb "$sb")" "$(fmt_mb "$cb")"
done

echo ""
echo "============================================================"
echo "2. DEV INCREMENTAL BUILD TIME (1-line edit in server handler, ms)"
echo "============================================================"

# Warm up dev targets first
(cd "$ROOT/go" && go build -o bin/math-server-dev ./cmd/server) >/dev/null 2>&1
(cd "$ROOT/rust" && RUSTFLAGS="-C linker=clang -C link-arg=-fuse-ld=mold" cargo build --target-dir target-llvm --bin math-server) >/dev/null 2>&1
(cd "$ROOT/rust" && forge build --target-dir target-forge --bin math-server) >/dev/null 2>&1
(cd "$ROOT/blood" && blood build --dev app.server.main -o bin/math-server-dev) >/dev/null 2>&1

time_inc() {
  local label="$1"
  local file="$2"
  local orig="$3"
  local mod="$4"
  local cmd="$5"

  cp "$file" "$file.bak"
  sed -i "s|$orig|$mod|" "$file"
  local t0 t1
  t0=$(now_ms)
  bash -c "$cmd" >/dev/null 2>&1
  t1=$(now_ms)
  mv "$file.bak" "$file"
  printf "%-26s %8d ms\n" "$label" $((t1 - t0))
}

time_inc "Go 1.27 (dev)" \
  "$ROOT/go/cmd/server/main.go" \
  "// SERVER_EDIT_MARKER" \
  "req.Seed ^= 0 // SERVER_EDIT_MARKER" \
  "cd '$ROOT/go' && go build -o bin/math-server-dev ./cmd/server"

time_inc "Rust (LLVM + mold dev)" \
  "$ROOT/rust/server/src/main.rs" \
  "// SERVER_EDIT_MARKER" \
  "let _bench_tag = parsed.seed ^ 0; // SERVER_EDIT_MARKER" \
  "cd '$ROOT/rust' && RUSTFLAGS='-C linker=clang -C link-arg=-fuse-ld=mold' cargo build --target-dir target-llvm --bin math-server"

time_inc "Rust (Forge dev)" \
  "$ROOT/rust/server/src/main.rs" \
  "// SERVER_EDIT_MARKER" \
  "let _bench_tag = parsed.seed ^ 0; // SERVER_EDIT_MARKER" \
  "cd '$ROOT/rust' && forge build --target-dir target-forge --bin math-server"

time_inc "Blood 0.0.23 (check)" \
  "$ROOT/blood/server.blood" \
  "// SERVER_EDIT_MARKER" \
  "let _t: u64 = req.seed ^ 0 // SERVER_EDIT_MARKER" \
  "cd '$ROOT/blood' && blood check"

time_inc "Blood 0.0.23 (dev)" \
  "$ROOT/blood/server.blood" \
  "// SERVER_EDIT_MARKER" \
  "let _t: u64 = req.seed ^ 0 // SERVER_EDIT_MARKER" \
  "cd '$ROOT/blood' && blood build --dev app.server.main -o bin/math-server-dev"

time_inc "C++ (g++ -O0 dev)" \
  "$ROOT/cpp/server.cpp" \
  "// SERVER_EDIT_MARKER" \
  "seed ^= 0; // SERVER_EDIT_MARKER" \
  "cd '$ROOT/cpp' && g++ -std=c++20 -O0 -pthread server.cpp -o bin-gpp/math-server-dev"

time_inc "C++ (ftlc -O0 dev)" \
  "$ROOT/cpp/server.cpp" \
  "// SERVER_EDIT_MARKER" \
  "seed ^= 0; // SERVER_EDIT_MARKER" \
  "cd '$ROOT/cpp' && ftlc -O0 server.cpp -o bin-ftlc/math-server-dev"

echo ""
echo "============================================================"
echo "3. SERVER THROUGHPUT, LATENCY & PEAK RSS (Control CLI: Rust LLVM)"
echo "============================================================"

CONTROL_CLI="$ROOT/rust/target-llvm/release/math-cli"

bench_server() {
  local label="$1"
  local bin="$2"
  local port="$3"

  "$bin" --port "$port" >/dev/null 2>&1 &
  local pid=$!
  trap "kill $pid 2>/dev/null || true" RETURN

  for _ in $(seq 1 60); do
    if curl -sf "http://127.0.0.1:$port/health" >/dev/null 2>&1; then
      break
    fi
    sleep 0.05
  done

  # Warmup
  "$CONTROL_CLI" --url "http://127.0.0.1:$port/compute" --concurrency 16 --requests 200 --seed 42 --iterations 100 >/dev/null

  # Regime A: Concurrency-bound (4000 reqs, 32 concurrency, 100 iters)
  local res_a
  res_a=$("$CONTROL_CLI" --url "http://127.0.0.1:$port/compute" --concurrency 32 --requests 4000 --seed 42 --iterations 100)

  # Regime B: Math-bound (1600 reqs, 16 concurrency, 100000 iters)
  local res_b
  res_b=$("$CONTROL_CLI" --url "http://127.0.0.1:$port/compute" --concurrency 16 --requests 1600 --seed 42 --iterations 100000)

  local rss_kb
  rss_kb=$(awk '/VmHWM:/ {print $2}' "/proc/$pid/status" 2>/dev/null || echo 0)
  local rss_mb
  rss_mb=$(awk -v k="$rss_kb" 'BEGIN {printf "%.2f MB", k / 1024}')

  kill "$pid" 2>/dev/null || true
  wait "$pid" 2>/dev/null || true
  trap - RETURN

  echo "--- $label (Peak RSS: $rss_mb) ---"
  echo "  Concurrency-bound (100 iters):    $res_a"
  echo "  Math-bound        (100000 iters): $res_b"
}

bench_server "Go 1.27" "$ROOT/go/bin/math-server" 18091
bench_server "Rust (LLVM)" "$ROOT/rust/target-llvm/release/math-server" 18092
bench_server "Rust (Forge)" "$ROOT/rust/target-forge/release/math-server" 18093
bench_server "Blood 0.0.23" "$ROOT/blood/bin/math-server" 18094
bench_server "C++ (g++)" "$ROOT/cpp/bin-gpp/math-server" 18095
bench_server "C++ (ftlc)" "$ROOT/cpp/bin-ftlc/math-server" 18096

echo ""
echo "============================================================"
echo "4. CLIENT CLI COMPARISON (2000 reqs, 32 conc, against Rust LLVM)"
echo "============================================================"
"$ROOT/rust/target-llvm/release/math-server" --port 18099 >/dev/null 2>&1 &
SPID=$!
trap "kill $SPID 2>/dev/null || true" EXIT
for _ in $(seq 1 60); do
  if curl -sf "http://127.0.0.1:18099/health" >/dev/null 2>&1; then break; fi
  sleep 0.05
done

for pair in \
  "Go 1.27 CLI|$ROOT/go/bin/math-cli" \
  "Rust (LLVM) CLI|$ROOT/rust/target-llvm/release/math-cli" \
  "Rust (Forge) CLI|$ROOT/rust/target-forge/release/math-cli" \
  "Blood 0.0.23 CLI|$ROOT/blood/bin/math-cli" \
  "C++ (g++) CLI|$ROOT/cpp/bin-gpp/math-cli" \
  "C++ (ftlc) CLI|$ROOT/cpp/bin-ftlc/math-cli"
do
  IFS='|' read -r label cbin <<< "$pair"
  out=$("$cbin" --url "http://127.0.0.1:18099/compute" --concurrency 32 --requests 2000 --seed 42 --iterations 100)
  echo "  $label: $out"
done
kill "$SPID" 2>/dev/null || true
wait "$SPID" 2>/dev/null || true
