//! A small gRPC server library: cleartext HTTP/2 with one event loop per CPU.
//!
//! It decodes requests where they were received and encodes replies straight into the output
//! buffer. It has no TLS, no compression and no deadlines (a client that gives up resets its call).

mod conn;
mod hpack;
pub mod proto;
mod server;

pub use server::{Counts, serve};

/// The largest message gRPC allows by default.
pub const MAX_MESSAGE: usize = 4 << 20;

/// Why a call failed.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Status {
    pub code: u8,
    /// Printable ASCII without `%`, so that it needs no escaping.
    pub message: &'static str,
}

impl Status {
    pub const fn new(code: u8, message: &'static str) -> Self {
        Self { code, message }
    }
}

impl From<proto::Malformed> for Status {
    fn from(_: proto::Malformed) -> Self {
        Self::new(13, "malformed request message")
    }
}

/// The calls a server answers. A method is its index in `METHODS`.
pub trait Service: 'static {
    /// The state of a streaming call.
    type Call;

    /// `/package.Service/Method` for every method.
    const METHODS: &'static [&'static str];

    /// The state of a new call, or `None` if the method takes one message and returns one.
    fn open(method: usize) -> Option<Self::Call>;

    /// Answers a call that takes one message and returns one: appends the reply to `reply`.
    fn unary(method: usize, request: &[u8], reply: &mut Vec<u8>) -> Result<(), Status>;

    /// Takes the next message of a streaming call. Replies are added with [`reply`].
    fn message(call: &mut Self::Call, message: &[u8], replies: &mut Vec<u8>) -> Result<(), Status>;

    /// Called once the client has sent everything, and then for as long as it returns `false`.
    /// Each time it should add a few KB of replies.
    fn finish(call: &mut Self::Call, replies: &mut Vec<u8>) -> Result<bool, Status>;
}

/// Adds one message of a stream, written by `write`.
#[inline]
pub fn reply(replies: &mut Vec<u8>, write: impl FnOnce(&mut Vec<u8>)) {
    let start = replies.len();
    replies.extend_from_slice(&[0; 5]);
    write(replies);
    let size = (replies.len() - start - 5) as u32;
    replies[start + 1..start + 5].copy_from_slice(&size.to_be_bytes());
}
