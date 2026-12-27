// Unit tests for core. The generator's client tests the whole server.
#include <cstdio>
#include <cstdlib>

#include "core.hpp"

using core::Result;

#define CHECK(condition)                                                        \
    do {                                                                        \
        if (!(condition)) {                                                     \
            std::fprintf(stderr, "%s:%d: %s\n", __FILE__, __LINE__, #condition); \
            std::exit(1);                                                       \
        }                                                                       \
    } while (false)

// Published SplitMix64 output for seed 0, and an FNV-1a test vector.
static void hashes() {
    CHECK(core::mix(0) == 0xE220A8397B1DCDAF);
    CHECK(core::fnv(core::kFnv0, "foobar") == 0x85944171F73967E8);
}

static void cart() {
    core::Cart cart;
    CHECK(cart.add_line(3, 1999) == Result::kOk);
    CHECK(cart.add_line(1, 501) == Result::kOk);
    CHECK(cart.percent_off(1000) == Result::kOk);
    CHECK(cart.amount_off(849) == Result::kOk);
    // 6498 - 649 = 5849; - 849 = 5000; 7.25% tax = 362.5, rounded down.
    CHECK((cart.totals("CA") == core::Totals{6498, 1498, 362, 5362}));
    CHECK(cart.add_line(0, 1) == Result::kInvalid);
}

static void reprice() {
    int64_t cents = 999;
    CHECK(core::reprice(cents, -250) == Result::kOk && cents == 974);
    CHECK(core::reprice(cents, 10'001) == Result::kInvalid);
}

static void stock() {
    core::Stock stock;
    core::Level level;
    CHECK(stock.apply(0, 15, 9, level) == Result::kOk && level.on_hand == 9 && level.low);
    CHECK(stock.apply(2, 0, 1, level) == Result::kInvalid);
    CHECK(stock.apply(1, 16, 1, level) == Result::kInvalid);
    CHECK(stock.apply(1, 15, -10, level) == Result::kPrecondition);
}

int main() {
    hashes();
    cart();
    reprice();
    stock();
    std::puts("4 tests passed");
}
