// Collects parsed lines into groups and prints the report.
#pragma once

#include "parser.hpp"

#include "third_party/unordered_dense/unordered_dense.h"

#include <array>
#include <cstdint>
#include <memory>
#include <string>
#include <string_view>

unsigned bucket_of(std::uint32_t v);
std::uint64_t bucket_floor(unsigned bucket);

// One worker's partial result.
class Stats {
public:
    std::uint64_t files = 0;

    void add_line(std::string_view line);
    // Counts a line that is known to be malformed without parsing it.
    void add_malformed() { malformed_++; }
    void merge(Stats&& other);
    std::string report() const;

private:
    struct Group {
        std::uint64_t count = 0;
        std::uint64_t errors = 0;
        std::uint64_t bytes = 0;
        std::uint64_t latency = 0;
        std::uint32_t max = 0;
        std::array<std::uint64_t, 432> histogram{};

        std::uint64_t p99() const;
    };
    // Lets the map look up a string_view without building a std::string.
    struct Hash {
        using is_transparent = void;
        using is_avalanching = void;
        std::uint64_t operator()(std::string_view s) const noexcept {
            return ankerl::unordered_dense::hash<std::string_view>{}(s);
        }
    };

    std::uint64_t malformed_ = 0;
    std::uint64_t first_ = UINT64_MAX;
    std::uint64_t last_ = 0;
    std::array<std::uint64_t, 4> levels_{};
    ankerl::unordered_dense::map<std::string, std::unique_ptr<Group>, Hash, std::equal_to<>> groups_;
    Key key_;
};
