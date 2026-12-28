//! One HTTP/2 connection (RFC 9113) and its gRPC calls, without any I/O: bytes received go into
//! [`Connection::receive`], and the bytes to send collect in [`Connection::out`].

use crate::hpack::{self, Decoder, Encoder, Head, Paths};
use crate::{Counts, MAX_MESSAGE, Service, Status};

const PREFACE: &[u8] = b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n";
/// The largest frame accepted and sent, HTTP/2's default.
const MAX_FRAME: usize = 16_384;
const MAX_FLOWS: usize = 256;
const MAX_BLOCK: usize = 64 << 10;
const FLOW_WINDOW: usize = 1 << 20;
const CONNECTION_WINDOW: usize = 4 << 20;
const DEFAULT_WINDOW: usize = 65_535;
const LARGEST_WINDOW: i64 = (1 << 31) - 1;

/// A streaming call computes replies until it has this many bytes that its client has no room
/// for, and continues when fewer than `LOW_REPLIES` are left.
const MAX_REPLIES: usize = 16 << 10;
const LOW_REPLIES: usize = 4 << 10;
/// Calls stop computing replies while the socket is this many bytes behind.
const HIGH_UNSENT: usize = 256 << 10;
/// Nothing more is read while the socket is this many bytes behind.
const MAX_UNSENT: usize = 1 << 20;
/// Buffers kept for the next calls of a connection.
const MAX_SPARE: usize = 8;

const DATA: u8 = 0;
const HEADERS: u8 = 1;
const PRIORITY: u8 = 2;
const RST_STREAM: u8 = 3;
const SETTINGS: u8 = 4;
const PUSH_PROMISE: u8 = 5;
const PING: u8 = 6;
const GOAWAY: u8 = 7;
const WINDOW_UPDATE: u8 = 8;
const CONTINUATION: u8 = 9;

const ACK: u8 = 0x1;
const END_STREAM: u8 = 0x1;
const END_HEADERS: u8 = 0x4;
const PADDED: u8 = 0x8;
const HAS_PRIORITY: u8 = 0x20;

/// An HTTP/2 error code.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Error(u32);

const NO_ERROR: Error = Error(0);
const PROTOCOL: Error = Error(1);
const FLOW_CONTROL: Error = Error(3);
const STREAM_CLOSED: Error = Error(5);
const FRAME_SIZE: Error = Error(6);
const REFUSED: Error = Error(7);
const COMPRESSION: Error = Error(9);
const CALM_DOWN: Error = Error(11);

const OK: Status = Status::new(0, "");

/// A call that is not finished.
struct Flow<C> {
    id: u32,
    method: usize,
    /// `None` for a method that takes one message and returns one.
    call: Option<C>,
    /// How many bytes the client has room for.
    window: i64,
    /// Bytes received that the client was not yet given room for again.
    unacked: usize,
    received: u64,
    content_length: Option<u64>,
    /// Bytes received but not handled, from `body_at`.
    body: Vec<u8>,
    body_at: usize,
    /// Replies not sent, from `replies_at`.
    replies: Vec<u8>,
    replies_at: usize,
    /// The client has sent everything.
    ended: bool,
    headers_sent: bool,
    /// How the call ends once all replies are sent.
    status: Option<Status>,
    /// Should be looked at by `pump`.
    dirty: bool,
}

/// The DATA frame being received.
struct Incoming {
    id: u32,
    left: usize,
    padding: usize,
    end: bool,
}

/// The headers being received.
struct Block {
    id: u32,
    end: bool,
    bytes: Vec<u8>,
}

struct Frame<'a> {
    kind: u8,
    flags: u8,
    id: u32,
    payload: &'a [u8],
}

pub struct Connection<S: Service> {
    paths: Paths,
    decoder: Decoder,
    encoder: Encoder,
    greeted: bool,
    has_settings: bool,
    /// Bytes received that wait for the rest of their frame, or for the socket to catch up.
    partial: Vec<u8>,
    incoming: Option<Incoming>,
    block: Option<Block>,
    flows: Vec<Flow<S::Call>>,
    last_id: u32,
    /// How many bytes the client has room for in total, and at first for each call.
    window: i64,
    first_window: i64,
    unacked: usize,
    /// Some flow is dirty.
    dirty: bool,
    spare: Vec<Vec<u8>>,
    /// Bytes to send, from `sent`.
    pub out: Vec<u8>,
    pub sent: usize,
    pub counts: Counts,
}

fn frame(out: &mut Vec<u8>, size: usize, kind: u8, flags: u8, id: u32) {
    out.extend_from_slice(&frame_header(size, kind, flags, id));
}

#[inline]
fn frame_header(size: usize, kind: u8, flags: u8, id: u32) -> [u8; 9] {
    let [_, a, b, c] = (size as u32).to_be_bytes();
    let [d, e, f, g] = id.to_be_bytes();
    [a, b, c, kind, flags, d, e, f, g]
}

/// Writes a HEADERS frame around `write`.
#[inline]
fn headers(out: &mut Vec<u8>, id: u32, end: bool, write: impl FnOnce(&mut Vec<u8>)) {
    let start = out.len();
    let flags = END_HEADERS | if end { END_STREAM } else { 0 };
    frame(out, 0, HEADERS, flags, id);
    write(out);
    // These are far below 256 bytes, as status messages are short constants.
    let size = (out.len() - start - 9) as u16;
    out[start + 1..start + 3].copy_from_slice(&size.to_be_bytes());
}

