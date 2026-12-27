#include "core.hpp"

#include <algorithm>

namespace core {
namespace {

bool valid_cents(int64_t cents) { return cents >= 0 && cents <= kMaxCents; }

}  // namespace

uint64_t fnv(uint64_t hash, std::string_view data) {
    for (char c : data) hash = (hash ^ static_cast<uint8_t>(c)) * 0x100000001B3;
    return hash;
}

Result check_user(uint64_t id) {
    if (id == 0) return Result::kInvalid;
    return id > kMaxUser ? Result::kNotFound : Result::kOk;
}

Result Cart::add_line(uint32_t quantity, int64_t cents) {
    if (quantity < 1 || quantity > 1000 || !valid_cents(cents)) return Result::kInvalid;
    subtotal_ += quantity * cents;
    left_ = subtotal_;
    return Result::kOk;
}

Result Cart::percent_off(uint32_t bps) {
    if (bps > 10'000) return Result::kInvalid;
    left_ -= left_ * bps / 10'000;
    return Result::kOk;
}

Result Cart::amount_off(int64_t cents) {
    if (!valid_cents(cents)) return Result::kInvalid;
    left_ -= std::min(left_, cents);
    return Result::kOk;
}

Totals Cart::totals(std::string_view region) const {
    int64_t bps = region == "CA" ? 725 : region == "NY" ? 400 : region == "TX" ? 625 : 0;
    int64_t tax = left_ * bps / 10'000;
    return {subtotal_, subtotal_ - left_, tax, left_ + tax};
}

Result reprice(int64_t& cents, int32_t change_bps) {
    if (!valid_cents(cents) || change_bps < -10'000 || change_bps > 10'000) return Result::kInvalid;
    cents = cents * (10'000 + change_bps) / 10'000;
    return Result::kOk;
}

int64_t next_price(int64_t price, uint64_t seed, uint64_t i) {
    int64_t step = static_cast<int64_t>(mix(seed + i) % 201) - 100;
    return std::clamp<int64_t>(price + step, 1, kMaxCents);
}

Result Stock::apply(uint32_t sequence, uint32_t warehouse, int32_t delta, Level& level) {
    // CORE_EDIT_MARKER
    if (sequence != next_ || warehouse >= on_hand_.size()) return Result::kInvalid;
    ++next_;
    int64_t& on_hand = on_hand_[warehouse];
    on_hand += delta;
    if (on_hand < 0) return Result::kPrecondition;
    checksum_ = mix(checksum_ ^ static_cast<uint64_t>(on_hand) ^ sequence);
    level = {on_hand, on_hand < 10, checksum_};
    return Result::kOk;
}

}  // namespace core
