#include "http_runtime.hpp"

#include "llhttp.h"
#include "simdjson.h"

#include <arpa/inet.h>
#include <cerrno>
#include <charconv>
#include <chrono>
#include <csignal>
#include <cstdio>
#include <cstring>
#include <memory>
#include <netdb.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <string>
#include <string_view>
#include <sys/epoll.h>
#include <sys/socket.h>
#include <thread>
#include <unistd.h>
#include <unordered_map>
#include <vector>

namespace http_runtime {

namespace {

constexpr size_t kReadBufCap = 8192;
constexpr int kMaxEvents = 128;

bool set_nonblocking_nodelay(int fd) {
    int one = 1;
    setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));
    return true;
}

int create_listen_socket(int port) {
    int fd = ::socket(AF_INET, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    if (fd < 0) return -1;

    int one = 1;
    setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
    setsockopt(fd, SOL_SOCKET, SO_REUSEPORT, &one, sizeof(one));
    setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));

    sockaddr_in addr{};
    addr.sin_family = AF_INET;
    addr.sin_port = htons(static_cast<uint16_t>(port));
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);

    if (::bind(fd, reinterpret_cast<sockaddr*>(&addr), sizeof(addr)) < 0) {
        ::close(fd);
        return -1;
    }
    if (::listen(fd, 1024) < 0) {
        ::close(fd);
        return -1;
    }
    return fd;
}

bool parse_compute_request(
    simdjson::ondemand::parser& parser,
    std::string& body_with_padding,
    size_t body_len,
    uint64_t& out_seed,
    uint64_t& out_iterations) {
    if (body_len == 0) return false;
    // Ensure SIMDJSON_PADDING trailing zero bytes exist.
    if (body_with_padding.size() < body_len + simdjson::SIMDJSON_PADDING) {
        body_with_padding.resize(body_len + simdjson::SIMDJSON_PADDING, '\0');
    } else {
        std::memset(body_with_padding.data() + body_len, 0, simdjson::SIMDJSON_PADDING);
    }

    simdjson::padded_string_view psv(body_with_padding.data(), body_len, body_with_padding.size());
    simdjson::ondemand::document doc;
    if (parser.iterate(psv).get(doc) != simdjson::SUCCESS) return false;

    simdjson::ondemand::object obj;
    if (doc.get_object().get(obj) != simdjson::SUCCESS) return false;

    bool has_seed = false;
    bool has_iters = false;
    for (auto field : obj) {
        std::string_view key;
        if (field.unescaped_key().get(key) != simdjson::SUCCESS) return false;
        if (key == "seed") {
            if (field.value().get_uint64().get(out_seed) != simdjson::SUCCESS) return false;
            has_seed = true;
        } else if (key == "iterations") {
            if (field.value().get_uint64().get(out_iterations) != simdjson::SUCCESS) return false;
            has_iters = true;
        }
    }
    return has_seed && has_iters;
}

bool parse_compute_response(
    simdjson::ondemand::parser& parser,
    std::string& body_with_padding,
    size_t body_len,
    uint64_t& out_result) {
    if (body_len == 0) return false;
    if (body_with_padding.size() < body_len + simdjson::SIMDJSON_PADDING) {
        body_with_padding.resize(body_len + simdjson::SIMDJSON_PADDING, '\0');
    } else {
        std::memset(body_with_padding.data() + body_len, 0, simdjson::SIMDJSON_PADDING);
    }

    simdjson::padded_string_view psv(body_with_padding.data(), body_len, body_with_padding.size());
    simdjson::ondemand::document doc;
    if (parser.iterate(psv).get(doc) != simdjson::SUCCESS) return false;

    simdjson::ondemand::object obj;
    if (doc.get_object().get(obj) != simdjson::SUCCESS) return false;

    for (auto field : obj) {
        std::string_view key;
        if (field.unescaped_key().get(key) != simdjson::SUCCESS) return false;
        if (key == "result") {
            return field.value().get_uint64().get(out_result) == simdjson::SUCCESS;
        }
    }
    return false;
}

void append_response(
    std::string& out,
    std::string_view status_line,
    std::string_view content_type,
    std::string_view body,
    bool keep_alive) {
    out.append(status_line);
    out.append("\r\nContent-Type: ");
    out.append(content_type);
    out.append("\r\nContent-Length: ");
    char len_buf[24];
    auto [ptr, ec] = std::to_chars(len_buf, len_buf + sizeof(len_buf), body.size());
    out.append(len_buf, static_cast<size_t>(ptr - len_buf));
    out.append(keep_alive ? "\r\nConnection: keep-alive\r\n\r\n" : "\r\nConnection: close\r\n\r\n");
    out.append(body);
}