fn reset(out: &mut Vec<u8>, id: u32, error: Error) {
    frame(out, 4, RST_STREAM, 0, id);
    out.extend_from_slice(&error.0.to_be_bytes());
}

fn window_update(out: &mut Vec<u8>, id: u32, size: usize) {
    frame(out, 4, WINDOW_UPDATE, 0, id);
    out.extend_from_slice(&(size as u32).to_be_bytes());
}

/// Ends a call.
fn finish(out: &mut Vec<u8>, encoder: &mut Encoder, id: u32, headers_sent: bool, status: Status) {
    headers(out, id, true, |out| {
        if !headers_sent {
            encoder.response(out);
        }
        encoder.trailers(out, status.code, status.message);
    });
}

/// Turns the payload after `start + 9` into DATA frames. The first header goes to `start`.
#[inline]
fn split_into_frames(out: &mut Vec<u8>, start: usize, id: u32) {
    let first = start + 9;
    let size = out.len() - first;
    let last = size.saturating_sub(1) / MAX_FRAME;
    out.resize(out.len() + 9 * last, 0);
    // From the last to the first, because each moves to where the next one was.
    for i in (0..=last).rev() {
        let from = first + i * MAX_FRAME;
        let part = (size - i * MAX_FRAME).min(MAX_FRAME);
        let to = from + 9 * i;
        if i > 0 {
            out.copy_within(from..from + part, to);
        }
        out[to - 9..to].copy_from_slice(&frame_header(part, DATA, 0, id));
    }
}

/// The first message in `bytes`, or `None` if it is not complete.
#[inline]
fn first_message(bytes: &[u8]) -> Result<Option<&[u8]>, Status> {
    let Some((&[compressed, a, b, c, d], rest)) = bytes.split_first_chunk() else {
        return Ok(None);
    };
    if compressed != 0 {
        return Err(Status::new(13, "compressed message without an encoding"));
    }
    let size = u32::from_be_bytes([a, b, c, d]) as usize;
    if size > MAX_MESSAGE {
        return Err(Status::new(8, "message too large"));
    }
    Ok(rest.get(..size))
}

/// The message of a request that must have exactly one.
#[inline]
fn only_message(bytes: &[u8]) -> Result<&[u8], Status> {
    match first_message(bytes)? {
        Some(message) if message.len() + 5 == bytes.len() => Ok(message),
        _ => Err(Status::new(13, "expected exactly one message")),
    }
}

/// Passes on complete messages until there are enough replies. Returns how many bytes it used.
#[inline]
fn take_messages<S: Service>(
    call: &mut S::Call,
    bytes: &[u8],
    replies: &mut Vec<u8>,
) -> Result<usize, Status> {
    let mut used = 0;
    while replies.len() < MAX_REPLIES
        && let Some(message) = first_message(&bytes[used..])?
    {
        S::message(call, message, replies)?;
        used += 5 + message.len();
    }
    Ok(used)
}

impl<C> Flow<C> {
    const fn replies_left(&self) -> usize {
        self.replies.len() - self.replies_at
    }

    /// Computes more replies. Returns whether anything changed.
    fn produce<S: Service<Call = C>>(&mut self) -> bool {
        let Some(call) = &mut self.call else {
            return false;
        };
        if self.replies_at > 0 {
            self.replies.drain(..self.replies_at);
            self.replies_at = 0;
        }
        let bytes = &self.body[self.body_at..];
        let left = bytes.len();
        let result = match take_messages::<S>(call, bytes, &mut self.replies) {
            Ok(0) if !self.ended => return false,
            Ok(0) if self.replies.len() >= MAX_REPLIES => return false,
            Ok(0) if left > 0 => Err(Status::new(13, "incomplete message")),
            Ok(0) => S::finish(call, &mut self.replies),
            Ok(used) => {
                self.body_at += used;
                if self.body_at == self.body.len() {
                    self.body.clear();
                    self.body_at = 0;
                } else if self.body_at > self.body.len() / 2 {
                    self.body.drain(..self.body_at);
                    self.body_at = 0;
                }
                Ok(false)
            }
            Err(status) => Err(status),
        };
        self.set_result(result);
        true
    }

    fn set_result(&mut self, result: Result<bool, Status>) {
        self.status = match result {
            Ok(false) => return,
            Ok(true) => Some(OK),
            Err(status) => Some(status),
        };
        self.body.clear();
        self.body_at = 0;
    }
}

impl<S: Service> Connection<S> {
    pub fn new() -> Self {
        let paths = Paths::new(S::METHODS);
        let mut out = Vec::new();
        let settings = [
            (3, MAX_FLOWS),
            (4, FLOW_WINDOW),
            (6, hpack::MAX_HEADER_LIST),
        ];
        frame(&mut out, 6 * settings.len(), SETTINGS, 0, 0);
        for (id, value) in settings {
            out.extend_from_slice(&u16::to_be_bytes(id));
            out.extend_from_slice(&(value as u32).to_be_bytes());
        }
        window_update(&mut out, 0, CONNECTION_WINDOW - DEFAULT_WINDOW);
        Self {
            decoder: Decoder::new(&paths),
            paths,
            encoder: Encoder::new(),
            greeted: false,
            has_settings: false,
            partial: Vec::new(),
            incoming: None,
            block: None,
            flows: Vec::new(),
            last_id: 0,
            window: DEFAULT_WINDOW as i64,
            first_window: DEFAULT_WINDOW as i64,
            unacked: 0,
            dirty: false,
            spare: Vec::new(),
            out,
            sent: 0,
            counts: Counts::default(),
        }
    }

