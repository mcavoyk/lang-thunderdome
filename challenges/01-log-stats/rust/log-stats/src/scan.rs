//! Reads the folder and shares the work between scoped threads.
//!
//! Every file is cut into ranges of up to 1 MiB, and one thread per CPU the process may use
//! (`available_parallelism`) takes the next range from a shared counter. Big files are
//! therefore split and small ones never hold anybody up. A line belongs to the range its
//! first byte is in, so ranges need no coordination: a thread skips the end of the previous
//! range's last line and reads past its own end to finish its last one. Each thread fills
//! its own `Stats`, merged at the end.

use std::fs::{self, File};
use std::io::{self, BufRead, ErrorKind};
use std::os::unix::fs::FileExt;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::thread;

use crate::stats::Stats;

const RANGE_SIZE: u64 = 1 << 20;
const BUFFER_SIZE: usize = 256 << 10; // far longer than any valid line
const TAIL_READ: u64 = 4 << 10; // read size for finishing a line past the end of a range

struct Range {
    file: usize,
    start: u64,
    end: u64,
}

pub fn scan_folder(folder: &Path) -> io::Result<Stats> {
    let (files, ranges) = plan(folder)?;
    let workers = thread::available_parallelism().map_or(1, usize::from).min(ranges.len()).max(1);
    let next = AtomicUsize::new(0);
    let failed = AtomicBool::new(false);

    let work = || {
        let mut stats = Stats::new();
        let mut buffer = vec![0; BUFFER_SIZE];
        while !failed.load(Ordering::Relaxed)
            && let Some(range) = ranges.get(next.fetch_add(1, Ordering::Relaxed))
        {
            let path = &files[range.file];
            if let Err(e) = scan_range(path, range, &mut buffer, &mut stats) {
                failed.store(true, Ordering::Relaxed);
                return Err(with_path(e, path));
            }
        }
        Ok(stats)
    };
    let results: Vec<io::Result<Stats>> = thread::scope(|scope| {
        let threads: Vec<_> = (0..workers).map(|_| scope.spawn(work)).collect();
        threads.into_iter().map(|t| t.join().unwrap_or_else(|_| Err(io::Error::other("worker panicked")))).collect()
    });

    let mut total = Stats::new();
    for stats in results {
        total.merge(stats?);
    }
    total.files = files.len() as u64;
    Ok(total)
}

fn with_path(e: io::Error, path: &Path) -> io::Error {
    io::Error::new(e.kind(), format!("{}: {e}", path.display()))
}

/// Lists the ranges to read. An empty file still gets one, so it is opened.
fn plan(folder: &Path) -> io::Result<(Vec<PathBuf>, Vec<Range>)> {
    let mut files = Vec::new();
    let mut ranges = Vec::new();
    for entry in fs::read_dir(folder).map_err(|e| with_path(e, folder))? {
        let path = entry?.path();
        let meta = fs::metadata(&path).map_err(|e| with_path(e, &path))?;
        if !meta.is_file() {
            return Err(with_path(io::Error::other("not a regular file"), &path));
        }
        let mut start = 0;
        loop {
            let end = meta.len().min(start + RANGE_SIZE);
            ranges.push(Range { file: files.len(), start, end });
            if end == meta.len() {
                break;
            }
            start = end;
        }
        files.push(path);
    }
    Ok((files, ranges))
}

/// Length of the first line including its newline, if it ends in `data`.
///
/// `skip_until` is the standard library's way to reach its fast byte search.
fn line_length(mut data: &[u8]) -> Option<usize> {
    let all = data;
    let n = data.skip_until(b'\n').unwrap_or(0);
    (n > 0 && all[n - 1] == b'\n').then_some(n)
}

fn read_at(file: &File, buffer: &mut [u8], offset: u64) -> io::Result<usize> {
    loop {
        match file.read_at(buffer, offset) {
            Err(e) if e.kind() == ErrorKind::Interrupted => {}
            result => return result,
        }
    }
}

