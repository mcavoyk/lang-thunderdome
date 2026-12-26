#define CPPHTTPLIB_TCP_NODELAY true
#define CPPHTTPLIB_KEEPALIVE_MAX_COUNT 10000
#define CPPHTTPLIB_THREAD_POOL_COUNT 64
#define CPPHTTPLIB_LISTEN_BACKLOG 1024

#include "http_runtime.hpp"
#include "third_party/httplib.h"
#include "third_party/json.hpp"

#include <cstdio>
#include <utility>

namespace http_runtime {

using json = nlohmann::json;

int run_compute_server(int port, ComputeFn compute_fn) {
    httplib::Server svr;
    svr.set_tcp_nodelay(true);
    svr.set_keep_alive_max_count(10000);

    svr.Get("/health", [](const httplib::Request&, httplib::Response& res) {
        res.set_content("ok", "text/plain");
    });

    svr.Post("/compute", [fn = std::move(compute_fn)](const httplib::Request& req, httplib::Response& res) {
        json parsed;
        try {
            parsed = json::parse(req.body);
        } catch (const json::parse_error&) {
            res.status = 400;
            res.set_content("bad json", "text/plain");
            return;
        }

        if (!parsed.is_object() || !parsed.contains("seed") || !parsed.contains("iterations") ||
            !parsed["seed"].is_number_unsigned() || !parsed["iterations"].is_number_unsigned()) {
            res.status = 400;
            res.set_content("bad json", "text/plain");
            return;
        }

        uint64_t seed = parsed["seed"].get<uint64_t>();
        uint64_t iterations = parsed["iterations"].get<uint64_t>();
        uint64_t result = fn(seed, iterations);

        json out = {{"result", result}};
        res.set_content(out.dump(), "application/json");
    });

    std::fprintf(stderr, "cpp math-server listening on 127.0.0.1:%d\n", port);
    if (!svr.listen("127.0.0.1", port)) {
        std::fprintf(stderr, "cpp math-server failed to listen on 127.0.0.1:%d\n", port);
        return 1;
    }
    return 0;
}

std::string encode_compute_request(uint64_t seed, uint64_t iterations) {
    return json{{"seed", seed}, {"iterations", iterations}}.dump();
}

bool decode_compute_result(const std::string& body, uint64_t& out_result) {
    try {
        auto parsed = json::parse(body);
        if (!parsed.contains("result")) return false;
        out_result = parsed["result"].get<uint64_t>();
        return true;
    } catch (...) {
        return false;
    }
}

std::string encode_summary(
    size_t requests,
    size_t concurrency,
    uint64_t iterations,
    double elapsed_ms,
    double rps,
    uint64_t p50_us,
    uint64_t p99_us,
    uint64_t result) {
    json summary = {
        {"requests", requests},
        {"concurrency", concurrency},
        {"iterations", iterations},
        {"elapsed_ms", elapsed_ms},
        {"rps", rps},
        {"p50_us", p50_us},
        {"p99_us", p99_us},
        {"result", result},
    };
    return summary.dump();
}

struct HttpClient::Impl {
    httplib::Client cli;

    Impl(const std::string& host, int port) : cli(host, port) {
        cli.set_keep_alive(true);
        cli.set_tcp_nodelay(true);
    }
};

HttpClient::HttpClient(const std::string& host, int port)
    : impl_(std::make_unique<Impl>(host, port)) {}

HttpClient::~HttpClient() = default;

bool HttpClient::post_json(
    const std::string& path,
    const std::string& body,
    int& out_status,
    std::string& out_body) {
    auto res = impl_->cli.Post(path, body, "application/json");
    if (!res) return false;
    out_status = res->status;
    out_body = std::move(res->body);
    return true;
}

}  // namespace http_runtime