    pub const fn unsent(&self) -> usize {
        self.out.len() - self.sent
    }

    /// Too many bytes wait to be sent to read any more.
    pub const fn is_full(&self) -> bool {
        self.unsent() >= MAX_UNSENT
    }

    /// There is work to continue with now that bytes were sent.
    pub const fn can_resume(&self) -> bool {
        self.unsent() < HIGH_UNSENT && (self.dirty || !self.partial.is_empty())
    }

    /// Handles received bytes. After an error, the connection should be closed once `out` is sent.
    pub fn receive(&mut self, bytes: &[u8]) -> Result<(), Error> {
        let result = self.take_bytes(bytes);
        if let Err(error) = result {
            frame(&mut self.out, 8, GOAWAY, 0, 0);
            self.out.extend_from_slice(&self.last_id.to_be_bytes());
            self.out.extend_from_slice(&error.0.to_be_bytes());
        } else {
            self.pump_all();
        }
        result
    }

    fn take_bytes(&mut self, mut bytes: &[u8]) -> Result<(), Error> {
        while !self.partial.is_empty() {
            let missing = self
                .next_size(&self.partial)
                .saturating_sub(self.partial.len());
            let (now, rest) = bytes.split_at(missing.min(bytes.len()));
            self.partial.extend_from_slice(now);
            bytes = rest;
            let mut partial = std::mem::take(&mut self.partial);
            let used = self.take_frames(&partial)?;
            partial.drain(..used);
            self.partial = partial;
            if used == 0 || self.is_full() {
                self.partial.extend_from_slice(bytes);
                return Ok(());
            }
        }
        let used = self.take_frames(bytes)?;
        self.partial.extend_from_slice(&bytes[used..]);
        Ok(())
    }

    /// How many bytes `take_frames` needs to make progress.
    fn next_size(&self, bytes: &[u8]) -> usize {
        if !self.greeted {
            return PREFACE.len();
        }
        if self.incoming.is_some() {
            return 1;
        }
        match *bytes {
            [_, _, _, DATA, flags, ..] => 9 + usize::from(flags & PADDED != 0),
            [a, b, c, _, _, _, _, _, _, ..] => 9 + u32::from_be_bytes([0, a, b, c]) as usize,
            _ => 9,
        }
    }

    /// Handles everything that is complete. Returns how many bytes it used.
    fn take_frames(&mut self, bytes: &[u8]) -> Result<usize, Error> {
        let mut at = 0;
        if !self.greeted {
            let size = bytes.len().min(PREFACE.len());
            if bytes[..size] != PREFACE[..size] {
                return Err(PROTOCOL);
            }
            if size < PREFACE.len() {
                return Ok(0);
            }
            self.greeted = true;
            at = size;
        }
        while !self.is_full() {
            let rest = &bytes[at..];
            if let Some(incoming) = &mut self.incoming {
                let size = rest.len().min(incoming.left);
                let skip = (rest.len() - size).min(incoming.padding);
                if size + skip == 0 {
                    break;
                }
                incoming.left -= size;
                incoming.padding -= skip;
                let (id, end) = (incoming.id, incoming.left == 0 && incoming.end);
                // The end is reported once, before any padding.
                incoming.end &= !end;
                if incoming.left + incoming.padding == 0 {
                    self.incoming = None;
                }
                at += size + skip;
                if size > 0 || end {
                    self.data(id, &rest[..size], end)?;
                }
                continue;
            }
            let Some((&[a, b, c, kind, flags, d, e, f, g], payload)) = rest.split_first_chunk()
            else {
                break;
            };
            let size = u32::from_be_bytes([0, a, b, c]) as usize;
            let id = u32::from_be_bytes([d & 0x7f, e, f, g]);
            if size > MAX_FRAME {
                return Err(FRAME_SIZE);
            }
            if !self.has_settings && (kind != SETTINGS || flags & ACK != 0) {
                return Err(PROTOCOL);
            }
            if self
                .block
                .as_ref()
                .is_some_and(|b| kind != CONTINUATION || b.id != id)
            {
                return Err(PROTOCOL);
            }
            if kind == DATA {
                let padding = if flags & PADDED == 0 {
                    None
                } else if let Some(&padding) = payload.first() {
                    Some(usize::from(padding))
                } else {
                    break;
                };
                at += 9 + usize::from(padding.is_some());
                let taken = padding.map_or(0, |p| p + 1);
                self.data_header(id, size)?;
                let end = flags & END_STREAM != 0;
                let left = size.checked_sub(taken).ok_or(PROTOCOL)?;
                let padding = padding.unwrap_or(0);
                if left == 0 && end {
                    self.data(id, &[], true)?;
                }
                if left + padding > 0 {
                    self.incoming = Some(Incoming {
                        id,
                        left,
                        padding,
                        end: end && left > 0,
                    });
                }
                continue;
            }
            let Some(payload) = payload.get(..size) else {
                break;
            };
            at += 9 + size;
            self.control(&Frame {
                kind,
                flags,
                id,
                payload,
            })?;
        }
        Ok(at)
    }