fn scan_range(path: &Path, range: &Range, buffer: &mut [u8], stats: &mut Stats) -> io::Result<()> {
    let file = File::open(path)?;
    let mut skipping = range.start > 0; // dropping bytes up to and including the next newline
    // Start one byte early: if that byte is a newline, the range starts on a new line.
    let mut base = range.start - u64::from(skipping); // file offset of buffer[0]
    let mut filled = 0;
    while base < range.end {
        let at = base + filled as u64;
        let want = if at < range.end { range.end - at } else { TAIL_READ };
        let limit = buffer.len().min(filled + want as usize);
        let n = read_at(&file, &mut buffer[filled..limit], at)?;
        let at_end = n == 0;
        let data = &buffer[..filled + n];
        let mut i = 0;
        if skipping {
            match line_length(data) {
                Some(n) => i = n,
                None if at_end => return Ok(()),
                None => {
                    base += data.len() as u64;
                    filled = 0;
                    continue;
                }
            }
            skipping = false;
        }
        let limit = range.end - base; // lines starting here or later belong to the next range
        while (i as u64) < limit
            && let Some(n) = line_length(&data[i..])
        {
            stats.add_line(&data[i..i + n - 1]);
            i += n;
        }
        if i as u64 >= limit {
            return Ok(());
        }
        if at_end {
            if i < data.len() {
                stats.add_line(&data[i..]);
            }
            return Ok(());
        }
        let len = data.len();
        if i == 0 && len == buffer.len() {
            stats.add_malformed(); // longer than the buffer, so it cannot be valid
            skipping = true;
            base += len as u64;
            filled = 0;
            continue;
        }
        buffer.copy_within(i..len, 0);
        filled = len - i;
        base += i as u64;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    const A: &str = "\
2026-12-27T16:33:17.482Z INFO api-gateway GET /v1/users/48213 200 1834us 5120b
2026-12-27T16:33:17.483Z ERROR billing POST /v1/invoices 503 90412us 312b
2026-12-27T16:33:17.485Z INFO api-gateway GET /v1/users/7 200 950us 4096b
2026-12-27T16:33:17.480Z WARN api-gateway GET /v1/users/99/orders 404 15us 0b
2026-12-27T16:33:17.490Z INFO billing POST /v1/invoices 201 2100us 88b
";
    const B: &str = "\
2026-12-27T16:33:17.491Z INFO api-gateway GET /v1/users/48213 200 us 5120b
2026-12-27T16:33:17.492Z TRACE billing GET /v1/invoices 200 10us 10b
2026-12-27T16:33:17.493Z INFO billing  GET /v1/invoices 200 10us 10b

2026-12-27T16:33:17.494Z DEBUG search GET /v2/query 599 0us 999999999b
2026-12-27T16:33:17.495Z INFO search GET /v2/query 200 007us 1b
2026-12-27T24:00:00.000Z INFO search GET /v2/query 200 7us 1b
";
    const EXPECTED: &str = "\
files\t2
lines\t12
valid\t6
malformed\t6
first\t2026-12-27T16:33:17.480Z
last\t2026-12-27T16:33:17.494Z
DEBUG\t1
INFO\t3
WARN\t1
ERROR\t1
service\tmethod\troute\tcount\terrors\tbytes\tavg_us\tp99_us\tmax_us
api-gateway\tGET\t/v1/users/:id\t2\t0\t9216\t1392\t1792\t1834
billing\tPOST\t/v1/invoices\t2\t1\t400\t46256\t90112\t90412
api-gateway\tGET\t/v1/users/:id/orders\t1\t0\t0\t15\t15\t15
search\tGET\t/v2/query\t1\t1\t999999999\t0\t0\t0
";

    #[test]
    fn worked_example() -> io::Result<()> {
        let folder = std::env::temp_dir().join(format!("log-stats-test-{}", std::process::id()));
        fs::create_dir_all(&folder)?;
        fs::write(folder.join("a.log"), A)?;
        fs::write(folder.join("b.log"), B)?;
        let result = scan_folder(&folder);
        fs::remove_dir_all(&folder)?;
        let mut out = Vec::new();
        result?.write_report(&mut out)?;
        assert_eq!(String::from_utf8_lossy(&out), EXPECTED);
        Ok(())
    }
}
