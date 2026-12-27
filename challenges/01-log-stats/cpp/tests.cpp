// Unit tests, including the worked example in SPEC.md.
#include "parser.hpp"
#include "scan.hpp"

#include <cstdio>
#include <filesystem>
#include <fstream>
#include <string>
#include <unistd.h>

static int failures = 0;

#define CHECK(condition, detail)                                                                   \
    do {                                                                                           \
        if (!(condition)) {                                                                        \
            failures++;                                                                            \
            std::fprintf(stderr, "line %d: %s [%s]\n", __LINE__, #condition, std::string(detail).c_str()); \
        }                                                                                          \
    } while (0)

static const std::string kValid = "2026-12-27T16:33:17.482Z INFO api-gateway GET /v1/users/48213 200 1834us 5120b";

static std::string replaced(const std::string& from, const std::string& to) {
    std::string s = kValid;
    size_t at = s.find(from);
    CHECK(at != std::string::npos, from);
    return s.replace(at, from.size(), to);
}

static void test_parser() {
    Key key;
    auto r = parse_line(kValid, key);
    CHECK(r && (*r == Record{20261227163317482, Level::Info, 200, 1834, 5120}), kValid);
    CHECK(key.view() == "api-gateway\tGET\t/v1/users/:id", key.view());

    const std::string service(32, 'a'), nines(127, '9'), zs(127, 'z');
    const std::string ids = "/:id/:id/:id/:id/:id/:id/:id/:id";
    const std::pair<std::string, std::string> paths[] = {
        {"/1/22/333/4444/5/6/7/8", ids}, {"/" + nines, "/:id"}, {"/" + zs, "/" + zs}, {"/v1/1a/-/0", "/v1/1a/-/:id"}};
    for (const auto& [path, route] : paths) {
        CHECK(parse_line("0000-01-31T23:59:59.999Z ERROR " + service + " DELETE " + path + " 599 0us 999999999b", key), path);
        CHECK(key.view() == service + "\tDELETE\t" + route, key.view());
    }

    const std::pair<std::string, std::string> changes[] = {
        {"2026-12", "2026-13"}, {"2026-12", "2026-00"}, {"-27T", "-32T"}, {"-27T", "-00T"}, {"T16", "T24"},
        {":33:", ":60:"}, {":17.", ":60."}, {"Z INFO", "INFO"}, {"482Z", "48Z"}, {"INFO", "TRACE"},
        {"INFO", "info"}, {"api", "Api"}, {"api", "9api"}, {"api-gateway", service + "a"}, {"GET", "HEAD"},
        {"/v1/users/48213", "/"}, {"/v1/users", "//users"}, {"48213 ", "48213/ "}, {"/v1/users/48213", "/9" + nines},
        {"/v1", "/1/2/3/4/5/6/v1"}, {"/v1", "/v%31"}, {" 200", " 099"}, {" 200", " 600"}, {" 200", " 20"},
        {" 200", " 2000"}, {"1834us", "us"}, {"1834us", "01834us"}, {"1834us", "1000000000us"}, {"1834us", "+1us"},
        {"us ", "ms "}, {"5120b", "00b"}, {"5120b", "5120"}, {"5120b", "5120b "}, {"5120b", "5120b\r"},
        {" GET", "  GET"}, {" GET", "\tGET"}};
    for (const auto& [from, to] : changes) CHECK(!parse_line(replaced(from, to), key), to);
    for (size_t n = 0; n < kValid.size(); n++) CHECK(!parse_line(std::string_view(kValid).substr(0, n), key), std::to_string(n));
}

static void test_buckets() {
    const struct {
        unsigned value, bucket, floor;
    } cases[] = {{15, 15, 15}, {16, 16, 16}, {1000, 111, 992}, {90412, 214, 90112}, {999999999, 429, 973078528}};
    for (const auto& c : cases) {
        CHECK(bucket_of(c.value) == c.bucket, std::to_string(c.value));
        CHECK(bucket_floor(c.bucket) == c.floor, std::to_string(c.bucket));
    }
}

static void test_worked_example() {
    namespace fs = std::filesystem;
    const fs::path folder = fs::temp_directory_path() / ("log-stats-test-" + std::to_string(getpid()));
    fs::create_directory(folder);
    std::ofstream(folder / "a.log") << R"(2026-12-27T16:33:17.482Z INFO api-gateway GET /v1/users/48213 200 1834us 5120b
2026-12-27T16:33:17.483Z ERROR billing POST /v1/invoices 503 90412us 312b
2026-12-27T16:33:17.485Z INFO api-gateway GET /v1/users/7 200 950us 4096b
2026-12-27T16:33:17.480Z WARN api-gateway GET /v1/users/99/orders 404 15us 0b
2026-12-27T16:33:17.490Z INFO billing POST /v1/invoices 201 2100us 88b
)";
    std::ofstream(folder / "b.log") << R"(2026-12-27T16:33:17.491Z INFO api-gateway GET /v1/users/48213 200 us 5120b
2026-12-27T16:33:17.492Z TRACE billing GET /v1/invoices 200 10us 10b
2026-12-27T16:33:17.493Z INFO billing  GET /v1/invoices 200 10us 10b

2026-12-27T16:33:17.494Z DEBUG search GET /v2/query 599 0us 999999999b
2026-12-27T16:33:17.495Z INFO search GET /v2/query 200 007us 1b
2026-12-27T24:00:00.000Z INFO search GET /v2/query 200 7us 1b
)";
    Stats stats;
    std::string error;
    const bool ok = scan_folder(folder.c_str(), stats, error);
    fs::remove_all(folder);
    CHECK(ok, error);
    const std::string expected = "files\t2\nlines\t12\nvalid\t6\nmalformed\t6\n"
                                 "first\t2026-12-27T16:33:17.480Z\nlast\t2026-12-27T16:33:17.494Z\n"
                                 "DEBUG\t1\nINFO\t3\nWARN\t1\nERROR\t1\n"
                                 "service\tmethod\troute\tcount\terrors\tbytes\tavg_us\tp99_us\tmax_us\n"
                                 "api-gateway\tGET\t/v1/users/:id\t2\t0\t9216\t1392\t1792\t1834\n"
                                 "billing\tPOST\t/v1/invoices\t2\t1\t400\t46256\t90112\t90412\n"
                                 "api-gateway\tGET\t/v1/users/:id/orders\t1\t0\t0\t15\t15\t15\n"
                                 "search\tGET\t/v2/query\t1\t1\t999999999\t0\t0\t0\n";
    CHECK(stats.report() == expected, stats.report());
}

int main() {
    test_parser();
    test_buckets();
    test_worked_example();
    if (failures) return 1;
    std::puts("C++ tests passed");
}
