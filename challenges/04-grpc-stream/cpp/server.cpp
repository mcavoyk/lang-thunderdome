#include "server.hpp"

#include <arpa/inet.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <nghttp2/nghttp2.h>
#include <sched.h>
#include <signal.h>
#include <sys/epoll.h>
#include <sys/signalfd.h>
#include <sys/socket.h>
#include <unistd.h>

#include <algorithm>
#include <atomic>
#include <cerrno>
#include <cstring>
#include <memory>
#include <string>
#include <string_view>
#include <system_error>
#include <thread>
#include <unordered_map>
#include <utility>
#include <vector>

#include "shop.hpp"

namespace server {
namespace {

constexpr int32_t kStreamWindow = 1 << 20;
constexpr int32_t kConnectionWindow = 4 << 20;
constexpr size_t kMaxMessage = 4 << 20;
constexpr size_t kSocketBuffer = 64 * 1024;

std::atomic<uint64_t> calls{0};
std::atomic<uint64_t> succeeded{0};

int check(int result, const char* what) {
    if (result < 0) throw std::system_error(errno, std::generic_category(), what);
    return result;
}

class Fd {
public:
    explicit Fd(int fd) : fd_(fd) {}
    Fd(Fd&& other) noexcept : fd_(std::exchange(other.fd_, -1)) {}
    Fd& operator=(Fd&&) = delete;
    ~Fd() {
        if (fd_ >= 0) close(fd_);
    }
    int get() const { return fd_; }

private:
    int fd_;
};

// Bytes that are added at the back and taken from the front.
class Queue {
public:
    std::string_view view() const { return std::string_view(data_).substr(taken_); }
    size_t size() const { return data_.size() - taken_; }
    std::string& back() { return data_; }
    void take(size_t n) {
        taken_ += n;
        if (taken_ == data_.size()) {
            data_.clear();
            taken_ = 0;
        } else if (taken_ >= data_.size() / 2) {
            data_.erase(0, taken_);
            taken_ = 0;
        }
    }

private:
    std::string data_;
    size_t taken_ = 0;
};

struct Stream {
    explicit Stream(int32_t stream_id) : id(stream_id) {}

    std::unique_ptr<shop::Call> call;
    std::string content_type;
    Queue requests;
    // Received, but not yet credited back to the client.
    size_t uncredited = 0;
    Queue replies;
    shop::Status status;
    int32_t id;
    bool post = false;
    bool compressed = false;
    bool requests_ended = false;
    bool responded = false;
    // Set while nghttp2 waits to be told that there are more replies.
    bool deferred = false;
    bool done = false;
};

nghttp2_nv header(std::string_view name, std::string_view value) {
    // nghttp2 copies names and values unless told otherwise, so it never writes through these.
    return {reinterpret_cast<uint8_t*>(const_cast<char*>(name.data())),
            reinterpret_cast<uint8_t*>(const_cast<char*>(value.data())), name.size(), value.size(),
            NGHTTP2_NV_FLAG_NONE};
}

class Connection {
public:
    explicit Connection(Fd fd) : fd_(std::move(fd)) {
        nghttp2_session_callbacks* callbacks;
        nghttp2_option* option;
        if (nghttp2_session_callbacks_new(&callbacks) != 0) throw std::bad_alloc();
        nghttp2_session_callbacks_set_on_begin_headers_callback(callbacks, on_begin_headers);
        nghttp2_session_callbacks_set_on_header_callback(callbacks, on_header);
        nghttp2_session_callbacks_set_on_frame_recv_callback(callbacks, on_frame_recv);
        nghttp2_session_callbacks_set_on_data_chunk_recv_callback(callbacks, on_data);
        nghttp2_session_callbacks_set_on_frame_send_callback(callbacks, on_frame_send);
        nghttp2_session_callbacks_set_on_stream_close_callback(callbacks, on_stream_close);
        if (nghttp2_option_new(&option) != 0) throw std::bad_alloc();
        // Clients get credit when their messages are handled, not when they arrive.
        nghttp2_option_set_no_auto_window_update(option, 1);
        int result = nghttp2_session_server_new2(&session_, callbacks, this, option);
        nghttp2_option_del(option);
        nghttp2_session_callbacks_del(callbacks);
        if (result != 0) throw std::bad_alloc();

        nghttp2_settings_entry window{NGHTTP2_SETTINGS_INITIAL_WINDOW_SIZE, kStreamWindow};
        nghttp2_submit_settings(session_, NGHTTP2_FLAG_NONE, &window, 1);
        nghttp2_session_set_local_window_size(session_, NGHTTP2_FLAG_NONE, 0, kConnectionWindow);
    }
    Connection(const Connection&) = delete;
    Connection& operator=(const Connection&) = delete;
    ~Connection() { nghttp2_session_del(session_); }

