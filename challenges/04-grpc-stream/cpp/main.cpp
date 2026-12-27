#include <charconv>
#include <cstdint>
#include <cstdio>
#include <exception>
#include <string_view>

#include "server.hpp"

int main(int argc, char** argv) {
    uint16_t port = 0;
    std::string_view text = argc == 3 ? argv[2] : "";
    auto [end, error] = std::from_chars(text.data(), text.data() + text.size(), port);
    if (argc != 3 || std::string_view(argv[1]) != "--port" || text.empty() || error != std::errc() ||
        end != text.data() + text.size()) {
        std::fputs("usage: shop-server --port <port>\n", stderr);
        return 2;
    }
    try {
        server::Counts counts = server::serve(port);
        std::printf("{\"calls\": %llu, \"failed\": %llu}\n", static_cast<unsigned long long>(counts.calls),
                    static_cast<unsigned long long>(counts.failed));
    } catch (const std::exception& error) {
        std::fprintf(stderr, "shop-server: %s\n", error.what());
        return 1;
    }
}