struct ServerConn {
    int fd = -1;
    llhttp_t parser{};
    std::string url;
    std::string body;
    size_t body_len = 0;
    std::string out_buf;
    size_t out_off = 0;
    bool keep_alive = true;
    bool close_after_write = false;
    bool epoll_out_armed = false;

    ComputeFn compute_fn = nullptr;
    simdjson::ondemand::parser* json_parser = nullptr;

    void reset_request() {
        url.clear();
        body_len = 0;
    }
};

int srv_on_message_begin(llhttp_t* p) {
    auto* c = static_cast<ServerConn*>(p->data);
    c->reset_request();
    return 0;
}

int srv_on_url(llhttp_t* p, const char* at, size_t length) {
    auto* c = static_cast<ServerConn*>(p->data);
    c->url.append(at, length);
    return 0;
}

int srv_on_body(llhttp_t* p, const char* at, size_t length) {
    auto* c = static_cast<ServerConn*>(p->data);
    size_t needed = c->body_len + length + simdjson::SIMDJSON_PADDING;
    if (c->body.size() < needed) {
        c->body.resize(needed);
    }
    std::memcpy(c->body.data() + c->body_len, at, length);
    c->body_len += length;
    return 0;
}

int srv_on_message_complete(llhttp_t* p) {
    auto* c = static_cast<ServerConn*>(p->data);
    bool ka = llhttp_should_keep_alive(p) != 0;
    c->keep_alive = ka;
    if (!ka) c->close_after_write = true;

    // Strip query string if present
    std::string_view path(c->url);
    auto qpos = path.find('?');
    if (qpos != std::string_view::npos) path = path.substr(0, qpos);

    if (p->method == HTTP_POST && path == "/compute") {
        uint64_t seed = 0;
        uint64_t iterations = 0;
        if (!parse_compute_request(*c->json_parser, c->body, c->body_len, seed, iterations)) {
            append_response(c->out_buf, "HTTP/1.1 400 Bad Request", "text/plain", "bad json", ka);
            return 0;
        }
        uint64_t result = c->compute_fn(seed, iterations);
        char json_buf[48];
        std::memcpy(json_buf, "{\"result\":", 10);
        auto [ptr, ec] = std::to_chars(json_buf + 10, json_buf + sizeof(json_buf) - 1, result);
        *ptr++ = '}';
        append_response(
            c->out_buf,
            "HTTP/1.1 200 OK",
            "application/json",
            std::string_view(json_buf, static_cast<size_t>(ptr - json_buf)),
            ka);
    } else if (p->method == HTTP_GET && path == "/health") {
        append_response(c->out_buf, "HTTP/1.1 200 OK", "text/plain", "ok", ka);
    } else {
        append_response(c->out_buf, "HTTP/1.1 404 Not Found", "text/plain", "not found", ka);
    }
    return 0;
}