    int fd() const { return fd_.get(); }

    // Handles a ready socket. Returns false once the connection is finished.
    bool ready(uint32_t events, std::vector<uint8_t>& buffer) {
        if (events & (EPOLLIN | EPOLLHUP | EPOLLERR)) {
            ssize_t n = recv(fd(), buffer.data(), buffer.size(), 0);
            if (n == 0 || (n < 0 && errno != EAGAIN && errno != EINTR)) return false;
            if (n > 0 && nghttp2_session_mem_recv2(session_, buffer.data(), static_cast<size_t>(n)) < 0)
                return false;
        }
        return flush();
    }

    // While the socket is full, nothing more is read from it, so replies can't pile up here.
    uint32_t interest() const { return output_.size() > 0 ? EPOLLOUT : EPOLLIN; }
    uint32_t registered = 0;

private:
    bool flush() {
        for (;;) {
            while (output_.size() < kSocketBuffer) {
                const uint8_t* data;
                nghttp2_ssize n = nghttp2_session_mem_send2(session_, &data);
                if (n < 0) return false;
                if (n == 0) break;
                output_.back().append(reinterpret_cast<const char*>(data), static_cast<size_t>(n));
            }
            if (output_.size() == 0) break;
            ssize_t n = send(fd(), output_.view().data(), output_.size(), MSG_NOSIGNAL);
            if (n < 0 && errno == EINTR) continue;
            if (n < 0) return errno == EAGAIN;
            output_.take(static_cast<size_t>(n));
        }
        return nghttp2_session_want_read(session_) || nghttp2_session_want_write(session_);
    }

    static Connection& self(void* user) { return *static_cast<Connection*>(user); }

    Stream* find(int32_t id) {
        return static_cast<Stream*>(nghttp2_session_get_stream_user_data(session_, id));
    }

    static int on_begin_headers(nghttp2_session* session, const nghttp2_frame* frame, void* user) {
        if (frame->hd.type != NGHTTP2_HEADERS || frame->headers.cat != NGHTTP2_HCAT_REQUEST) return 0;
        int32_t id = frame->hd.stream_id;
        auto stream = std::make_unique<Stream>(id);
        nghttp2_session_set_stream_user_data(session, id, stream.get());
        self(user).streams_.emplace(id, std::move(stream));
        return 0;
    }

    static int on_header(nghttp2_session*, const nghttp2_frame* frame, const uint8_t* name, size_t name_size,
                         const uint8_t* value, size_t value_size, uint8_t, void* user) {
        Stream* stream = self(user).find(frame->hd.stream_id);
        if (!stream || frame->headers.cat != NGHTTP2_HCAT_REQUEST) return 0;
        std::string_view key(reinterpret_cast<const char*>(name), name_size);
        std::string_view text(reinterpret_cast<const char*>(value), value_size);
        if (key == ":path") {
            stream->call = shop::open(text);
        } else if (key == ":method") {
            stream->post = text == "POST";
        } else if (key == "content-type") {
            stream->content_type = text;
        } else if (key == "grpc-encoding") {
            stream->compressed = text != "identity";
        }
        return 0;
    }

    static int on_frame_recv(nghttp2_session*, const nghttp2_frame* frame, void* user) {
        if (frame->hd.type != NGHTTP2_HEADERS && frame->hd.type != NGHTTP2_DATA) return 0;
        Stream* stream = self(user).find(frame->hd.stream_id);
        if (!stream) return 0;
        if (frame->hd.type == NGHTTP2_HEADERS && frame->headers.cat == NGHTTP2_HCAT_REQUEST) {
            calls.fetch_add(1, std::memory_order_relaxed);
            self(user).start(*stream);
        }
        if (frame->hd.flags & NGHTTP2_FLAG_END_STREAM) {
            stream->requests_ended = true;
            self(user).advance(*stream);
        }
        return 0;
    }

    static int on_data(nghttp2_session* session, uint8_t, int32_t id, const uint8_t* data, size_t size,
                       void* user) {
        // One slow call must not hold up the others, so only the stream's own window waits.
        nghttp2_session_consume_connection(session, size);
        Stream* stream = self(user).find(id);
        if (!stream) return 0;
        stream->uncredited += size;
        if (!stream->done) stream->requests.back().append(reinterpret_cast<const char*>(data), size);
        self(user).advance(*stream);
        return 0;
    }

    static int on_frame_send(nghttp2_session* session, const nghttp2_frame* frame, void* user) {
        if (frame->hd.type != NGHTTP2_HEADERS || !(frame->hd.flags & NGHTTP2_FLAG_END_STREAM)) return 0;
        // The call ended before the client was finished: tell it to stop sending.
        Stream* stream = self(user).find(frame->hd.stream_id);
        if (stream && !stream->requests_ended)
            nghttp2_submit_rst_stream(session, NGHTTP2_FLAG_NONE, stream->id, NGHTTP2_NO_ERROR);
        return 0;
    }

