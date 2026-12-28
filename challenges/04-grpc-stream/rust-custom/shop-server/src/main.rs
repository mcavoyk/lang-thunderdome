//! The custom Rust contender: a cleartext gRPC server on 127.0.0.1, with its own gRPC library
//! (`../grpc`) and message handling written by hand for each call.

mod catalog;
mod shop;

use std::error::Error;
use std::net::{Ipv4Addr, TcpListener};

fn port() -> Result<u16, Box<dyn Error>> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match args.as_slice() {
        [flag, port] if flag == "--port" => Ok(port.parse()?),
        _ => Err("usage: shop-server --port <port>".into()),
    }
}

fn main() -> Result<(), Box<dyn Error>> {
    let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, port()?))?;
    let counts = grpc::serve::<shop::Shop>(&listener)?;
    let failed = counts.calls - counts.succeeded;
    println!("{{\"calls\": {}, \"failed\": {failed}}}", counts.calls);
    Ok(())
}
