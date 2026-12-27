//! The Rust contender: a cleartext gRPC server on 127.0.0.1.

mod count;
mod shop;

use std::error::Error;
use std::net::{Ipv4Addr, SocketAddr};

use shop_proto::shop_server::ShopServer;
use tokio::signal::unix::{SignalKind, signal};
use tonic::transport::Server;
use tower::ServiceBuilder;

fn port() -> Result<u16, Box<dyn Error>> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match args.as_slice() {
        [flag, port] if flag == "--port" => Ok(port.parse()?),
        _ => Err("usage: shop-server --port <port>".into()),
    }
}

#[tokio::main]
async fn main() -> Result<(), Box<dyn Error>> {
    let address = SocketAddr::from((Ipv4Addr::LOCALHOST, port()?));
    let mut stop = signal(SignalKind::terminate())?;
    let server = Server::builder()
        .initial_stream_window_size(1 << 20)
        .initial_connection_window_size(4 << 20)
        .layer(
            ServiceBuilder::new()
                .map_request(count::arrived)
                .map_response(count::watch),
        )
        .add_service(ShopServer::new(shop::Service))
        .serve(address);
    tokio::select! {
        result = server => result?,
        _ = stop.recv() => {}
    }
    println!(
        "{{\"calls\": {}, \"failed\": {}}}",
        count::calls(),
        count::failed()
    );
    Ok(())
}
