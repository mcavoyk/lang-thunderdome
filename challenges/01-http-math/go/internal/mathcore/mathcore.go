package mathcore

// Compute performs a deterministic, allocation-free, wrapping 64-bit mixing loop.
// Zero I/O imports: pure math only.
func Compute(seed, iterations uint64) uint64 {
	const gamma uint64 = 0x9e3779b97f4a7c15
	const mul1 uint64 = 0xbf58476d1ce4e5b9
	const mul2 uint64 = 0x94d049bb133111eb

	// BENCH_EDIT_MARKER
	state := seed ^ gamma
	for i := uint64(0); i < iterations; i++ {
		state += gamma
		z := state
		z = (z ^ (z >> 30)) * mul1
		z = (z ^ (z >> 27)) * mul2
		state = z ^ (z >> 31) ^ i
	}
	return state
}
