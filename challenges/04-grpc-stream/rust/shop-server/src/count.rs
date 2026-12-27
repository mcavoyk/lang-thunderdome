//! Counts calls when they arrive and again when the server ends them with status `OK`. The
//! difference is every failed call, including those refused before a handler runs.

use std::pin::Pin;
use std::sync::atomic::{AtomicU64, Ordering::Relaxed};
use std::task::{Context, Poll, ready};

use http::{HeaderMap, Response};
use http_body::{Frame, SizeHint};
use tonic::body::Body;

static CALLS: AtomicU64 = AtomicU64::new(0);
static OK: AtomicU64 = AtomicU64::new(0);

pub fn calls() -> u64 {
    CALLS.load(Relaxed)
}

pub fn failed() -> u64 {
    calls() - OK.load(Relaxed)
}

pub fn arrived<T>(request: T) -> T {
    CALLS.fetch_add(1, Relaxed);
    request
}

/// Watches a reply for its final status, which is in the headers if there is no body.
pub fn watch(response: Response<Body>) -> Response<Watched> {
    count_if_ok(response.headers());
    response.map(Watched)
}

fn count_if_ok(headers: &HeaderMap) {
    if headers
        .get("grpc-status")
        .is_some_and(|status| status == "0")
    {
        OK.fetch_add(1, Relaxed);
    }
}

pub struct Watched(Body);

impl http_body::Body for Watched {
    type Data = <Body as http_body::Body>::Data;
    type Error = <Body as http_body::Body>::Error;

    fn poll_frame(
        mut self: Pin<&mut Self>,
        cx: &mut Context<'_>,
    ) -> Poll<Option<Result<Frame<Self::Data>, Self::Error>>> {
        let frame = ready!(Pin::new(&mut self.0).poll_frame(cx));
        if let Some(trailers) = frame
            .as_ref()
            .and_then(|f| f.as_ref().ok())
            .and_then(Frame::trailers_ref)
        {
            count_if_ok(trailers);
        }
        Poll::Ready(frame)
    }

    fn is_end_stream(&self) -> bool {
        self.0.is_end_stream()
    }

    fn size_hint(&self) -> SizeHint {
        self.0.size_hint()
    }
}
