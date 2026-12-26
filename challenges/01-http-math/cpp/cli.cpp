#define CPPHTTPLIB_TCP_NODELAY true

#include "mathcore.hpp"
#include "third_party/httplib.h"
#include "third_party/json.hpp"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <thread>
#include <vector>

using json = nlohmann::json;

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
    std::string payload = json{{"seed", seed}, {"iterations", iterations}}.dump();

    std::atomic<size_t> next_idx{0};
    std::atomic<size_t> fail_count{0};
    std::vector<std::vector<uint64_t>> worker_lats(concurrency);
    std::vector<std::thread> threads;
    threads.reserve(concurrency);

    auto t_start = std::chrono::steady_clock::now();
    for (size_t w = 0; w < concurrency; ++w) {
        threads.emplace_back([&, w]() {
            httplib::Client cli(host, port);
            cli.set_keep_alive(true);
            cli.set_tcp_nodelay(true);

            auto& lats = worker_lats[w];
            lats.reserve(requests / concurrency + 16);

            while (true) {
                size_t idx = next_idx.fetch_add(1, std::memory_order_relaxed);
                if (idx >= requests) break;

                auto t0 = std::chrono::steady_clock::now();
                auto res = cli.Post(path, payload, "application/json");
                if (!res || res->status != 200) {
                    fail_count.fetch_add(1, std::memory_order_relaxed);
                    continue;
                }

                try {
                    auto parsed = json::parse(res->body);
                    if (!parsed.contains("result") || parsed["result"].get<uint64_t>() != expected) {
                        fail_count.fetch_add(1, std::memory_order_relaxed);
                        continue;
                    }
                } catch (...) {
                    fail_count.fetch_add(1, std::memory_order_relaxed);
                    continue;
                }

                auto us = std::chrono::duration_cast<std::chrono::microseconds>(
                              std::chrono::steady_clock::now() - t0)
                              .count();
                lats.push_back(static_cast<uint64_t>(us));
            }
        });
    }

    for (auto& t : threads) t.join();
    auto elapsed_ns = std::chrono::duration_cast<std::chrono::nanoseconds>(
                          std::chrono::steady_clock::now() - t_start)
                          .count();

    std::vector<uint64_t> all_lats;
    all_lats.reserve(requests);
    for (const auto& wl : worker_lats) {
        all_lats.insert(all_lats.end(), wl.begin(), wl.end());
    }

    size_t fails = fail_count.load(std::memory_order_relaxed);
    if (fails > 0 || all_lats.size() != requests) {
        std::fprintf(stderr, "failed %zu/%zu requests (got %zu)\n", fails, requests, all_lats.size());
        return 1;
    }

    std::sort(all_lats.begin(), all_lats.end());
    uint64_t p50 = all_lats[all_lats.size() / 2];
    uint64_t p99 = all_lats[(all_lats.size() * 99) / 100];
    double elapsed_ms = static_cast<double>(elapsed_ns) / 1e6;
    double elapsed_s = static_cast<double>(elapsed_ns) / 1e9;
    double rps = elapsed_s > 0.0 ? static_cast<double>(requests) / elapsed_s : 0.0;

    json summary = {
        {"requests", requests},
        {"concurrency", concurrency},
        {"iterations", iterations},
        {"elapsed_ms", elapsed_ms},
        {"rps", rps},
        {"p50_us", p50},
        {"p99_us", p99},
        {"result", expected},
    };
    std::printf("%s\n", summary.dump().c_str());
    return 0;
}