    fn control(&mut self, frame: &Frame) -> Result<(), Error> {
        let Frame { id, payload, .. } = *frame;
        match frame.kind {
            HEADERS => self.headers(frame),
            CONTINUATION => {
                let mut block = self.block.take().ok_or(PROTOCOL)?;
                block.bytes.extend_from_slice(payload);
                if block.bytes.len() > MAX_BLOCK {
                    return Err(CALM_DOWN);
                }
                if frame.flags & END_HEADERS != 0 {
                    return self.head(id, block.end, &block.bytes);
                }
                self.block = Some(block);
                Ok(())
            }
            WINDOW_UPDATE => self.window_update(id, payload),
            SETTINGS if id != 0 => Err(PROTOCOL),
            SETTINGS if frame.flags & ACK != 0 && payload.is_empty() => Ok(()),
            SETTINGS if frame.flags & ACK != 0 => Err(FRAME_SIZE),
            SETTINGS => self.settings(payload),
            PING if id != 0 => Err(PROTOCOL),
            PING if payload.len() != 8 => Err(FRAME_SIZE),
            PING => {
                if frame.flags & ACK == 0 {
                    self::frame(&mut self.out, 8, PING, ACK, 0);
                    self.out.extend_from_slice(payload);
                }
                Ok(())
            }
            RST_STREAM if id == 0 || id > self.last_id => Err(PROTOCOL),
            RST_STREAM if payload.len() != 4 => Err(FRAME_SIZE),
            RST_STREAM => {
                if let Some(i) = self.find(id) {
                    self.remove(i);
                }
                Ok(())
            }
            PRIORITY if id == 0 => Err(PROTOCOL),
            PRIORITY if payload.len() != 5 => Err(FRAME_SIZE),
            GOAWAY if id != 0 => Err(PROTOCOL),
            PUSH_PROMISE => Err(PROTOCOL),
            // The client may finish its calls after GOAWAY; unknown frames are ignored.
            _ => Ok(()),
        }
    }

    fn settings(&mut self, payload: &[u8]) -> Result<(), Error> {
        self.has_settings = true;
        let (settings, rest) = payload.as_chunks::<6>();
        if !rest.is_empty() {
            return Err(FRAME_SIZE);
        }
        for &[a, b, c, d, e, f] in settings {
            let value = u32::from_be_bytes([c, d, e, f]);
            match u16::from_be_bytes([a, b]) {
                1 => self.encoder.set_table_size(value as usize),
                2 if value > 1 => return Err(PROTOCOL),
                4 => {
                    let window = i64::from(value);
                    if window > LARGEST_WINDOW {
                        return Err(FLOW_CONTROL);
                    }
                    let change = window - self.first_window;
                    self.first_window = window;
                    for flow in &mut self.flows {
                        flow.window += change;
                        flow.dirty = true;
                        if flow.window > LARGEST_WINDOW {
                            return Err(FLOW_CONTROL);
                        }
                    }
                    self.dirty = true;
                }
                5 if !(1 << 14..1 << 24).contains(&value) => return Err(PROTOCOL),
                _ => {}
            }
        }
        frame(&mut self.out, 0, SETTINGS, ACK, 0);
        Ok(())
    }

    fn window_update(&mut self, id: u32, payload: &[u8]) -> Result<(), Error> {
        let size = <[u8; 4]>::try_from(payload).map_err(|_| FRAME_SIZE)?;
        let size = i64::from(u32::from_be_bytes(size) & 0x7fff_ffff);
        if id == 0 {
            if size == 0 {
                return Err(PROTOCOL);
            }
            // Only flows that had no room left were waiting for this.
            if self.window <= 0 {
                for flow in &mut self.flows {
                    flow.dirty = true;
                }
                self.dirty = true;
            }
            self.window += size;
            return if self.window > LARGEST_WINDOW {
                Err(FLOW_CONTROL)
            } else {
                Ok(())
            };
        }
        let Some(i) = self.find(id) else {
            return if id > self.last_id {
                Err(PROTOCOL)
            } else {
                Ok(())
            };
        };
        let flow = &mut self.flows[i];
        flow.window += size;
        flow.dirty = true;
        self.dirty = true;
        if size == 0 {
            self.abort(i, PROTOCOL);
        } else if flow.window > LARGEST_WINDOW {
            self.abort(i, FLOW_CONTROL);
        }
        Ok(())
    }

    fn headers(&mut self, frame: &Frame) -> Result<(), Error> {
        let mut bytes = frame.payload;
        if frame.flags & PADDED != 0 {
            let (&padding, rest) = bytes.split_first().ok_or(FRAME_SIZE)?;
            let size = rest.len().checked_sub(padding.into()).ok_or(PROTOCOL)?;
            bytes = &rest[..size];
        }
        if frame.flags & HAS_PRIORITY != 0 {
            bytes = bytes.get(5..).ok_or(FRAME_SIZE)?;
        }
        let end = frame.flags & END_STREAM != 0;
        if frame.flags & END_HEADERS != 0 {
            return self.head(frame.id, end, bytes);
        }
        self.block = Some(Block {
            id: frame.id,
            end,
            bytes: bytes.to_vec(),
        });
        Ok(())
    }

