#include "http_runtime.hpp"
#include "mathcore.hpp"

#include <cstdint>
#include <cstdlib>
#include <cstring>

int main(int argc, char** argv) {
    int port = 8080;
    for (int i = 1; i + 1 < argc; ++i) {
        if (std::strcmp(argv[i], "--port") == 0) {
            port = std::atoi(argv[++i]);
        }
    }

    return http_runtime::run_compute_server(port, [](uint64_t seed, uint64_t iterations) {
        // SERVER_EDIT_MARKER
        return mathcore::compute(seed, iterations);
    });
}
