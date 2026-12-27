#include "stats.hpp"

#include <algorithm>
#include <bit>
#include <vector>

using std::uint32_t;
using std::uint64_t;

unsigned bucket_of(uint32_t v) {
    if (v < 16) return v;
    unsigned e = static_cast<unsigned>(std::bit_width(v)) - 1;
    return 16 + (e - 4) * 16 + ((v >> (e - 4)) & 15);
}

uint64_t bucket_floor(unsigned bucket) {
    if (bucket < 16) return bucket;
    return uint64_t{16 + (bucket - 16) % 16} << ((bucket - 16) / 16);
}

uint64_t Stats::Group::p99() const {
    uint64_t rank = (count * 99 + 99) / 100;
    uint64_t seen = 0;
    for (unsigned i = 0; i < histogram.size(); i++) {
        seen += histogram[i];
        if (seen >= rank) return bucket_floor(i);
    }
    return 0;
}

void Stats::add_line(std::string_view line) {
    auto r = parse_line(line, key_);
    if (!r) {
        malformed_++;
        return;
    }
    first_ = std::min(first_, r->time);
    last_ = std::max(last_, r->time);
    levels_[static_cast<size_t>(r->level)]++;
    auto it = groups_.find(key_.view());
    if (it == groups_.end()) it = groups_.emplace(std::string(key_.view()), std::make_unique<Group>()).first;
    Group& g = *it->second;
    g.count++;
    g.errors += r->status >= 500;
    g.bytes += r->size;
    g.latency += r->latency;
    g.max = std::max(g.max, r->latency);
    g.histogram[bucket_of(r->latency)]++;
}

void Stats::merge(Stats&& other) {
    files += other.files;
    malformed_ += other.malformed_;
    first_ = std::min(first_, other.first_);
    last_ = std::max(last_, other.last_);
    for (size_t i = 0; i < levels_.size(); i++) levels_[i] += other.levels_[i];
    for (auto& [key, theirs] : other.groups_) {
        auto& ours = groups_[key];
        if (!ours) {
            ours = std::move(theirs);
            continue;
        }
        ours->count += theirs->count;
        ours->errors += theirs->errors;
        ours->bytes += theirs->bytes;
        ours->latency += theirs->latency;
        ours->max = std::max(ours->max, theirs->max);
        for (size_t i = 0; i < ours->histogram.size(); i++) ours->histogram[i] += theirs->histogram[i];
    }
}

static std::string format_time(uint64_t time) {
    std::string d = std::to_string(time);
    d.insert(0, 17 - d.size(), '0');
    return d.substr(0, 4) + "-" + d.substr(4, 2) + "-" + d.substr(6, 2) + "T" + d.substr(8, 2) + ":" +
           d.substr(10, 2) + ":" + d.substr(12, 2) + "." + d.substr(14) + "Z";
}

std::string Stats::report() const {
    struct Row {
        std::string_view key;
        const Group* group;
    };
    std::vector<Row> rows;
    uint64_t valid = 0;
    for (const auto& [key, group] : groups_) {
        rows.push_back({key, group.get()});
        valid += group->count;
    }
    std::sort(rows.begin(), rows.end(), [](const Row& a, const Row& b) {
        return a.group->count != b.group->count ? a.group->count > b.group->count : a.key < b.key;
    });

    std::string out;
    auto field = [&](std::string_view name, std::string_view value) { out.append(name).append("\t").append(value).append("\n"); };
    field("files", std::to_string(files));
    field("lines", std::to_string(valid + malformed_));
    field("valid", std::to_string(valid));
    field("malformed", std::to_string(malformed_));
    field("first", valid ? format_time(first_) : "-");
    field("last", valid ? format_time(last_) : "-");
    constexpr std::string_view names[] = {"DEBUG", "INFO", "WARN", "ERROR"};
    for (size_t i = 0; i < levels_.size(); i++) field(names[i], std::to_string(levels_[i]));
    out += "service\tmethod\troute\tcount\terrors\tbytes\tavg_us\tp99_us\tmax_us\n";
    for (const auto& [key, g] : rows) {
        out += key;
        for (uint64_t v : {g->count, g->errors, g->bytes, g->latency / g->count, g->p99(), uint64_t{g->max}}) {
            out += '\t';
            out += std::to_string(v);
        }
        out += '\n';
    }
    return out;
}