    /// Handles the headers that start a call, or the trailers that end a request.
    fn head(&mut self, id: u32, end: bool, bytes: &[u8]) -> Result<(), Error> {
        let head = self
            .decoder
            .decode(bytes, &self.paths)
            .map_err(|e| match e {
                hpack::Error::Compression => COMPRESSION,
                hpack::Error::TooLarge => CALM_DOWN,
            })?;
        if id.is_multiple_of(2) {
            return Err(PROTOCOL);
        }
        if id <= self.last_id {
            // If there is no such call, it ended while these were on their way.
            if let Some(i) = self.find(id) {
                if !end {
                    self.abort(i, PROTOCOL);
                } else if self.flows[i].ended {
                    self.abort(i, STREAM_CLOSED);
                } else {
                    return self.data(id, &[], true);
                }
            }
            return Ok(());
        }
        self.last_id = id;
        if self.flows.len() >= MAX_FLOWS {
            reset(&mut self.out, id, REFUSED);
            return Ok(());
        }
        if head.malformed || (end && head.content_length.is_some_and(|size| size != 0)) {
            reset(&mut self.out, id, PROTOCOL);
            return Ok(());
        }
        if !head.post || !head.grpc {
            let status = if head.post { b"415" } else { b"405" };
            let encoder = &mut self.encoder;
            headers(&mut self.out, id, true, |out| {
                encoder.plain_status(out, status)
            });
            if !end {
                reset(&mut self.out, id, NO_ERROR);
            }
            return Ok(());
        }
        self.call(id, end, &head);
        Ok(())
    }

    fn call(&mut self, id: u32, end: bool, head: &Head) {
        self.counts.calls += 1;
        let method = match *head {
            Head {
                compressed: true, ..
            } => Err(Status::new(12, "unsupported compression")),
            Head {
                bad_timeout: true, ..
            } => Err(Status::new(13, "malformed grpc-timeout")),
            Head { method, .. } => method.ok_or(Status::new(12, "unknown method")),
        };
        let (method, status) = match method {
            Ok(method) => (usize::from(method), None),
            Err(status) => (0, Some(status)),
        };
        let call = S::open(method);
        // Only a streaming call may have no message.
        let status = match status {
            None if end && call.is_none() => Some(Status::new(13, "expected exactly one message")),
            status => status,
        };
        let dirty = end || status.is_some();
        self.dirty |= dirty;
        self.flows.push(Flow {
            id,
            method,
            call,
            window: self.first_window,
            unacked: 0,
            received: 0,
            content_length: head.content_length,
            body: Vec::new(),
            body_at: 0,
            replies: Vec::new(),
            replies_at: 0,
            ended: end,
            headers_sent: false,
            status,
            dirty,
        });
    }

    #[inline]
    fn find(&self, id: u32) -> Option<usize> {
        self.flows.iter().rposition(|f| f.id == id)
    }

    fn buffer(&mut self) -> Vec<u8> {
        self.spare.pop().unwrap_or_default()
    }

    fn recycle(&mut self, mut buffer: Vec<u8>) {
        if buffer.capacity() > 0 && self.spare.len() < MAX_SPARE {
            buffer.clear();
            self.spare.push(buffer);
        }
    }

    fn remove(&mut self, i: usize) {
        let flow = self.flows.swap_remove(i);
        self.recycle(flow.body);
        self.recycle(flow.replies);
    }

    /// Ends a call because the client broke HTTP/2's rules.
    fn abort(&mut self, i: usize, error: Error) {
        reset(&mut self.out, self.flows[i].id, error);
        self.remove(i);
    }

    /// Accounts for the size of a DATA frame, with its padding.
    fn data_header(&mut self, id: u32, size: usize) -> Result<(), Error> {
        self.unacked += size;
        if self.unacked > CONNECTION_WINDOW {
            return Err(FLOW_CONTROL);
        }
        // The window of each call limits what is kept, so this one can open again at once.
        if self.unacked >= CONNECTION_WINDOW / 2 {
            window_update(&mut self.out, 0, self.unacked);
            self.unacked = 0;
        }
        if id == 0 || id > self.last_id {
            return Err(PROTOCOL);
        }
        if let Some(i) = self.find(id) {
            let flow = &mut self.flows[i];
            flow.unacked += size;
            if flow.ended {
                self.abort(i, STREAM_CLOSED);
            } else if flow.unacked > FLOW_WINDOW {
                self.abort(i, FLOW_CONTROL);
            }
        }
        Ok(())
    }

    /// Handles part of a request. `end` says that it is the last part.
    fn data(&mut self, id: u32, bytes: &[u8], end: bool) -> Result<(), Error> {
        let Some(i) = self.find(id) else {
            // The call ended while this was on its way.
            return Ok(());
        };
        let behind = self.unsent() >= HIGH_UNSENT;
        let flow = &mut self.flows[i];
        flow.received += bytes.len() as u64;
        flow.ended = end;
        if flow
            .content_length
            .is_some_and(|size| flow.received > size || (end && flow.received != size))
        {
            self.abort(i, PROTOCOL);
            return Ok(());
        }
        if flow.status.is_some() {
            return Ok(());
        }
        let Some(call) = &mut flow.call else {
            if end {
                self.unary(i, bytes);
                return Ok(());
            }
            if flow.body.capacity() == 0 {
                flow.body = self.spare.pop().unwrap_or_default();
            }
            flow.body.extend_from_slice(bytes);
            if let Err(status) = first_message(&flow.body) {
                flow.set_result(Err(status));
                flow.dirty = true;
                self.dirty = true;
            } else if flow.unacked >= FLOW_WINDOW / 2 {
                window_update(&mut self.out, id, flow.unacked);
                flow.unacked = 0;
            }
            return Ok(());
        };
        flow.dirty = true;
        self.dirty = true;
        let mut rest = bytes;
        let replies_left = flow.replies.len() - flow.replies_at;
        if flow.body.is_empty() && replies_left < LOW_REPLIES && !behind {
            if flow.replies_at > 0 {
                flow.replies.drain(..flow.replies_at);
                flow.replies_at = 0;
            }
            if flow.replies.capacity() == 0 {
                flow.replies = self.spare.pop().unwrap_or_default();
            }
            match take_messages::<S>(call, bytes, &mut flow.replies) {
                Ok(used) => rest = &bytes[used..],
                Err(status) => {
                    flow.set_result(Err(status));
                    return Ok(());
                }
            }
        }
        if !rest.is_empty() {
            if flow.body.capacity() == 0 {
                flow.body = self.spare.pop().unwrap_or_default();
            }
            flow.body.extend_from_slice(rest);
        }
        Ok(())
    }

