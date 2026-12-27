// Reads the folder and shares the work between threads.
//
// Every file is cut into ranges of up to 1 MiB, and one thread per CPU the process may use
// (its affinity mask) takes the next range from a shared counter. Big files are therefore
// split and small ones never hold anybody up. A line belongs to the range its first byte is
// in, so ranges need no coordination: a thread skips the end of the previous range's last
// line and reads past its own end to finish its last one. Each thread fills its own Stats,
// merged at the end.
#include "scan.hpp"

#include <algorithm>
#include <atomic>
#include <cerrno>
#include <cstring>
#include <fcntl.h>
#include <filesystem>
#include <sched.h>
#include <thread>
#include <unistd.h>
#include <vector>

namespace fs = std::filesystem;
using std::size_t;
using std::uint64_t;

namespace {

constexpr uint64_t kRangeSize = 1 << 20;
constexpr size_t kBufferSize = 256 << 10; // far longer than any valid line
constexpr uint64_t kTailRead = 4 << 10;   // read size for finishing a line past the end of a range

struct Range {
    size_t file;
    uint64_t start, end;
};

struct File {
    int fd;
    explicit File(const fs::path& path) : fd(open(path.c_str(), O_RDONLY | O_CLOEXEC)) {}
    ~File() {
        if (fd >= 0) close(fd);
    }
    File(const File&) = delete;
    File& operator=(const File&) = delete;
};

// hardware_concurrency() may count every CPU in the machine; the affinity mask does not.
unsigned allowed_cpus() {
    cpu_set_t set;
    CPU_ZERO(&set);
    if (sched_getaffinity(0, sizeof set, &set) != 0) return std::max(1u, std::thread::hardware_concurrency());
    return static_cast<unsigned>(CPU_COUNT(&set));
}

// Lists the ranges to read. An empty file still gets one, so it is opened.
bool plan(const char* folder, std::vector<fs::path>& files, std::vector<Range>& ranges, std::string& error) {
    std::error_code ec;
    fs::directory_iterator it(folder, ec);
    if (ec) {
        error = std::string(folder) + ": " + ec.message();
        return false;
    }
    for (; it != fs::directory_iterator(); it.increment(ec)) {
        const fs::path& path = it->path();
        bool regular = fs::is_regular_file(path, ec);
        uint64_t size = regular ? fs::file_size(path, ec) : 0;
        if (ec || !regular) {
            error = path.native() + ": " + (ec ? ec.message() : "not a regular file");
            return false;
        }
        uint64_t start = 0;
        do {
            uint64_t end = std::min(size, start + kRangeSize);
            ranges.push_back({files.size(), start, end});
            start = end;
        } while (start < size);
        files.push_back(path);
    }
    if (ec) {
        error = std::string(folder) + ": " + ec.message();
        return false;
    }
    return true;
}

ssize_t read_at(int fd, char* out, size_t size, uint64_t offset) {
    ssize_t n;
    do n = pread(fd, out, size, static_cast<off_t>(offset));
    while (n < 0 && errno == EINTR);
    return n;
}

// Returns false with errno set if the file can't be read.
bool scan_range(const fs::path& path, const Range& range, char* buffer, Stats& stats) {
    File file(path);
    if (file.fd < 0) return false;
    bool skipping = range.start > 0; // dropping bytes up to and including the next newline
    // Start one byte early: if that byte is a newline, the range starts on a new line.
    uint64_t base = range.start - skipping; // file offset of buffer[0]
    size_t filled = 0;
    while (base < range.end) {
        uint64_t at = base + filled;
        uint64_t want = at < range.end ? range.end - at : kTailRead;
        ssize_t n = read_at(file.fd, buffer + filled, std::min<uint64_t>(kBufferSize - filled, want), at);
        if (n < 0) return false;
        const size_t size = filled + static_cast<size_t>(n);
        auto find_newline = [&](size_t from) {
            return static_cast<const char*>(std::memchr(buffer + from, '\n', size - from));
        };
        size_t i = 0;
        if (skipping) {
            const char* newline = find_newline(0);
            if (!newline) {
                if (n == 0) return true;
                base += size;
                filled = 0;
                continue;
            }
            i = static_cast<size_t>(newline - buffer) + 1;
            skipping = false;
        }
        const uint64_t limit = range.end - base; // lines starting here or later belong to the next range
        while (i < limit) {
            const char* newline = find_newline(i);
            if (!newline) break;
            size_t end = static_cast<size_t>(newline - buffer);
            stats.add_line({buffer + i, end - i});
            i = end + 1;
        }
        if (i >= limit) return true;
        if (n == 0) {
            if (i < size) stats.add_line({buffer + i, size - i});
            return true;
        }
        if (i == 0 && size == kBufferSize) {
            stats.add_malformed(); // longer than the buffer, so it cannot be valid
            skipping = true;
            base += size;
            filled = 0;
            continue;
        }
        filled = size - i;
        std::memmove(buffer, buffer + i, filled);
        base += i;
    }
    return true;
}

} // namespace

bool scan_folder(const char* folder, Stats& total, std::string& error) {
    std::vector<fs::path> files;
    std::vector<Range> ranges;
    if (!plan(folder, files, ranges, error)) return false;

    struct Worker {
        Stats stats;
        std::string error;
        std::thread thread;
    };
    std::vector<Worker> workers(std::max<size_t>(1, std::min<size_t>(allowed_cpus(), ranges.size())));
    std::atomic<size_t> next = 0;
    std::atomic<bool> failed = false;
    for (Worker& w : workers) {
        w.thread = std::thread([&] {
            auto buffer = std::make_unique_for_overwrite<char[]>(kBufferSize);
            while (!failed.load(std::memory_order_relaxed)) {
                size_t i = next.fetch_add(1, std::memory_order_relaxed);
                if (i >= ranges.size()) return;
                const fs::path& path = files[ranges[i].file];
                if (!scan_range(path, ranges[i], buffer.get(), w.stats)) {
                    w.error = path.native() + ": " + std::error_code(errno, std::generic_category()).message();
                    failed = true;
                }
            }
        });
    }
    for (Worker& w : workers) w.thread.join();
    for (Worker& w : workers) {
        if (!w.error.empty()) {
            error = w.error;
            return false;
        }
        total.merge(std::move(w.stats));
    }
    total.files = files.size();
    return true;
}