    static int on_stream_close(nghttp2_session*, int32_t id, uint32_t, void* user) {
        self(user).streams_.erase(id);
        return 0;
    }

    // Refuses a call that can't be served.
    void start(Stream& stream) {
        std::string_view type = stream.content_type;
        bool grpc = type.starts_with("application/grpc") &&
                    (type.size() == 16 || type[16] == '+' || type[16] == ';');
        if (!stream.post || !grpc) {
            nghttp2_nv headers[] = {header(":status", stream.post ? "415" : "405")};
            nghttp2_submit_response2(session_, stream.id, headers, 1, nullptr);
            stream.done = stream.responded = true;
        } else if (!stream.call) {
            finish(stream, shop::unimplemented("unknown method"));
        } else if (stream.compressed) {
            finish(stream, shop::unimplemented("compressed messages are not supported"));
        }
    }

    // Handles requests as long as there is room for their replies.
    void advance(Stream& stream) {
        while (!stream.done && stream.replies.size() < shop::kBatch) {
            std::string_view data = stream.requests.view();
            size_t size = 0;
            if (data.size() >= shop::kFrameHeader) {
                for (int i = 1; i < 5; ++i) size = size << 8 | static_cast<uint8_t>(data[i]);
                if (data[0] != 0) {
                    finish(stream, shop::internal("compressed message without an encoding"));
                    break;
                }
                if (size > kMaxMessage) {
                    finish(stream, shop::resource_exhausted("message too large"));
                    break;
                }
            }
            if (data.size() < shop::kFrameHeader + size) {
                if (!stream.requests_ended) break;
                if (!data.empty()) {
                    finish(stream, shop::internal("incomplete message"));
                } else if (auto status = stream.call->finish(stream.replies.back())) {
                    finish(stream, *status);
                }
                continue;
            }
            shop::Status status =
                stream.call->message(data.substr(shop::kFrameHeader, size), stream.replies.back());
            stream.requests.take(shop::kFrameHeader + size);
            if (status.code != 0) finish(stream, status);
        }
        // Without room, the requests stay uncredited and the client has to wait.
        if (stream.uncredited > 0 && (stream.done || stream.replies.size() < shop::kBatch)) {
            nghttp2_session_consume_stream(session_, stream.id, stream.uncredited);
            stream.uncredited = 0;
        }
        if (stream.replies.size() > 0) respond(stream);
    }

    void finish(Stream& stream, shop::Status status) {
        stream.done = true;
        stream.status = status;
        if (stream.replies.size() > 0 || stream.responded) {
            respond(stream);
            return;
        }
        // No replies at all: the headers also carry the status.
        stream.responded = true;
        count(status);
        std::string code = std::to_string(status.code);
        nghttp2_nv headers[] = {header(":status", "200"), header("content-type", "application/grpc"),
                                header("grpc-status", code), header("grpc-message", status.message)};
        nghttp2_submit_response2(session_, stream.id, headers, status.message.empty() ? 3 : 4, nullptr);
    }

    // Starts sending replies, or carries on if that had stopped.
    void respond(Stream& stream) {
        if (!stream.responded) {
            stream.responded = true;
            nghttp2_nv headers[] = {header(":status", "200"), header("content-type", "application/grpc")};
            nghttp2_data_provider2 provider{{.ptr = &stream}, read_replies};
            nghttp2_submit_response2(session_, stream.id, headers, 2, &provider);
        } else if (stream.deferred) {
            stream.deferred = false;
            nghttp2_session_resume_data(session_, stream.id);
        }
    }

    static nghttp2_ssize read_replies(nghttp2_session* session, int32_t, uint8_t* buffer, size_t size,
                                      uint32_t* flags, nghttp2_data_source* source, void* user) {
        Stream& stream = *static_cast<Stream*>(source->ptr);
        self(user).advance(stream);
        size_t n = std::min(size, stream.replies.size());
        std::memcpy(buffer, stream.replies.view().data(), n);
        stream.replies.take(n);
        if (stream.done && stream.replies.size() == 0) {
            *flags |= NGHTTP2_DATA_FLAG_EOF | NGHTTP2_DATA_FLAG_NO_END_STREAM;
            count(stream.status);
            std::string code = std::to_string(stream.status.code);
            nghttp2_nv trailers[] = {header("grpc-status", code), header("grpc-message", stream.status.message)};
            nghttp2_submit_trailer(session, stream.id, trailers, stream.status.message.empty() ? 1 : 2);
        } else if (n == 0) {
            stream.deferred = true;
            return NGHTTP2_ERR_DEFERRED;
        }
        return static_cast<nghttp2_ssize>(n);
    }