    /// Answers a complete request that has one message. `bytes` is its last part.
    fn unary(&mut self, i: usize, bytes: &[u8]) {
        let flow = &mut self.flows[i];
        let mut body = std::mem::take(&mut flow.body);
        let request = if body.is_empty() {
            bytes
        } else {
            body.extend_from_slice(bytes);
            &body
        };
        let (id, start, encoder) = (flow.id, self.out.len(), self.encoder);
        headers(&mut self.out, id, false, |out| self.encoder.response(out));
        // Room for the headers of the frame and of the message.
        let data = self.out.len();
        self.out.extend_from_slice(&[0; 14]);
        let result = only_message(request).and_then(|m| S::unary(flow.method, m, &mut self.out));
        if let Err(status) = result {
            self.out.truncate(start);
            self.encoder = encoder;
            finish(&mut self.out, &mut self.encoder, id, false, status);
            self.remove(i);
        } else {
            let size = (self.out.len() - data - 14) as u32;
            self.out[data + 10..data + 14].copy_from_slice(&size.to_be_bytes());
            let payload = i64::from(size) + 5;
            if payload <= flow.window.min(self.window) {
                self.window -= payload;
                split_into_frames(&mut self.out, data, id);
                finish(&mut self.out, &mut self.encoder, id, true, OK);
                self.counts.succeeded += 1;
                self.remove(i);
            } else {
                flow.headers_sent = true;
                flow.status = Some(OK);
                flow.dirty = true;
                self.dirty = true;
                let mut replies = self.buffer();
                replies.extend_from_slice(&self.out[data + 9..]);
                self.flows[i].replies = replies;
                self.out.truncate(data);
            }
        }
        self.recycle(body);
    }

    /// Continues all calls that something changed for.
    pub fn pump_all(&mut self) {
        if !std::mem::take(&mut self.dirty) {
            return;
        }
        let mut i = 0;
        while i < self.flows.len() {
            if self.flows[i].dirty {
                if self.unsent() >= HIGH_UNSENT {
                    self.dirty = true;
                    // Whoever waits longest goes first next time.
                    self.flows.rotate_left(i);
                    return;
                }
                if self.pump(i) {
                    self.remove(i);
                    continue;
                }
            }
            i += 1;
        }
    }

    /// Sends and computes replies of one call as far as possible. Returns whether it is finished.
    fn pump(&mut self, i: usize) -> bool {
        let flow = &mut self.flows[i];
        flow.dirty = false;
        if flow.replies.capacity() == 0 && flow.call.is_some() && flow.status.is_none() {
            flow.replies = self.spare.pop().unwrap_or_default();
        }
        let blocked = loop {
            while flow.replies_left() > 0 {
                let room = usize::try_from(flow.window.min(self.window)).unwrap_or(0);
                let size = flow.replies_left().min(room).min(MAX_FRAME);
                if size == 0 {
                    break;
                }
                if !flow.headers_sent {
                    flow.headers_sent = true;
                    headers(&mut self.out, flow.id, false, |out| {
                        self.encoder.response(out)
                    });
                }
                frame(&mut self.out, size, DATA, 0, flow.id);
                let end = flow.replies_at + size;
                self.out
                    .extend_from_slice(&flow.replies[flow.replies_at..end]);
                flow.replies_at = end;
                flow.window -= size as i64;
                self.window -= size as i64;
            }
            let left = flow.replies_left();
            if let Some(status) = flow.status {
                if left > 0 {
                    return false;
                }
                finish(
                    &mut self.out,
                    &mut self.encoder,
                    flow.id,
                    flow.headers_sent,
                    status,
                );
                self.counts.succeeded += u64::from(status == OK);
                if !flow.ended {
                    // The rest of the request is not needed.
                    reset(&mut self.out, flow.id, NO_ERROR);
                }
                return true;
            }
            if left >= LOW_REPLIES {
                break true;
            }
            if self.out.len() - self.sent >= HIGH_UNSENT {
                flow.dirty = true;
                self.dirty = true;
                break true;
            }
            if !flow.produce::<S>() {
                break false;
            }
        };
        // Requests that wait for the client to read replies hold up the client. An incomplete
        // message does not, as it may be larger than the window.
        let waiting = if blocked {
            flow.body.len() - flow.body_at
        } else {
            0
        };
        let done = flow.unacked.saturating_sub(waiting);
        if !flow.ended && done >= FLOW_WINDOW / 2 {
            window_update(&mut self.out, flow.id, done);
            flow.unacked -= done;
        }
        false
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::reply;

    /// `/Echo` returns its message, `/Double` each message twice, and `/Count` only counts.
    struct Test;

    impl Service for Test {
        type Call = (bool, u8);
        const METHODS: &'static [&'static str] = &["/Echo", "/Double", "/Count"];

        fn open(method: usize) -> Option<Self::Call> {
            (method > 0).then_some((method == 1, 0))
        }
        fn unary(_: usize, request: &[u8], reply: &mut Vec<u8>) -> Result<(), Status> {
            reply.extend_from_slice(request);
            if request == b"bad" {
                return Err(Status::new(3, "bad"));
            }
            Ok(())
        }
        fn message(call: &mut Self::Call, m: &[u8], replies: &mut Vec<u8>) -> Result<(), Status> {
            call.1 += 1;
            for _ in 0..if call.0 { 2 } else { 0 } {
                reply(replies, |out| out.extend_from_slice(m));
            }
            Ok(())
        }
        fn finish(call: &mut Self::Call, replies: &mut Vec<u8>) -> Result<bool, Status> {
            if !call.0 {
                reply(replies, |out| out.push(call.1));
            }
            Ok(true)
        }
    }