void run_server_shard(int listen_fd, ComputeFn compute_fn) {
    int epfd = ::epoll_create1(EPOLL_CLOEXEC);
    if (epfd < 0) return;

    epoll_event lev{};
    lev.events = EPOLLIN;
    lev.data.fd = listen_fd;
    ::epoll_ctl(epfd, EPOLL_CTL_ADD, listen_fd, &lev);

    llhttp_settings_t settings{};
    llhttp_settings_init(&settings);
    settings.on_message_begin = srv_on_message_begin;
    settings.on_url = srv_on_url;
    settings.on_body = srv_on_body;
    settings.on_message_complete = srv_on_message_complete;

    simdjson::ondemand::parser json_parser;
    std::unordered_map<int, std::unique_ptr<ServerConn>> conns;
    std::vector<char> read_buf(kReadBufCap);
    epoll_event events[kMaxEvents];

    auto close_conn = [&](int fd) {
        ::epoll_ctl(epfd, EPOLL_CTL_DEL, fd, nullptr);
        ::close(fd);
        conns.erase(fd);
    };

    auto flush_out = [&](ServerConn& c) -> bool {
        while (c.out_off < c.out_buf.size()) {
            ssize_t n = ::send(
                c.fd,
                c.out_buf.data() + c.out_off,
                c.out_buf.size() - c.out_off,
                MSG_NOSIGNAL);
            if (n > 0) {
                c.out_off += static_cast<size_t>(n);
            } else if (n < 0 && errno == EINTR) {
                continue;
            } else if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
                if (!c.epoll_out_armed) {
                    epoll_event ev{};
                    ev.events = EPOLLIN | EPOLLOUT | EPOLLRDHUP;
                    ev.data.fd = c.fd;
                    ::epoll_ctl(epfd, EPOLL_CTL_MOD, c.fd, &ev);
                    c.epoll_out_armed = true;
                }
                return true;
            } else {
                return false;
            }
        }
        c.out_buf.clear();
        c.out_off = 0;
        if (c.epoll_out_armed) {
            epoll_event ev{};
            ev.events = EPOLLIN | EPOLLRDHUP;
            ev.data.fd = c.fd;
            ::epoll_ctl(epfd, EPOLL_CTL_MOD, c.fd, &ev);
            c.epoll_out_armed = false;
        }
        return !c.close_after_write;
    };

    while (true) {
        int nfds = ::epoll_wait(epfd, events, kMaxEvents, -1);
        if (nfds < 0) {
            if (errno == EINTR) continue;
            break;
        }

        for (int i = 0; i < nfds; ++i) {
            int fd = events[i].data.fd;
            uint32_t ev = events[i].events;

            if (fd == listen_fd) {
                while (true) {
                    int cfd = ::accept4(listen_fd, nullptr, nullptr, SOCK_NONBLOCK | SOCK_CLOEXEC);
                    if (cfd < 0) {
                        if (errno == EAGAIN || errno == EWOULDBLOCK) break;
                        if (errno == EINTR) continue;
                        break;
                    }
                    set_nonblocking_nodelay(cfd);

                    auto conn = std::make_unique<ServerConn>();
                    conn->fd = cfd;
                    conn->compute_fn = compute_fn;
                    conn->json_parser = &json_parser;
                    conn->url.reserve(64);
                    conn->body.resize(256 + simdjson::SIMDJSON_PADDING);
                    conn->out_buf.reserve(256);
                    llhttp_init(&conn->parser, HTTP_REQUEST, &settings);
                    conn->parser.data = conn.get();

                    epoll_event cev{};
                    cev.events = EPOLLIN | EPOLLRDHUP;
                    cev.data.fd = cfd;
                    if (::epoll_ctl(epfd, EPOLL_CTL_ADD, cfd, &cev) == 0) {
                        conns.emplace(cfd, std::move(conn));
                    } else {
                        ::close(cfd);
                    }
                }
                continue;
            }

            auto it = conns.find(fd);
            if (it == conns.end()) continue;
            ServerConn& c = *it->second;

            if (ev & (EPOLLERR | EPOLLHUP)) {
                close_conn(fd);
                continue;
            }

            if (ev & EPOLLOUT) {
                if (!flush_out(c)) {
                    close_conn(fd);
                    continue;
                }
            }

            if (ev & EPOLLIN) {
                bool alive = true;
                while (true) {
                    ssize_t n = ::recv(fd, read_buf.data(), read_buf.size(), 0);
                    if (n > 0) {
                        llhttp_errno_t err = llhttp_execute(&c.parser, read_buf.data(), static_cast<size_t>(n));
                        if (err != HPE_OK) {
                            alive = false;
                            break;
                        }
                        if (!c.out_buf.empty()) {
                            if (!flush_out(c)) {
                                alive = false;
                                break;
                            }
                        }
                        if (static_cast<size_t>(n) < read_buf.size()) break;
                    } else if (n == 0) {
                        alive = false;
                        break;
                    } else if (errno == EINTR) {
                        continue;
                    } else if (errno == EAGAIN || errno == EWOULDBLOCK) {
                        break;
                    } else {
                        alive = false;
                        break;
                    }
                }
                if (!alive || (ev & EPOLLRDHUP)) {
                    close_conn(fd);
                }
            } else if (ev & EPOLLRDHUP) {
                close_conn(fd);
            }
        }
    }

    ::close(epfd);
}

// --- Client implementation ---

struct ClientParseState {
    int status = 0;
    std::string body;
    size_t body_len = 0;
    bool complete = false;
    bool keep_alive = true;

    void reset() {
        status = 0;
        body_len = 0;
        complete = false;
        keep_alive = true;
    }
};

