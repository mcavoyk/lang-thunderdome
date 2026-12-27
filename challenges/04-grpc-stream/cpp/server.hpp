// gRPC over cleartext HTTP/2: nghttp2 sessions on one epoll loop per thread.
#pragma once

#include <cstdint>

namespace server {

struct Counts {
    uint64_t calls, failed;
};

// Serves on 127.0.0.1 until SIGTERM, with one thread for each allowed CPU. Throws std::system_error
// if the server can't start.
Counts serve(uint16_t port);

}  // namespace server
