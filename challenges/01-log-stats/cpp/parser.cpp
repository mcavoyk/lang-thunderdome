#include "parser.hpp"

#include <algorithm>
#include <cstring>

using std::size_t;
using std::string_view;
using std::uint32_t;
using std::uint64_t;
using std::uint8_t;

namespace {

constexpr size_t kMaxService = 32;
constexpr size_t kMaxPath = 128;
constexpr int kMaxSegments = 8;

constexpr uint8_t kServiceClass = 1; // a-z 0-9 -
constexpr uint8_t kPathClass = 2;    // A-Z a-z 0-9 . _ -

constexpr auto kClasses = [] {
    std::array<uint8_t, 256> table{};
    for (int c = '0'; c <= '9'; c++) table[c] = kServiceClass | kPathClass;
    for (int c = 'a'; c <= 'z'; c++) table[c] = kServiceClass | kPathClass;
    for (int c = 'A'; c <= 'Z'; c++) table[c] = kPathClass;
    table['-'] = kServiceClass | kPathClass;
    table['.'] = table['_'] = kPathClass;
    return table;
}();

bool is(char c, uint8_t wanted) { return kClasses[static_cast<uint8_t>(c)] & wanted; }
bool is_digit(char c) { return static_cast<uint8_t>(c - '0') <= 9; }

bool take(string_view& s, string_view prefix) {
    if (!s.starts_with(prefix)) return false;
    s.remove_prefix(prefix.size());
    return true;
}

bool two_digits(const char* p, uint64_t& out) {
    out = static_cast<uint64_t>(p[0] - '0') * 10 + static_cast<uint64_t>(p[1] - '0');
    return is_digit(p[0]) && is_digit(p[1]);
}

// Reads "YYYY-MM-DDTHH:MM:SS.mmmZ" and the space after it.
bool parse_time(string_view& s, uint64_t& time) {
    if (s.size() < 25) return false;
    const char* p = s.data();
    if (p[4] != '-' || p[7] != '-' || p[10] != 'T' || p[13] != ':' || p[16] != ':' || p[19] != '.' || p[23] != 'Z' ||
        p[24] != ' ')
        return false;
    uint64_t y1, y2, month, day, hour, minute, second, milli;
    if (!two_digits(p, y1) || !two_digits(p + 2, y2) || !two_digits(p + 5, month) || !two_digits(p + 8, day) ||
        !two_digits(p + 11, hour) || !two_digits(p + 14, minute) || !two_digits(p + 17, second) ||
        !two_digits(p + 20, milli) || !is_digit(p[22]))
        return false;
    if (month < 1 || month > 12 || day < 1 || day > 31 || hour > 23 || minute > 59 || second > 59) return false;
    uint64_t date = (y1 * 100 + y2) * 10000 + month * 100 + day;
    uint64_t clock = (hour * 10000 + minute * 100 + second) * 1000 + milli * 10 + static_cast<uint64_t>(p[22] - '0');
    time = date * 1000000000 + clock;
    s.remove_prefix(25);
    return true;
}

bool parse_level(string_view& s, Level& level) {
    if (take(s, "INFO ")) level = Level::Info;
    else if (take(s, "WARN ")) level = Level::Warn;
    else if (take(s, "DEBUG ")) level = Level::Debug;
    else if (take(s, "ERROR ")) level = Level::Error;
    else return false;
    return true;
}

// Reads 1 to 9 digits with no leading zero, except "0" itself.
bool parse_number(string_view& s, uint32_t& value) {
    size_t i = 0;
    value = 0;
    while (i < s.size() && i < 9 && is_digit(s[i])) value = value * 10 + static_cast<uint32_t>(s[i++] - '0');
    // A tenth digit is left in the rest, where no unit can match it.
    if (i == 0 || (s[0] == '0' && i > 1)) return false;
    s.remove_prefix(i);
    return true;
}

} // namespace

struct Parser {
    static bool service(string_view& s, Key& key) {
        if (s.empty() || s[0] < 'a' || s[0] > 'z') return false;
        size_t end = std::min(s.size(), kMaxService + 1); // the space after the service must be in here
        size_t i = 0;
        while (i < end && is(s[i], kServiceClass)) {
            key.buf_[i] = s[i];
            i++;
        }
        if (i == end || s[i] != ' ') return false;
        key.buf_[i] = '\t';
        key.len_ = i + 1;
        s.remove_prefix(i + 1);
        return true;
    }

    static bool method(string_view& s, Key& key) {
        for (string_view name : {"GET ", "POST ", "PUT ", "PATCH ", "DELETE "}) {
            if (!take(s, name)) continue;
            std::memcpy(key.buf_.data() + key.len_, name.data(), name.size() - 1);
            key.len_ += name.size();
            key.buf_[key.len_ - 1] = '\t';
            return true;
        }
        return false;
    }

    // Checks the path and writes it to `key` with number segments as ":id".
    static bool route(string_view& s, Key& key) {
        size_t end = std::min(s.size(), kMaxPath + 1); // the space after the path must be in here
        size_t i = 0;
        size_t n = key.len_;
        for (int segment = 0; segment < kMaxSegments; segment++) {
            if (i == end || s[i] != '/') return false;
            key.buf_[n++] = '/';
            i++;
            size_t start = n;
            bool digits = true;
            while (i < end && is(s[i], kPathClass)) {
                digits &= is_digit(s[i]);
                key.buf_[n++] = s[i++];
            }
            if (n == start || i == end) return false;
            if (digits) {
                std::memcpy(key.buf_.data() + start, ":id", 3);
                n = start + 3;
            }
            if (s[i] == ' ') {
                key.len_ = n;
                s.remove_prefix(i + 1);
                return true;
            }
        }
        return false;
    }
};

std::optional<Record> parse_line(string_view s, Key& key) noexcept {
    Record r;
    // PARSER_EDIT_MARKER
    if (!parse_time(s, r.time) || !parse_level(s, r.level)) return {};
    if (!Parser::service(s, key) || !Parser::method(s, key) || !Parser::route(s, key)) return {};
    if (s.size() < 4 || s[0] < '1' || s[0] > '5' || !is_digit(s[1]) || !is_digit(s[2]) || s[3] != ' ') return {};
    r.status = static_cast<uint32_t>((s[0] - '0') * 100 + (s[1] - '0') * 10 + (s[2] - '0'));
    s.remove_prefix(4);
    if (!parse_number(s, r.latency) || !take(s, "us ")) return {};
    if (!parse_number(s, r.size) || s != "b") return {};
    return r;
}