    fn put(kind: u8, flags: u8, id: u32, payload: &[u8]) -> Vec<u8> {
        let mut out = Vec::new();
        frame(&mut out, payload.len(), kind, flags, id);
        out.extend_from_slice(payload);
        out
    }

    fn start(window: u32) -> Vec<u8> {
        let mut setting = vec![0, 4];
        setting.extend(window.to_be_bytes());
        [PREFACE.to_vec(), put(SETTINGS, 0, 0, &setting)].concat()
    }

    fn request_headers(path: &str) -> Vec<u8> {
        let mut block = vec![0x83, 0x86, 0x04, path.len() as u8];
        block.extend_from_slice(path.as_bytes());
        block.extend_from_slice(b"\x0f\x10\x10application/grpc");
        block
    }

    fn messages(messages: &[&[u8]]) -> Vec<u8> {
        let mut out = Vec::new();
        for message in messages {
            reply(&mut out, |out| out.extend_from_slice(message));
        }
        out
    }

    fn call(id: u32, path: &str, body: &[u8]) -> Vec<u8> {
        let headers = put(HEADERS, END_HEADERS, id, &request_headers(path));
        [headers, put(DATA, END_STREAM, id, body)].concat()
    }

    /// The frames in `out` as kind, stream and payload.
    fn frames(mut out: &[u8]) -> Vec<(u8, u32, Vec<u8>)> {
        let mut found = Vec::new();
        while let Some((&[a, b, c, kind, _, d, e, f, g], rest)) = out.split_first_chunk() {
            let size = u32::from_be_bytes([0, a, b, c]) as usize;
            found.push((
                kind,
                u32::from_be_bytes([d, e, f, g]),
                rest[..size].to_vec(),
            ));
            out = &rest[size..];
        }
        assert!(out.is_empty());
        found
    }

    /// All reply bytes of a call.
    fn replies(connection: &Connection<Test>, id: u32) -> Vec<u8> {
        let all = frames(&connection.out).into_iter();
        all.filter(|f| (f.0, f.1) == (DATA, id))
            .flat_map(|f| f.2)
            .collect()
    }

    fn counts(calls: u64, succeeded: u64) -> Counts {
        Counts { calls, succeeded }
    }

    #[test]
    fn answers_the_same_however_requests_are_split() {
        let large = vec![7; 40_000];
        let one = messages(&[&large]);
        let two = messages(&[b"ab", b"", b"c"]);
        let block = request_headers("/Double");
        let input = [
            start(1 << 20),
            put(WINDOW_UPDATE, 0, 0, &(1u32 << 20).to_be_bytes()),
            // The headers in three frames, and padded data.
            put(HEADERS, 0, 1, &block[..3]),
            put(CONTINUATION, 0, 1, &block[3..5]),
            put(CONTINUATION, END_HEADERS, 1, &block[5..]),
            put(DATA, PADDED, 1, &[&[3], &two[..6], &[0; 3]].concat()),
            put(HEADERS, END_HEADERS, 3, &request_headers("/Echo")),
            put(DATA, 0, 3, &one[..16_384]),
            put(DATA, PADDED, 1, &[0]),
            put(DATA, 0, 3, &one[16_384..32_768]),
            put(
                DATA,
                PADDED | END_STREAM,
                1,
                &[&[2], &two[6..], &[0; 2]].concat(),
            ),
            put(DATA, END_STREAM, 3, &one[32_768..]),
            put(PING, 0, 0, b"12345678"),
            call(5, "/Echo", &messages(&[b"bad"])),
            call(7, "/Count", &two),
        ]
        .concat();
        for size in [1, 2, 7, 10, 1000, 16_393, input.len()] {
            let mut connection = Connection::<Test>::new();
            for part in input.chunks(size) {
                assert_eq!(connection.receive(part), Ok(()));
            }
            let doubled = messages(&[b"ab", b"ab", b"", b"", b"c", b"c"]);
            assert_eq!(replies(&connection, 1), doubled, "parts of {size}");
            assert!(replies(&connection, 3) == one, "parts of {size}");
            assert_eq!(replies(&connection, 5), b"");
            assert_eq!(replies(&connection, 7), messages(&[&[3]]));
            assert_eq!(connection.counts, counts(4, 3));
            assert!(connection.flows.is_empty() && connection.partial.is_empty());
        }
    }

