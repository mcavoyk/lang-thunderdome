// Checks and decodes one log line. No I/O and no allocation.
#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <string_view>

// "service\tmethod\troute". Tab sorts before every byte allowed in the three parts, so
// comparing whole keys compares service, method, then route.
class Key {
public:
    std::string_view view() const { return {buf_.data(), len_}; }

private:
    friend struct Parser;
    // A 32-byte service, a 6-byte method, two tabs and a 128-byte path whose 8 segments
    // may each grow by 2 bytes (":id").
    std::array<char, 32 + 1 + 6 + 1 + 128 + 8 * 2> buf_;
    std::size_t len_ = 0;
};

enum class Level : std::uint8_t { Debug, Info, Warn, Error };

struct Record {
    std::uint64_t time; // the timestamp's 17 digits, so later times are larger
    Level level;
    std::uint32_t status;
    std::uint32_t latency;
    std::uint32_t size;

    bool operator==(const Record&) const = default;
};

// Reads one line, without its newline. Returns nothing if it is malformed; otherwise `key`
// holds the line's group.
std::optional<Record> parse_line(std::string_view line, Key& key) noexcept;
