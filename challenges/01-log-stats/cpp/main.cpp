// Prints a summary of a folder of access logs. See SPEC.md.
#include "scan.hpp"

#include <cstdio>

int main(int argc, char** argv) {
    if (argc != 2) {
        std::fputs("usage: log-stats <folder>\n", stderr);
        return 2;
    }
    Stats stats;
    std::string error;
    if (!scan_folder(argv[1], stats, error)) {
        std::fprintf(stderr, "log-stats: %s\n", error.c_str());
        return 1;
    }
    std::string report = stats.report();
    if (std::fwrite(report.data(), 1, report.size(), stdout) != report.size() || std::fflush(stdout) != 0) {
        std::perror("log-stats: stdout");
        return 1;
    }
    return 0;
}
