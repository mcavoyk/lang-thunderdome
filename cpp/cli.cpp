#include "mathcore.hpp"

#include <arpa/inet.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <sys/socket.h>
#include <unistd.h>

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

namespace {

bool parse_result(const std::string& body, uint64_t& out) {
    auto pos = body.find("\"result\"");
    if (pos == std::string::npos) return false;
    pos = body.find(':', pos + 8);
    if (pos == std::string::npos) return false;
    ++pos;
    while (pos < body.size() && (body[pos] == ' ' || body[pos] == '\t')) ++pos;
    if (pos >= body.size() || body[pos] < '0' || body[pos] > '9') return false;
    uint64_t val = 0;
    while (pos < body.size() && body[pos] >= '0' && body[pos] <= '9') {
        val = val * 10 + static_cast<uint64_t>(body[pos] - '0');
        ++pos;
    }
    out = val;
    return true;
}

bool send_all(int fd, const char* data, size_t len) {
    size_t sent = 0;
    while (sent < len) {
        ssize_t n = ::send(fd, data + sent, len - sent, MSG_NOSIGNAL);
        if (n <= 0) return false;
        sent += static_cast<size_t>(n);
    }
    return true;
}

} // namespace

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
    uint16_t port = colon == std::string::npos ? 80 : static_cast<uint16_t>(std::atoi(hostport.c_str() + colon + 1));

    uint64_t expected = mathcore::compute(seed, iterations);
    char body_buf[128];
    int body_len = std::snprintf(
        body_buf, sizeof(body_buf),
        "{\"seed\":%llu,\"iterations\":%llu}",
        static_cast<unsigned long long>(seed),
        static_cast<unsigned long long>(iterations));

    char req_buf[512];
    int req_len = std::snprintf(
        req_buf, sizeof(req_buf),
        "POST %s HTTP/1.1\r\nHost: %s:%u\r\nContent-Type: application/json\r\nContent-Length: %d\r\nConnection: keep-alive\r\n\r\n%s",
        path.c_str(), host.c_str(), port, body_len, body_buf);
    std::string req_str(req_buf, static_cast<size_t>(req_len));

    std::atomic<size_t> next_idx{0};
    std::atomic<size_t> fail_count{0};
    std::vector<std::vector<uint64_t>> worker_lats(concurrency);
    std::vector<std::thread> threads;
    threads.reserve(concurrency);

    auto t_start = std::chrono::steady_clock::now();
    for (size_t w = 0; w < concurrency; ++w) {
        threads.emplace_back([&, w]() {
            int fd = ::socket(AF_INET, SOCK_STREAM, 0);
            if (fd < 0) {
                fail_count.fetch_add(1, std::memory_order_relaxed);
                return;
            }
            int one = 1;
            ::setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));

            sockaddr_in addr{};
            addr.sin_family = AF_INET;
            addr.sin_port = htons(port);
            ::inet_pton(AF_INET, host.c_str(), &addr.sin_addr);
            if (::connect(fd, reinterpret_cast<sockaddr*>(&addr), sizeof(addr)) < 0) {
                ::close(fd);
                fail_count.fetch_add(1, std::memory_order_relaxed);
                return;
            }

            std::string buf;
            buf.reserve(4096);
            char tmp[4096];
            auto& lats = worker_lats[w];

            while (true) {
                size_t idx = next_idx.fetch_add(1, std::memory_order_relaxed);
                if (idx >= requests) break;

                auto t0 = std::chrono::steady_clock::now();
                if (!send_all(fd, req_str.data(), req_str.size())) {
                    fail_count.fetch_add(1, std::memory_order_relaxed);
                    break;
                }

                size_t header_end = buf.find("\r\n\r\n");
                while (header_end == std::string::npos) {
                    ssize_t n = ::recv(fd, tmp, sizeof(tmp), 0);
                    if (n <= 0) {
                        fail_count.fetch_add(1, std::memory_order_relaxed);
                        ::close(fd);
                        return;
                    }
                    buf.append(tmp, static_cast<size_t>(n));
                    header_end = buf.find("\r\n\r\n");
                }

                size_t content_len = 0;
                {
                    size_t cl = buf.find("Content-Length:");
                    if (cl == std::string::npos) cl = buf.find("content-length:");
                    if (cl != std::string::npos && cl < header_end) {
                        cl += 15;
                        while (cl < header_end && buf[cl] == ' ') ++cl;
                        content_len = std::strtoull(buf.c_str() + cl, nullptr, 10);
                    }
                }

                size_t resp_end = header_end + 4 + content_len;
                while (buf.size() < resp_end) {
                    ssize_t n = ::recv(fd, tmp, sizeof(tmp), 0);
                    if (n <= 0) {
                        fail_count.fetch_add(1, std::memory_order_relaxed);
                        ::close(fd);
                        return;
                    }
                    buf.append(tmp, static_cast<size_t>(n));
                }

                std::string body = buf.substr(header_end + 4, content_len);
                buf.erase(0, resp_end);

                uint64_t got = 0;
                if (!parse_result(body, got) || got != expected) {
                    fail_count.fetch_add(1, std::memory_order_relaxed);
                    continue;
                }
                auto us = std::chrono::duration_cast<std::chrono::microseconds>(
                              std::chrono::steady_clock::now() - t0)
                              .count();
                lats.push_back(static_cast<uint64_t>(us));
            }
            ::close(fd);
        });
    }

    for (auto& t : threads) t.join();
    auto elapsed = std::chrono::steady_clock::now() - t_start;

    std::vector<uint64_t> all_lats;
    all_lats.reserve(requests);
    for (auto& v : worker_lats) {
        all_lats.insert(all_lats.end(), v.begin(), v.end());
    }

    if (fail_count.load() > 0 || all_lats.size() != requests) {
        std::fprintf(stderr, "failed %zu/%zu requests (got %zu)\n", fail_count.load(), requests, all_lats.size());
        return 1;
    }

    std::sort(all_lats.begin(), all_lats.end());
    uint64_t p50 = all_lats[all_lats.size() / 2];
    uint64_t p99 = all_lats[(all_lats.size() * 99) / 100];
    double elapsed_ms = std::chrono::duration<double, std::milli>(elapsed).count();
    double rps = static_cast<double>(requests) / std::chrono::duration<double>(elapsed).count();

    std::printf(
        "{\"requests\":%zu,\"concurrency\":%zu,\"iterations\":%llu,\"elapsed_ms\":%.3f,\"rps\":%.2f,\"p50_us\":%llu,\"p99_us\":%llu,\"result\":%llu}\n",
        requests, concurrency, static_cast<unsigned long long>(iterations),
        elapsed_ms, rps,
        static_cast<unsigned long long>(p50),
        static_cast<unsigned long long>(p99),
        static_cast<unsigned long long>(expected));
    return 0;
}
