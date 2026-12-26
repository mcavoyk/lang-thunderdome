#pragma once

#include <cstddef>
#include <cstdint>
#include <string>
#include <string_view>
#include <vector>

namespace http_runtime {

using ComputeFn = uint64_t (*)(uint64_t seed, uint64_t iterations);

int run_compute_server(int port, ComputeFn compute_fn);

struct LoadClientResult {
    size_t failed = 0;
    double elapsed_ms = 0.0;
    std::vector<uint64_t> latencies_us;
};

LoadClientResult run_load_client(
    std::string_view host,
    int port,
    std::string_view path,
    std::string_view body,
    size_t concurrency,
    size_t requests,
    uint64_t expected_result);

std::string encode_compute_request(uint64_t seed, uint64_t iterations);
std::string encode_summary(
    size_t requests,
    size_t concurrency,
    uint64_t iterations,
    double elapsed_ms,
    double rps,
    uint64_t p50_us,
    uint64_t p99_us,
    uint64_t result);

}  // namespace http_runtime