    static void count(shop::Status status) {
        if (status.code == 0) succeeded.fetch_add(1, std::memory_order_relaxed);
    }

    Fd fd_;
    nghttp2_session* session_ = nullptr;
    std::unordered_map<int32_t, std::unique_ptr<Stream>> streams_;
    Queue output_;
};

void watch(int epoll, int operation, int fd, uint32_t events) {
    epoll_event event{};
    event.events = events;
    event.data.fd = fd;
    check(epoll_ctl(epoll, operation, fd, &event), "epoll_ctl");
}

constexpr uint32_t kNewConnection = EPOLLIN | EPOLLOUT;

// Shares new connections out among the threads in turn. A connection stays on its thread.
class Acceptor {
public:
    Acceptor(int listener, const std::vector<Fd>& epolls) : listener_(listener), epolls_(epolls) {}

    int fd() const { return listener_; }

    void accept_all() {
        for (;;) {
            int fd = accept4(listener_, nullptr, nullptr, SOCK_NONBLOCK | SOCK_CLOEXEC);
            if (fd < 0) {
                if (errno == EINTR || errno == ECONNABORTED) continue;
                return;
            }
            int one = 1;
            setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one);
            // The socket is writable, so the thread that waits on this epoll hears of it at once.
            watch(epolls_[next_].get(), EPOLL_CTL_ADD, fd, kNewConnection);
            next_ = (next_ + 1) % epolls_.size();
        }
    }

private:
    int listener_;
    const std::vector<Fd>& epolls_;
    size_t next_ = 0;
};

// Runs until SIGTERM is pending, which makes `stop` readable.
void run(int epoll, int stop, Acceptor& acceptor) {
    std::unordered_map<int, Connection> connections;
    std::vector<uint8_t> buffer(kSocketBuffer);
    epoll_event events[64];
    for (;;) {
        int n = epoll_wait(epoll, events, 64, -1);
        if (n < 0 && errno != EINTR) check(n, "epoll_wait");
        for (int i = 0; i < n; ++i) {
            int fd = events[i].data.fd;
            if (fd == stop) return;
            if (fd == acceptor.fd()) {
                acceptor.accept_all();
                continue;
            }
            auto it = connections.find(fd);
            if (it == connections.end()) it = connections.try_emplace(fd, Fd(fd)).first;
            Connection& connection = it->second;
            if (!connection.ready(events[i].events, buffer)) {
                connections.erase(it);
            } else if (uint32_t interest = connection.interest(); interest != connection.registered) {
                connection.registered = interest;
                watch(epoll, EPOLL_CTL_MOD, fd, interest);
            }
        }
    }
}

Fd listen_on(uint16_t port) {
    Fd listener(check(socket(AF_INET, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0), "socket"));
    int one = 1;
    check(setsockopt(listener.get(), SOL_SOCKET, SO_REUSEADDR, &one, sizeof one), "setsockopt");
    sockaddr_in address{};
    address.sin_family = AF_INET;
    address.sin_port = htons(port);
    address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    check(bind(listener.get(), reinterpret_cast<sockaddr*>(&address), sizeof address), "bind");
    check(listen(listener.get(), 1024), "listen");
    return listener;
}

}  // namespace

Counts serve(uint16_t port) {
    sigset_t signals;
    sigemptyset(&signals);
    sigaddset(&signals, SIGTERM);
    pthread_sigmask(SIG_BLOCK, &signals, nullptr);
    // Nobody reads the signal, so it stays pending and stops every thread.
    Fd stop(check(signalfd(-1, &signals, SFD_NONBLOCK | SFD_CLOEXEC), "signalfd"));
    Fd listener = listen_on(port);

    cpu_set_t cpus;
    check(sched_getaffinity(0, sizeof cpus, &cpus), "sched_getaffinity");
    std::vector<Fd> epolls;
    for (int i = 0; i < CPU_COUNT(&cpus); ++i) {
        epolls.emplace_back(check(epoll_create1(EPOLL_CLOEXEC), "epoll_create1"));
        watch(epolls.back().get(), EPOLL_CTL_ADD, stop.get(), EPOLLIN);
    }
    Acceptor acceptor(listener.get(), epolls);
    watch(epolls[0].get(), EPOLL_CTL_ADD, listener.get(), EPOLLIN);

    std::vector<std::jthread> threads;
    for (size_t i = 1; i < epolls.size(); ++i)
        threads.emplace_back([&, i] { run(epolls[i].get(), stop.get(), acceptor); });
    run(epolls[0].get(), stop.get(), acceptor);
    threads.clear();
    uint64_t total = calls.load();
    return {total, total - succeeded.load()};
}

}  // namespace server
