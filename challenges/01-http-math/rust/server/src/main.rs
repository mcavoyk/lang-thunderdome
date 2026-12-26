#![forbid(unsafe_code)]

use bytes::Bytes;
use http_body_util::{BodyExt, Full};
use hyper::body::Incoming;
use hyper::server::conn::http1;
use hyper::service::service_fn;
use hyper::{Method, Request, Response, StatusCode};
use hyper_util::rt::TokioIo;
use serde::{Deserialize, Serialize};
use std::net::SocketAddr;
use tokio::net::TcpListener;

#[derive(Deserialize)]
struct ComputeRequest {
    seed: u64,
    iterations: u64,
}

#[derive(Serialize)]
struct ComputeResponse {
    result: u64,
}

fn parse_port() -> u16 {
    let mut args = std::env::args().skip(1);
    while let Some(arg) = args.next() {
        if arg == "--port"
            && let Some(val) = args.next()
            && let Ok(p) = val.parse::<u16>()
        {
            return p;
        }
    }
    8080
}

fn response_with(status: StatusCode, content_type: &'static str, body: Bytes) -> Response<Full<Bytes>> {
    Response::builder()
        .status(status)
        .header("content-type", content_type)
        .body(Full::new(body))
        .unwrap_or_else(|_| Response::new(Full::new(Bytes::from_static(b"internal error"))))
}

async fn handle(req: Request<Incoming>) -> Result<Response<Full<Bytes>>, std::convert::Infallible> {
    match (req.method(), req.uri().path()) {
        (&Method::GET, "/health") => Ok(response_with(
            StatusCode::OK,
            "text/plain",
            Bytes::from_static(b"ok"),
        )),
        (&Method::POST, "/compute") => {
            let Ok(collected) = req.into_body().collect().await else {
                return Ok(response_with(
                    StatusCode::BAD_REQUEST,
                    "text/plain",
                    Bytes::from_static(b"read error"),
                ));
            };
            let body = collected.to_bytes();
            let Ok(parsed) = serde_json::from_slice::<ComputeRequest>(&body) else {
                return Ok(response_with(
                    StatusCode::BAD_REQUEST,
                    "text/plain",
                    Bytes::from_static(b"bad json"),
                ));
            };
            // SERVER_EDIT_MARKER
            let result = core_math::compute(parsed.seed, parsed.iterations);
            let Ok(out) = serde_json::to_vec(&ComputeResponse { result }) else {
                return Ok(response_with(
                    StatusCode::INTERNAL_SERVER_ERROR,
                    "text/plain",
                    Bytes::from_static(b"encode error"),
                ));
            };
            Ok(response_with(
                StatusCode::OK,
                "application/json",
                Bytes::from(out),
            ))
        }
        _ => Ok(response_with(
            StatusCode::NOT_FOUND,
            "text/plain",
            Bytes::from_static(b"not found"),
        )),
    }
}

#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    let port = parse_port();
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    let listener = TcpListener::bind(addr).await?;
    eprintln!("rust math-server listening on {addr}");

    loop {
        let (stream, _) = listener.accept().await?;
        let _ = stream.set_nodelay(true);
        let io = TokioIo::new(stream);
        tokio::spawn(async move {
            let _ = http1::Builder::new()
                .keep_alive(true)
                .serve_connection(io, service_fn(handle))
                .await;
        });
    }
}
