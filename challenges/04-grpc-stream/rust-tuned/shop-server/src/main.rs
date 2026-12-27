//! The tuned Rust contender: a cleartext gRPC server on 127.0.0.1. Each CPU gets one thread with
//! its own runtime, and a connection stays on the thread it is given to.

mod count;
mod shop;

use std::error::Error;
use std::net::Ipv4Addr;
use std::time::Duration;

use connectrpc::{ConnectRpcService, Limits};
use hyper::server::conn::http2;
use hyper_util::rt::{TokioExecutor, TokioIo};
use hyper_util::service::TowerToHyperService;
use shop_proto::connect::ShopServer;
use tokio::net::{TcpListener, TcpStream};
use tokio::signal::unix::{SignalKind, signal};
use tokio::sync::mpsc;
use tower::ServiceBuilder;

#[global_allocator]
static ALLOCATOR: mimalloc::MiMalloc = mimalloc::MiMalloc;

fn port() -> Result<u16, Box<dyn Error>> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match args.as_slice() {
        [flag, port] if flag == "--port" => Ok(port.parse()?),
        _ => Err("usage: shop-server --port <port>".into()),
    }
}

/// Serves the connections it is given, on the calling thread.
async fn serve(mut connections: mpsc::Receiver<std::net::TcpStream>) {
    // The default refuses some valid messages of many small parts. The 4 MiB limit on the size of
    // a message still applies.
    let limits = Limits::default().with_element_memory_limit(usize::MAX);
    let service = TowerToHyperService::new(
        ServiceBuilder::new()
            .map_request(count::arrived)
            .map_response(count::watch)
            .service(
                ConnectRpcService::new(ShopServer::new(shop::Service))
                    .with_interceptor(shop::Malformed)
                    .with_limits(limits),
            ),
    );
    let mut http = http2::Builder::new(TokioExecutor::new());
    http.initial_stream_window_size(1 << 20)
        .initial_connection_window_size(4 << 20);
    while let Some(connection) = connections.recv().await {
        if let Ok(connection) = TcpStream::from_std(connection) {
            tokio::spawn(http.serve_connection(TokioIo::new(connection), service.clone()));
        }
    }
}

#[tokio::main(flavor = "current_thread")]
async fn main() -> Result<(), Box<dyn Error>> {
    let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, port()?)).await?;
    let mut stop = signal(SignalKind::terminate())?;
    let mut workers = Vec::new();
    for _ in 0..std::thread::available_parallelism()?.get() {
        let (sender, connections) = mpsc::channel(64);
        let runtime = tokio::runtime::Builder::new_current_thread()
            .enable_all()
            .build()?;
        std::thread::spawn(move || runtime.block_on(serve(connections)));
        workers.push(sender);
    }
    for worker in workers.iter().cycle() {
        tokio::select! {
            accepted = listener.accept() => {
                let ready = accepted.and_then(|(connection, _)| {
                    connection.set_nodelay(true)?;
                    connection.into_std()
                });
                match ready {
                    Ok(connection) => worker.send(connection).await?,
                    // Such as too many open files: wait for some to close.
                    Err(_) => tokio::time::sleep(Duration::from_millis(10)).await,
                }
            }
            _ = stop.recv() => break,
        }
    }
    println!(
        "{{\"calls\": {}, \"failed\": {}}}",
        count::calls(),
        count::failed()
    );
    Ok(())
}
