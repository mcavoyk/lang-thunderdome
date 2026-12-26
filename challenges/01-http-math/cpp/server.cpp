#include "mathcore.hpp"

#include <arpa/inet.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <sys/socket.h>
#include <unistd.h>

#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <thread>

namespace {

bool parse_u64_field(const std::string& body, const char* key, uint64_t& out) {
    std::string needle = std::string("\"") + key + "\"";
    auto pos = body.find(needle);
    if (pos == std::string::npos) return false;
    pos = body.find(':', pos + needle.size());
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

void handle_client(int fd) {
    int one = 1;
    ::setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));

    std::string buf;
    buf.reserve(4096);
    char tmp[4096];

    while (true) {
        size_t header_end = buf.find("\r\n\r\n");
        while (header_end == std::string::npos) {
            ssize_t n = ::recv(fd, tmp, sizeof(tmp), 0);
            if (n <= 0) {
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

        size_t req_end = header_end + 4 + content_len;
        while (buf.size() < req_end) {
            ssize_t n = ::recv(fd, tmp, sizeof(tmp), 0);
            if (n <= 0) {
                ::close(fd);
                return;
            }
            buf.append(tmp, static_cast<size_t>(n));
        }

        bool is_health = (buf.compare(0, 11, "GET /health") == 0);
        bool is_compute = (buf.compare(0, 13, "POST /compute") == 0);
        std::string body = buf.substr(header_end + 4, content_len);
        buf.erase(0, req_end);

        char resp[256];
        int resp_len = 0;
        if (is_health) {
            resp_len = std::snprintf(
                resp, sizeof(resp),
                "HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 2\r\nConnection: keep-alive\r\n\r\nok");
        } else if (is_compute) {
            uint64_t seed = 0, iterations = 0;
            if (!parse_u64_field(body, "seed", seed) || !parse_u64_field(body, "iterations", iterations)) {
                resp_len = std::snprintf(
                    resp, sizeof(resp),
                    "HTTP/1.1 400 Bad Request\r\nContent-Length: 8\r\nConnection: keep-alive\r\n\r\nbad json");
            } else {
                // SERVER_EDIT_MARKER
                uint64_t result = mathcore::compute(seed, iterations);
                char jbuf[64];
                int jlen = std::snprintf(jbuf, sizeof(jbuf), "{\"result\":%llu}", static_cast<unsigned long long>(result));
                resp_len = std::snprintf(
                    resp, sizeof(resp),
                    "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\nConnection: keep-alive\r\n\r\n%s",
                    jlen, jbuf);
            }
        } else {
            resp_len = std::snprintf(
                resp, sizeof(resp),
                "HTTP/1.1 404 Not Found\r\nContent-Length: 9\r\nConnection: keep-alive\r\n\r\nnot found");
        }

        if (!send_all(fd, resp, static_cast<size_t>(resp_len))) {
            ::close(fd);
            return;
        }
    }
}

} // namespace

int main(int argc, char** argv) {
    uint16_t port = 8080;
    for (int i = 1; i + 1 < argc; ++i) {
        if (std::strcmp(argv[i], "--port") == 0) {
            port = static_cast<uint16_t>(std::atoi(argv[i + 1]));
        }
    }

    int srv = ::socket(AF_INET, SOCK_STREAM, 0);
    if (srv < 0) return 1;
    int one = 1;
    ::setsockopt(srv, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));

    sockaddr_in addr{};
    addr.sin_family = AF_INET;
    addr.sin_port = htons(port);
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);

    if (::bind(srv, reinterpret_cast<sockaddr*>(&addr), sizeof(addr)) < 0) return 1;
    if (::listen(srv, 1024) < 0) return 1;

    std::fprintf(stderr, "cpp math-server listening on 127.0.0.1:%u\n", port);
    while (true) {
        int cfd = ::accept(srv, nullptr, nullptr);
        if (cfd < 0) continue;
        std::thread(handle_client, cfd).detach();
    }
}
