//! Runs seeded operations on an in-memory graph. See SPEC.md.

mod graph;
mod node;

use std::fmt::Write as _;
use std::io::{self, BufRead, Write};
use std::process::ExitCode;

use graph::{Config, Graph};

const USAGE: &str =
    "usage: graph-index <seed> <nodes> <ttl> <ops-per-round> <warmup-rounds> <rounds>";

fn parse(args: &[String]) -> Result<(Config, u32, u32), String> {
    let [seed, rest @ ..] = args else {
        return Err(USAGE.into());
    };
    // `parse` alone would accept a leading `+`.
    if let Some(arg) = args.iter().find(|a| a.starts_with('+')) {
        return Err(format!("{arg:?}: only digits are allowed\n{USAGE}"));
    }
    let number = |arg: &String| {
        arg.parse::<u32>()
            .map_err(|e| format!("{arg:?}: {e}\n{USAGE}"))
    };
    let seed = seed
        .parse()
        .map_err(|e| format!("{seed:?}: {e}\n{USAGE}"))?;
    let rest = rest.iter().map(number).collect::<Result<Vec<_>, _>>()?;
    let [nodes, ttl, ops, warmup, rounds] = rest[..] else {
        return Err(USAGE.into());
    };
    const LIMIT: u32 = 1 << 30;
    if nodes == 0 || !nodes.is_multiple_of(graph_core::PARTITIONS as u32) || nodes > LIMIT {
        return Err("nodes must be a multiple of 64, from 64 to 2^30".into());
    }
    if ttl == 0 || ttl > 1 << 16 {
        return Err("ttl must be from 1 to 65536".into());
    }
    if u64::from(warmup) + u64::from(rounds) > LIMIT.into() {
        return Err("there can be at most 2^30 rounds".into());
    }
    Ok((
        Config {
            seed,
            nodes,
            ttl,
            ops,
        },
        warmup,
        rounds,
    ))
}

/// The harness measures between its answer to "ready" and our "done". End of input also counts.
fn signal(word: &str) -> io::Result<()> {
    let mut stdout = io::stdout().lock();
    writeln!(stdout, "{word}")?;
    stdout.flush()?;
    io::stdin().lock().read_line(&mut String::new())?;
    Ok(())
}

fn run(config: Config, warmup: u32, rounds: u32) -> io::Result<()> {
    let mut graph = Graph::new(config);
    graph.load();
    graph.run(warmup);
    graph.reset_latencies();
    signal("ready")?;
    graph.run(rounds);
    signal("done")?;

    let t = graph.totals();
    let c = t.count;
    let mut report = format!("checksum {:016x}\n", t.checksum);
    for (name, value) in [
        ("nodes", t.nodes),
        ("edges", t.edges),
        ("walks", c.walks),
        ("missed", c.missed),
        ("visited", c.visited),
        ("created", c.created),
        ("updated", c.updated),
        ("deleted", c.deleted),
        ("linked", c.linked),
        ("unlinked", c.unlinked),
        ("expired", c.expired),
        ("evicted", c.evicted),
    ] {
        let _ = writeln!(report, "{name} {value}");
    }
    for (bucket, count) in graph
        .latencies()
        .into_iter()
        .enumerate()
        .filter(|b| b.1 > 0)
    {
        let _ = writeln!(
            report,
            "latency {} {count}",
            graph_core::bucket_start(bucket)
        );
    }
    let mut stdout = io::stdout().lock();
    stdout.write_all(report.as_bytes())?;
    stdout.flush()?;
    // The process is about to end, so freeing millions of nodes one by one would waste time.
    std::mem::forget(graph);
    Ok(())
}

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args_os()
        .skip(1)
        .map(|a| a.to_string_lossy().into_owned())
        .collect();
    let (config, warmup, rounds) = match parse(&args) {
        Ok(parsed) => parsed,
        Err(e) => {
            eprintln!("graph-index: {e}");
            return ExitCode::from(2);
        }
    };
    match run(config, warmup, rounds) {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            eprintln!("graph-index: {e}");
            ExitCode::FAILURE
        }
    }
}
