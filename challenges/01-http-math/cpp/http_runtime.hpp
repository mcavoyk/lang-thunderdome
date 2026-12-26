#pragma once

#include <cstddef>
#include <cstdint>
#include <functional>
#include <memory>
#include <string>

namespace http_runtime {

using ComputeFn = std::function<uint64_t(uint64_t seed, uint64_t iterations)>;

int run_compute_server(int port, ComputeFn compute_fn);

std::string encode_compute_request(uint64_t seed, uint64_t iterations);
bool decode_compute_result(const std::string& body, uint64_t& out_result);
std::string encode_summary(
    size_t requests,
    size_t concurrency,
    uint64_t iterations,
    double elapsed_ms,
    double rps,
    uint64_t p50_us,
    uint64_t p99_us,
    uint64_t result);

class HttpClient {
public:
    HttpClient(const std::string& host, int port);
    ~HttpClient();
    HttpClient(const HttpClient&) = delete;
    HttpClient& operator=(const HttpClient&) = delete;

    bool post_json(const std::string& path, const std::string& body, int& out_status, std::string& out_body);

private:
    struct Impl;
    std::unique_ptr<Impl> impl_;
};

}  // namespace http_runtime