    #[test]
    fn respects_the_windows_of_the_client() {
        let body = messages(&[&[5u8; 1000][..]; 60]);
        for (path, copies) in [("/Double", 2), ("/Echo", 1)] {
            let body = if copies == 1 {
                messages(&[&[5; 60_000]])
            } else {
                body.clone()
            };
            let mut connection = Connection::<Test>::new();
            assert_eq!(connection.receive(&start(100)), Ok(()));
            let headers = put(HEADERS, END_HEADERS, 1, &request_headers(path));
            assert_eq!(connection.receive(&headers), Ok(()));
            let count = body.chunks(16_384).count();
            for (i, part) in body.chunks(16_384).enumerate() {
                let end = u8::from(i + 1 == count);
                assert_eq!(connection.receive(&put(DATA, end, 1, part)), Ok(()));
            }
            assert_eq!(replies(&connection, 1).len(), 100);
            // Only so much is computed ahead.
            assert!(connection.flows[0].replies.len() <= 61_000);
            let mut room = 100;
            while !connection.flows.is_empty() {
                let more = 777u32.to_be_bytes();
                assert_eq!(connection.receive(&put(WINDOW_UPDATE, 0, 1, &more)), Ok(()));
                assert_eq!(connection.receive(&put(WINDOW_UPDATE, 0, 0, &more)), Ok(()));
                room += 777;
                assert!(replies(&connection, 1).len() <= room);
            }
            assert_eq!(replies(&connection, 1).len(), body.len() * copies);
            assert_eq!(connection.counts, counts(1, 1));
        }
    }

    #[test]
    fn stops_taking_messages_when_replies_are_stuck() {
        let mut connection = Connection::<Test>::new();
        assert_eq!(connection.receive(&start(0)), Ok(()));
        let headers = put(HEADERS, END_HEADERS, 1, &request_headers("/Double"));
        assert_eq!(connection.receive(&headers), Ok(()));
        let data = put(DATA, 0, 1, &messages(&[&[1u8; 1019][..]; 16]));
        for _ in 0..FLOW_WINDOW / 16_384 {
            assert_eq!(connection.receive(&data), Ok(()));
        }
        // The client got no more room, and going on anyway is an error.
        let sent = frames(&connection.out);
        assert!(!sent.iter().any(|f| f.0 == WINDOW_UPDATE && f.1 == 1));
        assert_eq!(connection.receive(&data), Ok(()));
        let sent = frames(&connection.out);
        assert_eq!(sent.last(), Some(&(RST_STREAM, 1, vec![0, 0, 0, 3])));
        assert_eq!(connection.counts, counts(1, 0));
    }

    #[test]
    fn refuses_what_http2_does_not_allow() {
        let echo = request_headers("/Echo");
        let cases = [
            (put(DATA, 0, 0, b""), PROTOCOL),
            (put(DATA, 0, 9, b""), PROTOCOL),
            (put(DATA, 0, 1, &[0; MAX_FRAME + 1]), FRAME_SIZE),
            (put(HEADERS, END_HEADERS, 2, &echo), PROTOCOL),
            (put(HEADERS, END_HEADERS, 1, &[0xff]), COMPRESSION),
            (put(CONTINUATION, END_HEADERS, 1, &echo), PROTOCOL),
            (
                [put(HEADERS, 0, 1, &echo), put(PING, 0, 0, &[0; 8])].concat(),
                PROTOCOL,
            ),
            (put(SETTINGS, 0, 0, &[0, 4, 0xff, 0, 0, 0]), FLOW_CONTROL),
            (put(SETTINGS, 0, 0, &[0]), FRAME_SIZE),
            (put(PING, 0, 0, b"short"), FRAME_SIZE),
            (put(RST_STREAM, 0, 1, &[0; 4]), PROTOCOL),
            (put(WINDOW_UPDATE, 0, 0, &[0; 4]), PROTOCOL),
            (
                put(WINDOW_UPDATE, 0, 0, &[0x7f, 0xff, 0xff, 0xff]),
                FLOW_CONTROL,
            ),
            (put(PUSH_PROMISE, 0, 1, &[0; 4]), PROTOCOL),
        ];
        for (i, (bytes, error)) in cases.iter().enumerate() {
            let mut connection = Connection::<Test>::new();
            assert_eq!(connection.receive(&start(100)), Ok(()));
            assert_eq!(connection.receive(bytes), Err(*error), "case {i}");
            assert_eq!(frames(&connection.out).last().map(|f| f.0), Some(GOAWAY));
        }
        assert_eq!(
            Connection::<Test>::new().receive(b"GET / HTTP/1.1"),
            Err(PROTOCOL)
        );
    }

    #[test]
    fn checks_the_messages_of_unary_calls() {
        let ok = messages(&[b"fine"]);
        let cases = [
            (ok.clone(), 1),
            (messages(&[b"a", b"b"]), 0),
            (vec![], 0),
            (ok[..7].to_vec(), 0),
            ([&[1], &ok[1..]].concat(), 0),
            (vec![0, 1, 0, 0, 0], 0),
        ];
        for (body, succeeded) in cases {
            let mut connection = Connection::<Test>::new();
            let input = [start(100), call(1, "/Echo", &body)].concat();
            assert_eq!(connection.receive(&input), Ok(()));
            assert_eq!(connection.counts, counts(1, succeeded), "{body:?}");
            assert!(connection.flows.is_empty());
        }
    }
}
