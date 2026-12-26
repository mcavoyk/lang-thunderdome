#![forbid(unsafe_code)]

use bytes::Bytes;
use http_body_util::{BodyExt, Full};
use hyper::client::conn::http1;
use hyper::{Method, Request, StatusCode, Uri};
use hyper_util::rt::TokioIo;
use serde::{Deserialize, Serialize};
use std::sync::Arc;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::Instant;
use tokio::net::TcpStream;

#[derive(Serialize)]
struct ComputeRequest {
    seed: u64,
    iterations: u64,
}

#[derive(Deserialize)]
struct ComputeResponse {
    result: u64,
}

#[derive(Serialize)]
struct Summary {
    requests: usize,
    concurrency: usize,
    iterations: u64,
    elapsed_ms: f64,
    rps: f64,
    p50_us: u64,
    p99_us: u64,
    result: u64,
}

struct Config {
    url: String,
    concurrency: usize,
    requests: usize,
    seed: u64,
    iterations: u64,
}

fn parse_args() -> Config {
    let mut cfg = Config {
        url: "http://127.0.0.1:8080/compute".to_string(),
        concurrency: 32,
        requests: 2000,
        seed: 42,
        iterations: 1000,
    };
    let mut args = std::env::args().skip(1);
    while let Some(arg) = args.next() {
        let Some(val) = args.next() else { break };
        match arg.as_str() {
            "--url" => cfg.url = val,
            "--concurrency" => {
                if let Ok(v) = val.parse() {
                    cfg.concurrency = v;
                }
            }
            "--requests" => {
                if let Ok(v) = val.parse() {
                    cfg.requests = v;
                }
            }
            "--seed" => {
                if let Ok(v) = val.parse() {
                    cfg.seed = v;
                }
            }
            "--iterations" => {
                if let Ok(v) = val.parse() {
                    cfg.iterations = v;
                }
            }
            _ => {}
        }
    }
    cfg
}

#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    let cfg = parse_args();
    let uri: Uri = cfg.url.parse()?;
    let host = uri.host().ok_or("missing host")?.to_string();
    let port = uri.port_u16().unwrap_or(80);
    let path = uri
        .path_and_query()
        .map(|pq| pq.as_str().to_string())
        .unwrap_or_else(|| "/compute".to_string());
    let host_header = format!("{host}:{port}");

    let expected = core_math::compute(cfg.seed, cfg.iterations);
    let payload = Bytes::from(serde_json::to_vec(&ComputeRequest {
        seed: cfg.seed,
        iterations: cfg.iterations,
    })?);

    let next_idx = Arc::new(AtomicUsize::new(0));
    let fail_count = Arc::new(AtomicUsize::new(0));
    let mut handles = Vec::with_capacity(cfg.concurrency);

    let start = Instant::now();
    for _ in 0..cfg.concurrency {
        let addr = format!("{host}:{port}");
        let host_header = host_header.clone();
        let path = path.clone();
        let payload = payload.clone();
        let next_idx = Arc::clone(&next_idx);
        let fail_count = Arc::clone(&fail_count);
        let total = cfg.requests;

        handles.push(tokio::spawn(async move {
            let mut local_latencies = Vec::new();
            let Ok(stream) = TcpStream::connect(&addr).await else {
                fail_count.fetch_add(1, Ordering::Relaxed);
                return local_latencies;
            };
            let _ = stream.set_nodelay(true);
            let io = TokioIo::new(stream);
            let Ok((mut sender, conn)) = http1::handshake(io).await else {
                fail_count.fetch_add(1, Ordering::Relaxed);
                return local_latencies;
            };
            tokio::spawn(async move {
                let _ = conn.await;
            });

            loop {
                let idx = next_idx.fetch_add(1, Ordering::Relaxed);
                if idx >= total {
                    break;
                }
                let t0 = Instant::now();
                let Ok(req) = Request::builder()
                    .method(Method::POST)
                    .uri(&path)
                    .header("host", &host_header)
                    .header("content-type", "application/json")
                    .body(Full::new(payload.clone()))
                else {
                    fail_count.fetch_add(1, Ordering::Relaxed);
                    continue;
                };

                let Ok(resp) = sender.send_request(req).await else {
                    fail_count.fetch_add(1, Ordering::Relaxed);
                    continue;
                };
                if resp.status() != StatusCode::OK {
                    fail_count.fetch_add(1, Ordering::Relaxed);
                    continue;
                }
                let Ok(collected) = resp.into_body().collect().await else {
                    fail_count.fetch_add(1, Ordering::Relaxed);
                    continue;
                };
                let body = collected.to_bytes();
                let Ok(parsed) = serde_json::from_slice::<ComputeResponse>(&body) else {
                    fail_count.fetch_add(1, Ordering::Relaxed);
                    continue;
                };
                if parsed.result != expected {
                    fail_count.fetch_add(1, Ordering::Relaxed);
                    continue;
                }
                local_latencies.push(t0.elapsed().as_micros() as u64);
            }
            local_latencies
        }));
    }

    let mut latencies = Vec::with_capacity(cfg.requests);
    for h in handles {
        if let Ok(mut v) = h.await {
            latencies.append(&mut v);
        }
    }
    let elapsed = start.elapsed();

    let fails = fail_count.load(Ordering::Relaxed);
    if fails > 0 || latencies.len() != cfg.requests {
        eprintln!("failed {fails}/{} requests (got {})", cfg.requests, latencies.len());
        std::process::exit(1);
    }

    latencies.sort_unstable();
    let p50 = latencies[latencies.len() / 2];
    let p99 = latencies[(latencies.len() * 99) / 100];
    let elapsed_ms = elapsed.as_secs_f64() * 1000.0;
    let rps = (cfg.requests as f64) / elapsed.as_secs_f64();

    let summary = Summary {
        requests: cfg.requests,
        concurrency: cfg.concurrency,
        iterations: cfg.iterations,
        elapsed_ms,
        rps,
        p50_us: p50,
        p99_us: p99,
        result: expected,
    };
    println!("{}", serde_json::to_string(&summary)?);
    Ok(())
}
