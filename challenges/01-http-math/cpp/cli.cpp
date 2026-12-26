#include "http_runtime.hpp"
#include "mathcore.hpp"

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>

int main(int argc, char** argv) {
    std::string url = "http://127.0.0.1:8080/compute";
    size_t concurrency = 32;
    size_t requests = 2000;
    uint64_t seed = 42;
    uint64_t iterations = 1000;

    for (int i = 1; i + 1 < argc; ++i) {
        if (std::strcmp(argv[i], "--url") == 0) url = argv[++i];
        else if (std::strcmp(argv[i], "--concurrency") == 0) concurrency = std::strtoull(argv[++i], nullptr, 10);
        else if (std::strcmp(argv[i], "--requests") == 0) requests = std::strtoull(argv[++i], nullptr, 10);
        else if (std::strcmp(argv[i], "--seed") == 0) seed = std::strtoull(argv[++i], nullptr, 10);
        else if (std::strcmp(argv[i], "--iterations") == 0) iterations = std::strtoull(argv[++i], nullptr, 10);
    }

    // Parse http://host:port/path
    std::string rest = url.rfind("http://", 0) == 0 ? url.substr(7) : url;
    auto slash = rest.find('/');
    std::string hostport = slash == std::string::npos ? rest : rest.substr(0, slash);
    std::string path = slash == std::string::npos ? "/compute" : rest.substr(slash);
    auto colon = hostport.find(':');
    std::string host = colon == std::string::npos ? hostport : hostport.substr(0, colon);
    int port = colon == std::string::npos ? 80 : std::atoi(hostport.c_str() + colon + 1);

    uint64_t expected = mathcore::compute(seed, iterations);
    std::string payload = http_runtime::encode_compute_request(seed, iterations);

    auto res = http_runtime::run_load_client(
        host, port, path, payload, concurrency, requests, expected);

    if (res.failed > 0 || res.latencies_us.size() != requests) {
        std::fprintf(stderr, "failed %zu/%zu requests (got %zu)\n", res.failed, requests, res.latencies_us.size());
        return 1;
    }

    std::sort(res.latencies_us.begin(), res.latencies_us.end());
    uint64_t p50 = res.latencies_us[res.latencies_us.size() / 2];
    uint64_t p99 = res.latencies_us[(res.latencies_us.size() * 99) / 100];
    double elapsed_s = res.elapsed_ms / 1e3;
    double rps = elapsed_s > 0.0 ? static_cast<double>(requests) / elapsed_s : 0.0;

    std::string out = http_runtime::encode_summary(
        requests, concurrency, iterations, res.elapsed_ms, rps, p50, p99, expected);
    std::printf("%s\n", out.c_str());
    return 0;
}