int cli_on_body(llhttp_t* p, const char* at, size_t length) {
    auto* s = static_cast<ClientParseState*>(p->data);
    size_t needed = s->body_len + length + simdjson::SIMDJSON_PADDING;
    if (s->body.size() < needed) {
        s->body.resize(needed);
    }
    std::memcpy(s->body.data() + s->body_len, at, length);
    s->body_len += length;
    return 0;
}

int cli_on_message_complete(llhttp_t* p) {
    auto* s = static_cast<ClientParseState*>(p->data);
    s->status = static_cast<int>(p->status_code);
    s->keep_alive = llhttp_should_keep_alive(p) != 0;
    s->complete = true;
    return 0;
}

}  // namespace

int run_compute_server(int port, ComputeFn compute_fn) {
    ::signal(SIGPIPE, SIG_IGN);

    unsigned int num_threads = std::thread::hardware_concurrency();
    if (num_threads == 0) num_threads = 4;

    std::vector<int> listen_fds;
    listen_fds.reserve(num_threads);
    for (unsigned int i = 0; i < num_threads; ++i) {
        int lfd = create_listen_socket(port);
        if (lfd < 0) {
            for (int fd : listen_fds) ::close(fd);
            std::fprintf(stderr, "cpp math-server failed to listen on 127.0.0.1:%d\n", port);
            return 1;
        }
        listen_fds.push_back(lfd);
    }

    std::fprintf(stderr, "cpp math-server listening on 127.0.0.1:%d (%u epoll shards)\n", port, num_threads);

    std::vector<std::thread> workers;
    workers.reserve(num_threads - 1);
    for (unsigned int i = 1; i < num_threads; ++i) {
        workers.emplace_back(run_server_shard, listen_fds[i], compute_fn);
    }
    run_server_shard(listen_fds[0], compute_fn);

    for (auto& w : workers) w.join();
    for (int fd : listen_fds) ::close(fd);
    return 0;
}

std::string encode_compute_request(uint64_t seed, uint64_t iterations) {
    char buf[96];
    char* p = buf;
    std::memcpy(p, "{\"seed\":", 8);
    p += 8;
    p = std::to_chars(p, buf + sizeof(buf), seed).ptr;
    std::memcpy(p, ",\"iterations\":", 14);
    p += 14;
    p = std::to_chars(p, buf + sizeof(buf), iterations).ptr;
    *p++ = '}';
    return std::string(buf, static_cast<size_t>(p - buf));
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
    char buf[512];
    int n = std::snprintf(
        buf,
        sizeof(buf),
        "{\"requests\":%zu,\"concurrency\":%zu,\"iterations\":%llu,"
        "\"elapsed_ms\":%.4f,\"rps\":%.2f,\"p50_us\":%llu,\"p99_us\":%llu,\"result\":%llu}",
        requests,
        concurrency,
        static_cast<unsigned long long>(iterations),
        elapsed_ms,
        rps,
        static_cast<unsigned long long>(p50_us),
        static_cast<unsigned long long>(p99_us),
        static_cast<unsigned long long>(result));
    if (n <= 0) return "{}";
    return std::string(buf, static_cast<size_t>(n));
}

