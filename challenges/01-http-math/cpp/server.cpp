#define CPPHTTPLIB_TCP_NODELAY true
#define CPPHTTPLIB_KEEPALIVE_MAX_COUNT 10000
#define CPPHTTPLIB_THREAD_POOL_COUNT 64
#define CPPHTTPLIB_LISTEN_BACKLOG 1024

#include "mathcore.hpp"
#include "third_party/httplib.h"
#include "third_party/json.hpp"

#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>

using json = nlohmann::json;

int main(int argc, char** argv) {
    int port = 8080;
    for (int i = 1; i + 1 < argc; ++i) {
        if (std::strcmp(argv[i], "--port") == 0) {
            port = std::atoi(argv[++i]);
        }
    }

    httplib::Server svr;
    svr.set_tcp_nodelay(true);
    svr.set_keep_alive_max_count(10000);

    svr.Get("/health", [](const httplib::Request&, httplib::Response& res) {
        res.set_content("ok", "text/plain");
    });

    svr.Post("/compute", [](const httplib::Request& req, httplib::Response& res) {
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
        // SERVER_EDIT_MARKER
        uint64_t result = mathcore::compute(seed, iterations);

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
