//! Prints a summary of a folder of access logs. See SPEC.md.

mod scan;
mod stats;

use std::io::{self, Write};
use std::path::Path;
use std::process::ExitCode;

fn run(folder: &Path) -> io::Result<()> {
    let mut report = Vec::new();
    scan::scan_folder(folder)?.write_report(&mut report)?;
    let mut stdout = io::stdout().lock();
    stdout.write_all(&report)?;
    stdout.flush()
}

fn main() -> ExitCode {
    let mut args = std::env::args_os().skip(1);
    let (Some(folder), None) = (args.next(), args.next()) else {
        eprintln!("usage: log-stats <folder>");
        return ExitCode::from(2);
    };
    match run(Path::new(&folder)) {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("log-stats: {e}");
            ExitCode::FAILURE
        }
    }
}
