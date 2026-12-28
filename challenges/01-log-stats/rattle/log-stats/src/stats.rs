//! Collects parsed lines into groups and prints the report.

use std::cmp::Reverse;
use std::io::{self, Write};

use std::collections::HashMap;
use log_core::{Key, parse};

const BUCKETS: usize = 432;
const LEVELS: [&str; 4] = ["DEBUG", "INFO", "WARN", "ERROR"];

struct Group {
    count: u64,
    errors: u64,
    bytes: u64,
    latency: u64,
    max: u32,
    histogram: [u64; BUCKETS],
}

impl Group {
    const EMPTY: Self = Self { count: 0, errors: 0, bytes: 0, latency: 0, max: 0, histogram: [0; BUCKETS] };

    fn p99(&self) -> u64 {
        let rank = (self.count * 99).div_ceil(100);
        let mut seen = 0;
        for (bucket, n) in self.histogram.iter().enumerate() {
            seen += n;
            if seen >= rank {
                return bucket_floor(bucket);
            }
        }
        0
    }
}

fn bucket_of(v: u32) -> usize {
    if v < 16 {
        return v as usize;
    }
    let e = v.ilog2();
    (16 + (e - 4) * 16 + ((v >> (e - 4)) & 15)) as usize
}

fn bucket_floor(bucket: usize) -> u64 {
    if bucket < 16 {
        return bucket as u64;
    }
    ((16 + (bucket - 16) % 16) as u64) << ((bucket - 16) / 16)
}

/// One worker's partial result.
pub struct Stats {
    pub files: u64,
    malformed: u64,
    first: u64,
    last: u64,
    levels: [u64; 4],
    groups: HashMap<Vec<u8>, Box<Group>>,
    key: Key,
}

impl Stats {
    pub fn new() -> Self {
        Self {
            files: 0,
            malformed: 0,
            first: u64::MAX,
            last: 0,
            levels: [0; 4],
            groups: HashMap::new(),
            key: Key::new(),
        }
    }

    /// Counts a line that is known to be malformed without parsing it.
    pub fn add_malformed(&mut self) {
        self.malformed += 1;
    }

    pub fn add_line(&mut self, line: &[u8]) {
        let Some(record) = parse(line, &mut self.key) else {
            self.malformed += 1;
            return;
        };
        self.first = self.first.min(record.time);
        self.last = self.last.max(record.time);
        self.levels[record.level as usize] += 1;
        // Copies the key only when the group is new.
        let group = match self.groups.get_mut(self.key.as_bytes()) {
            Some(group) => group,
            None => self.groups.entry(self.key.as_bytes().to_vec()).or_insert_with(|| Box::new(Group::EMPTY)),
        };
        group.count += 1;
        group.errors += u64::from(record.status >= 500);
        group.bytes += u64::from(record.size);
        group.latency += u64::from(record.latency);
        group.max = group.max.max(record.latency);
        group.histogram[bucket_of(record.latency)] += 1;
    }

    pub fn merge(&mut self, other: Self) {
        self.files += other.files;
        self.malformed += other.malformed;
        self.first = self.first.min(other.first);
        self.last = self.last.max(other.last);
        for (ours, theirs) in self.levels.iter_mut().zip(other.levels) {
            *ours += theirs;
        }
        for (key, theirs) in other.groups {
            let ours = self.groups.entry(key).or_insert_with(|| Box::new(Group::EMPTY));
            ours.count += theirs.count;
            ours.errors += theirs.errors;
            ours.bytes += theirs.bytes;
            ours.latency += theirs.latency;
            ours.max = ours.max.max(theirs.max);
            for (a, b) in ours.histogram.iter_mut().zip(&theirs.histogram) {
                *a += b;
            }
        }
    }

    pub fn write_report(&self, out: &mut impl Write) -> io::Result<()> {
        let mut rows: Vec<_> = self.groups.iter().collect();
        rows.sort_unstable_by_key(|&(key, group)| (Reverse(group.count), key));
        let valid: u64 = rows.iter().map(|(_, group)| group.count).sum();
        let (first, last) =
            if valid > 0 { (format_time(self.first), format_time(self.last)) } else { ("-".into(), "-".into()) };

        writeln!(out, "files\t{}\nlines\t{}", self.files, valid + self.malformed)?;
        writeln!(out, "valid\t{valid}\nmalformed\t{}\nfirst\t{first}\nlast\t{last}", self.malformed)?;
        for (name, n) in LEVELS.iter().zip(self.levels) {
            writeln!(out, "{name}\t{n}")?;
        }
        writeln!(out, "service\tmethod\troute\tcount\terrors\tbytes\tavg_us\tp99_us\tmax_us")?;
        for (key, group) in rows {
            let Group { count, errors, bytes, latency, max, .. } = **group;
            out.write_all(key)?;
            writeln!(out, "\t{count}\t{errors}\t{bytes}\t{}\t{}\t{max}", latency / count, group.p99())?;
        }
        Ok(())
    }
}

fn format_time(time: u64) -> String {
    let d = format!("{time:017}");
    format!("{}-{}-{}T{}:{}:{}.{}Z", &d[..4], &d[4..6], &d[6..8], &d[8..10], &d[10..12], &d[12..14], &d[14..])
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn buckets() {
        for (value, bucket, floor) in
            [(15, 15, 15), (16, 16, 16), (1000, 111, 992), (90412, 214, 90112), (999_999_999, 429, 973_078_528)]
        {
            assert_eq!(bucket_of(value), bucket);
            assert_eq!(bucket_floor(bucket), floor);
        }
    }
}
