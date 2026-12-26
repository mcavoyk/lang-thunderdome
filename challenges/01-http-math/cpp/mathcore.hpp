#pragma once
#include <cstdint>

namespace mathcore {

inline uint64_t compute(uint64_t seed, uint64_t iterations) {
    constexpr uint64_t GAMMA = 0x9e3779b97f4a7c15ULL;
    constexpr uint64_t MUL1 = 0xbf58476d1ce4e5b9ULL;
    constexpr uint64_t MUL2 = 0x94d049bb133111ebULL;

    // BENCH_EDIT_MARKER
    uint64_t state = seed ^ GAMMA;
    for (uint64_t i = 0; i < iterations; ++i) {
        state += GAMMA;
        uint64_t z = state;
        z = (z ^ (z >> 30)) * MUL1;
        z = (z ^ (z >> 27)) * MUL2;
        state = z ^ (z >> 31) ^ i;
    }
    return state;
}

} // namespace mathcore
