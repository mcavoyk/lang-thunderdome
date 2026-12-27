// The numeric rules of SPEC.md section 3. No I/O and no allocation.
#pragma once

#include <array>
#include <cstdint>
#include <string_view>

namespace core {

inline constexpr int64_t kMaxCents = 100'000'000;
inline constexpr uint64_t kMaxUser = 1'000'000'000;
inline constexpr uint64_t kFnv0 = 0xCBF29CE484222325;

enum class [[nodiscard]] Result { kOk, kInvalid, kNotFound, kPrecondition };

// The SplitMix64 step.
constexpr uint64_t mix(uint64_t x) {
    x += 0x9E3779B97F4A7C15;
    x = (x ^ (x >> 30)) * 0xBF58476D1CE4E5B9;
    x = (x ^ (x >> 27)) * 0x94D049BB133111EB;
    return x ^ (x >> 31);
}

// Continues a 64-bit FNV-1a hash.
uint64_t fnv(uint64_t hash, std::string_view data);

Result check_user(uint64_t id);

struct Totals {
    int64_t subtotal, discount, tax, total;
    bool operator==(const Totals&) const = default;
};

// Adds up lines, then discounts, then tax. Callers check the line and discount counts.
class Cart {
public:
    Result add_line(uint32_t quantity, int64_t cents);
    Result percent_off(uint32_t bps);
    Result amount_off(int64_t cents);
    Totals totals(std::string_view region) const;

private:
    int64_t subtotal_ = 0;
    int64_t left_ = 0;
};

// Replaces `cents` with the new price.
Result reprice(int64_t& cents, int32_t change_bps);

// The price after tick `i` of a walk.
int64_t next_price(int64_t price, uint64_t seed, uint64_t i);

struct Level {
    int64_t on_hand = 0;
    bool low = false;
    uint64_t checksum = 0;
};

// The state of one SyncStock call.
class Stock {
public:
    Result apply(uint32_t sequence, uint32_t warehouse, int32_t delta, Level& level);

private:
    std::array<int64_t, 16> on_hand_{};
    uint64_t checksum_ = 0;
    uint32_t next_ = 0;
};

}  // namespace core