LoadClientResult run_load_client(
    std::string_view host,
    int port,
    std::string_view path,
    std::string_view body,
    size_t concurrency,
    size_t requests,
    uint64_t expected_result) {
    ::signal(SIGPIPE, SIG_IGN);

    LoadClientResult res;
    res.latencies_us.reserve(requests);
    if (requests == 0 || concurrency == 0) return res;

    // Resolve address once before timing
    sockaddr_in addr{};
    addr.sin_family = AF_INET;
    addr.sin_port = htons(static_cast<uint16_t>(port));
    std::string host_str(host);
    bool resolved = (::inet_pton(AF_INET, host_str.c_str(), &addr.sin_addr) == 1);
    if (!resolved) {
        addrinfo hints{};
        hints.ai_family = AF_INET;
        hints.ai_socktype = SOCK_STREAM;
        addrinfo* ai = nullptr;
        std::string port_str = std::to_string(port);
        if (::getaddrinfo(host_str.c_str(), port_str.c_str(), &hints, &ai) == 0 && ai) {
            std::memcpy(&addr, ai->ai_addr, sizeof(addr));
            resolved = true;
            ::freeaddrinfo(ai);
        }
    }
    if (!resolved) {
        res.failed = requests;
        return res;
    }

    // Pre-format the HTTP/1.1 POST request once
    std::string req_buf;
    req_buf.reserve(128 + path.size() + host.size() + body.size());
    req_buf.append("POST ");
    req_buf.append(path);
    req_buf.append(" HTTP/1.1\r\nHost: ");
    req_buf.append(host);
    req_buf.push_back(':');
    {
        char pbuf[16];
        auto [pptr, ec] = std::to_chars(pbuf, pbuf + sizeof(pbuf), port);
        req_buf.append(pbuf, static_cast<size_t>(pptr - pbuf));
    }
    req_buf.append("\r\nContent-Type: application/json\r\nContent-Length: ");
    {
        char lbuf[24];
        auto [lptr, ec] = std::to_chars(lbuf, lbuf + sizeof(lbuf), body.size());
        req_buf.append(lbuf, static_cast<size_t>(lptr - lbuf));
    }
    req_buf.append("\r\nConnection: keep-alive\r\n\r\n");
    req_buf.append(body);

    int epfd = ::epoll_create1(EPOLL_CLOEXEC);
    if (epfd < 0) {
        res.failed = requests;
        return res;
    }

    llhttp_settings_t settings{};
    llhttp_settings_init(&settings);
    settings.on_body = cli_on_body;
    settings.on_message_complete = cli_on_message_complete;

    simdjson::ondemand::parser json_parser;

    struct ClientConn {
        int fd = -1;
        bool connecting = false;
        bool epoll_out_armed = false;
        size_t send_off = 0;
        bool in_flight = false;
        std::chrono::steady_clock::time_point req_start{};
        llhttp_t parser{};
        ClientParseState state;
    };

    size_t num_conns = std::min(concurrency, requests);
    std::vector<ClientConn> pool(num_conns);
    std::vector<char> read_buf(kReadBufCap);

    auto arm = [&](int fd, uint32_t ev, uint32_t idx, bool add) {
        epoll_event e{};
        e.events = ev;
        e.data.u32 = idx;
        ::epoll_ctl(epfd, add ? EPOLL_CTL_ADD : EPOLL_CTL_MOD, fd, &e);
    };

    auto close_slot = [&](ClientConn& c) {
        if (c.fd >= 0) {
            ::epoll_ctl(epfd, EPOLL_CTL_DEL, c.fd, nullptr);
            ::close(c.fd);
            c.fd = -1;
        }
        c.connecting = false;
        c.epoll_out_armed = false;
        c.in_flight = false;
        c.send_off = 0;
    };

    size_t dispatched = 0;
    size_t active_conns = 0;

    auto send_next = [&](uint32_t idx) -> bool {
        ClientConn& c = pool[idx];
        if (!c.in_flight) {
            if (dispatched >= requests) {
                close_slot(c);
                --active_conns;
                return true;
            }
            ++dispatched;
            c.in_flight = true;
            c.send_off = 0;
            c.state.reset();
            c.req_start = std::chrono::steady_clock::now();
        }
        while (c.send_off < req_buf.size()) {
            ssize_t n = ::send(
                c.fd,
                req_buf.data() + c.send_off,
                req_buf.size() - c.send_off,
                MSG_NOSIGNAL);
            if (n > 0) {
                c.send_off += static_cast<size_t>(n);
            } else if (n < 0 && errno == EINTR) {
                continue;
            } else if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
                if (!c.epoll_out_armed) {
                    arm(c.fd, EPOLLIN | EPOLLOUT | EPOLLRDHUP, idx, false);
                    c.epoll_out_armed = true;
                }
                return true;
            } else {
                return false;
            }
        }
        if (c.epoll_out_armed) {
            arm(c.fd, EPOLLIN | EPOLLRDHUP, idx, false);
            c.epoll_out_armed = false;
        }
        return true;
    };

    auto open_slot = [&](uint32_t idx) -> bool {
        ClientConn& c = pool[idx];
        int s = ::socket(AF_INET, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
        if (s < 0) return false;
        int one = 1;
        setsockopt(s, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one));

        c.fd = s;
        c.state.body.resize(256 + simdjson::SIMDJSON_PADDING);
        llhttp_init(&c.parser, HTTP_RESPONSE, &settings);
        c.parser.data = &c.state;

        int rc = ::connect(s, reinterpret_cast<sockaddr*>(&addr), sizeof(addr));
        if (rc == 0) {
            c.connecting = false;
            c.epoll_out_armed = false;
            arm(s, EPOLLIN | EPOLLRDHUP, idx, true);
            return send_next(idx);
        } else if (errno == EINPROGRESS) {
            c.connecting = true;
            c.epoll_out_armed = true;
            arm(s, EPOLLOUT | EPOLLRDHUP, idx, true);
            return true;
        }
        ::close(s);
        c.fd = -1;
        return false;
    };

    auto t_start = std::chrono::steady_clock::now();

    for (uint32_t i = 0; i < num_conns; ++i) {
        if (open_slot(i)) {
            ++active_conns;
        } else {
            ++res.failed;
        }
    }

    epoll_event events[kMaxEvents];
    while (active_conns > 0) {
        int nfds = ::epoll_wait(epfd, events, kMaxEvents, -1);
        if (nfds < 0) {
            if (errno == EINTR) continue;
            break;
        }

        for (int i = 0; i < nfds; ++i) {
            uint32_t idx = events[i].data.u32;
            uint32_t ev = events[i].events;
            ClientConn& c = pool[idx];
            if (c.fd < 0) continue;

            if (ev & (EPOLLERR | EPOLLHUP)) {
                if (c.in_flight) ++res.failed;
                close_slot(c);
                --active_conns;
                continue;
            }

            if (c.connecting && (ev & EPOLLOUT)) {
                int so_err = 0;
                socklen_t len = sizeof(so_err);
                if (::getsockopt(c.fd, SOL_SOCKET, SO_ERROR, &so_err, &len) < 0 || so_err != 0) {
                    ++res.failed;
                    close_slot(c);
                    --active_conns;
                    continue;
                }
                c.connecting = false;
                if (!send_next(idx)) {
                    ++res.failed;
                    close_slot(c);
                    --active_conns;
                }
                continue;
            }

            if ((ev & EPOLLOUT) && c.in_flight && c.send_off < req_buf.size()) {
                if (!send_next(idx)) {
                    ++res.failed;
                    close_slot(c);
                    --active_conns;
                    continue;
                }
            }

            if (ev & EPOLLIN) {
                bool alive = true;
                while (c.fd >= 0) {
                    ssize_t n = ::recv(c.fd, read_buf.data(), read_buf.size(), 0);
                    if (n > 0) {
                        llhttp_errno_t err = llhttp_execute(&c.parser, read_buf.data(), static_cast<size_t>(n));
                        if (err != HPE_OK) {
                            alive = false;
                            break;
                        }
                        if (c.state.complete) {
                            auto now = std::chrono::steady_clock::now();
                            uint64_t got = 0;
                            bool ok = (c.state.status == 200) &&
                                      parse_compute_response(json_parser, c.state.body, c.state.body_len, got) &&
                                      (got == expected_result);
                            if (ok) {
                                auto us = std::chrono::duration_cast<std::chrono::microseconds>(
                                              now - c.req_start)
                                              .count();
                                res.latencies_us.push_back(static_cast<uint64_t>(us));
                            } else {
                                ++res.failed;
                            }
                            c.in_flight = false;

                            if (!c.state.keep_alive) {
                                close_slot(c);
                                if (dispatched < requests && open_slot(idx)) {
                                    break;
                                }
                                --active_conns;
                                break;
                            }
                            if (!send_next(idx)) {
                                ++res.failed;
                                close_slot(c);
                                --active_conns;
                                break;
                            }
                            if (c.fd < 0) break;
                        }
                        if (static_cast<size_t>(n) < read_buf.size()) break;
                    } else if (n == 0) {
                        alive = false;
                        break;
                    } else if (errno == EINTR) {
                        continue;
                    } else if (errno == EAGAIN || errno == EWOULDBLOCK) {
                        break;
                    } else {
                        alive = false;
                        break;
                    }
                }
                if (!alive && c.fd >= 0) {
                    if (c.in_flight) ++res.failed;
                    close_slot(c);
                    --active_conns;
                }
            } else if (ev & EPOLLRDHUP) {
                if (c.in_flight) ++res.failed;
                close_slot(c);
                --active_conns;
            }
        }
    }

    auto elapsed_ns = std::chrono::duration_cast<std::chrono::nanoseconds>(
                          std::chrono::steady_clock::now() - t_start)
                          .count();
    res.elapsed_ms = static_cast<double>(elapsed_ns) / 1e6;

    for (auto& c : pool) close_slot(c);
    ::close(epfd);
    return res;
}

}  // namespace http_runtime
