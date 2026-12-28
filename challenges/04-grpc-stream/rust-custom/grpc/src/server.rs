//! The event loops: one thread per CPU, each with its own connections.

use std::io::{self, ErrorKind, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::os::fd::OwnedFd;
use std::os::unix::net::UnixStream;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::{Mutex, PoisonError};
use std::thread;

use rustix::buffer::spare_capacity;
use rustix::event::{EventfdFlags, epoll, eventfd};
use rustix::thread::{CpuSet, sched_getaffinity, sched_setaffinity};

use crate::Service;
use crate::conn::Connection;

const READ_BUFFER: usize = 256 << 10;
const WAKE: u64 = u64::MAX;
const LISTENER: u64 = u64::MAX - 1;

/// How many calls arrived, and how many of them ended with status `OK`.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Counts {
    pub calls: u64,
    pub succeeded: u64,
}

impl Counts {
    fn add(&mut self, other: Self) {
        self.calls += other.calls;
        self.succeeded += other.succeeded;
    }
}

/// How other threads reach a worker.
struct Handle {
    epoll: OwnedFd,
    wake: OwnedFd,
    inbox: Mutex<Vec<TcpStream>>,
    connections: AtomicUsize,
}

struct Client<S: Service> {
    stream: TcpStream,
    connection: Connection<S>,
    interest: epoll::EventFlags,
    /// Close once everything is sent.
    closing: bool,
}

/// Serves until the process receives SIGTERM.
pub fn serve<S: Service>(listener: &TcpListener) -> io::Result<Counts> {
    let (mut signal, on_signal) = UnixStream::pair()?;
    signal_hook::low_level::pipe::register(signal_hook::consts::SIGTERM, on_signal)?;
    listener.set_nonblocking(true)?;
    let workers = (0..thread::available_parallelism()?.get())
        .map(|_| Handle::new())
        .collect::<io::Result<Vec<_>>>()?;
    if let Some(first) = workers.first() {
        epoll::add(
            &first.epoll,
            listener,
            epoll::EventData::new_u64(LISTENER),
            epoll::EventFlags::IN,
        )?;
    }
    let stop = AtomicBool::new(false);
    thread::scope(|scope| {
        let threads: Vec<_> = (0..workers.len())
            .map(|i| {
                let (workers, stop) = (&workers, &stop);
                scope.spawn(move || run::<S>(workers, i, listener, stop))
            })
            .collect();
        signal.read_exact(&mut [0])?;
        stop.store(true, Ordering::Release);
        for worker in &workers {
            worker.wake()?;
        }
        let mut total = Counts::default();
        for thread in threads {
            total.add(
                thread
                    .join()
                    .map_err(|_| io::Error::other("a worker panicked"))??,
            );
        }
        Ok(total)
    })
}

impl Handle {
    fn new() -> io::Result<Self> {
        let epoll = epoll::create(epoll::CreateFlags::CLOEXEC)?;
        let wake = eventfd(0, EventfdFlags::CLOEXEC | EventfdFlags::NONBLOCK)?;
        epoll::add(
            &epoll,
            &wake,
            epoll::EventData::new_u64(WAKE),
            epoll::EventFlags::IN,
        )?;
        Ok(Self {
            epoll,
            wake,
            inbox: Mutex::default(),
            connections: AtomicUsize::new(0),
        })
    }

    fn wake(&self) -> io::Result<()> {
        rustix::io::write(&self.wake, &1u64.to_ne_bytes())?;
        Ok(())
    }
}

/// Accepts all waiting connections, each for the worker that has the fewest.
fn accept(workers: &[Handle], listener: &TcpListener) -> io::Result<()> {
    loop {
        let stream = match listener.accept() {
            Ok((stream, _)) => stream,
            // Also when out of file descriptors: the listener stays ready, so this is tried again.
            Err(_) => return Ok(()),
        };
        if stream
            .set_nonblocking(true)
            .and_then(|()| stream.set_nodelay(true))
            .is_err()
        {
            continue;
        }
        if let Some(worker) = workers
            .iter()
            .min_by_key(|w| w.connections.load(Ordering::Relaxed))
        {
            worker.connections.fetch_add(1, Ordering::Relaxed);
            worker
                .inbox
                .lock()
                .unwrap_or_else(PoisonError::into_inner)
                .push(stream);
            worker.wake()?;
        }
    }
}

/// Keeps the calling thread on one CPU, if there is one for each worker. Otherwise two workers can
/// end up sharing a CPU for a while, and each move to another one loses what is in its caches.
fn pin(index: usize, workers: usize) -> io::Result<()> {
    let allowed = sched_getaffinity(None)?;
    let cpu = (0..CpuSet::MAX_CPU)
        .filter(|&cpu| allowed.is_set(cpu))
        .nth(index);
    if let Some(cpu) = cpu
        && allowed.count() as usize == workers
    {
        let mut only = CpuSet::new();
        only.set(cpu);
        sched_setaffinity(None, &only)?;
    }
    Ok(())
}

fn run<S: Service>(
    workers: &[Handle],
    index: usize,
    listener: &TcpListener,
    stop: &AtomicBool,
) -> io::Result<Counts> {
    let me = &workers[index];
    pin(index, workers.len())?;
    let mut clients: Vec<Option<Client<S>>> = Vec::new();
    let mut events = Vec::with_capacity(64);
    let mut input = vec![0; READ_BUFFER];
    // Lent to whichever connection is being handled, so that they all use the same memory.
    let mut output = Vec::new();
    let mut counts = Counts::default();
    while !stop.load(Ordering::Acquire) {
        events.clear();
        match epoll::wait(&me.epoll, spare_capacity(&mut events), None) {
            Ok(_) | Err(rustix::io::Errno::INTR) => {}
            Err(error) => return Err(error.into()),
        }
        for event in &events {
            match event.data.u64() {
                LISTENER => accept(workers, listener)?,
                WAKE => {
                    // Reading resets it. Nothing to read means that it was already handled.
                    let _ = rustix::io::read(&me.wake, &mut [0; 8]);
                    let mut inbox = me.inbox.lock().unwrap_or_else(PoisonError::into_inner);
                    for stream in inbox.drain(..) {
                        add(&mut clients, &me.epoll, stream)?;
                    }
                }
                slot => {
                    let slot = slot as usize;
                    let Some(Some(client)) = clients.get_mut(slot) else {
                        continue;
                    };
                    if client
                        .ready(&me.epoll, slot, event.flags, &mut input, &mut output)
                        .is_err()
                    {
                        counts.add(client.connection.counts);
                        clients[slot] = None;
                        me.connections.fetch_sub(1, Ordering::Relaxed);
                    }
                }
            }
        }
    }
    for client in clients.iter().flatten() {
        counts.add(client.connection.counts);
    }
    Ok(counts)
}

fn add<S: Service>(
    clients: &mut Vec<Option<Client<S>>>,
    epoll: &OwnedFd,
    stream: TcpStream,
) -> io::Result<()> {
    let slot = clients
        .iter()
        .position(Option::is_none)
        .unwrap_or(clients.len());
    if slot == clients.len() {
        clients.push(None);
    }
    let interest = epoll::EventFlags::IN;
    epoll::add(
        epoll,
        &stream,
        epoll::EventData::new_u64(slot as u64),
        interest,
    )?;
    clients[slot] = Some(Client {
        stream,
        connection: Connection::new(),
        interest,
        closing: false,
    });
    Ok(())
}

impl<S: Service> Client<S> {
    /// Reads, handles and writes as much as possible. After an error, the connection is over.
    fn ready(
        &mut self,
        epoll: &OwnedFd,
        slot: usize,
        flags: epoll::EventFlags,
        input: &mut [u8],
        output: &mut Vec<u8>,
    ) -> io::Result<()> {
        let connection = &mut self.connection;
        if connection.out.capacity() == 0 {
            std::mem::swap(&mut connection.out, output);
        }
        if flags.contains(epoll::EventFlags::OUT) {
            self.send()?;
        }
        if !flags.difference(epoll::EventFlags::OUT).is_empty()
            && !self.closing
            && !self.connection.is_full()
        {
            match self.stream.read(input) {
                Ok(0) => return Err(ErrorKind::UnexpectedEof.into()),
                Ok(size) => self.closing = self.connection.receive(&input[..size]).is_err(),
                Err(e) if matches!(e.kind(), ErrorKind::WouldBlock | ErrorKind::Interrupted) => {}
                Err(error) => return Err(error),
            }
        }
        self.send()?;
        let connection = &mut self.connection;
        let mut interest = epoll::EventFlags::empty();
        if connection.unsent() > 0 {
            interest |= epoll::EventFlags::OUT;
        } else if self.closing {
            return Err(ErrorKind::ConnectionAborted.into());
        } else {
            if output.capacity() == 0 {
                std::mem::swap(&mut connection.out, output);
            }
        }
        if !self.closing && !connection.is_full() {
            interest |= epoll::EventFlags::IN;
        }
        if interest != self.interest {
            self.interest = interest;
            epoll::modify(
                epoll,
                &self.stream,
                epoll::EventData::new_u64(slot as u64),
                interest,
            )?;
        }
        Ok(())
    }

    /// Sends until the socket is full or there is nothing left to send.
    fn send(&mut self) -> io::Result<()> {
        let connection = &mut self.connection;
        loop {
            while connection.unsent() > 0 {
                match self.stream.write(&connection.out[connection.sent..]) {
                    Ok(size) => connection.sent += size,
                    Err(e) if e.kind() == ErrorKind::Interrupted => {}
                    Err(e) if e.kind() == ErrorKind::WouldBlock => break,
                    Err(error) => return Err(error),
                }
            }
            let blocked = connection.unsent() > 0;
            if blocked && connection.sent > connection.out.len() / 2 {
                connection.out.drain(..connection.sent);
                connection.sent = 0;
            } else if !blocked {
                connection.out.clear();
                connection.sent = 0;
            }
            if self.closing || !connection.can_resume() {
                return Ok(());
            }
            let before = connection.out.len();
            self.closing = connection.receive(&[]).is_err();
            if blocked || connection.out.len() == before {
                return Ok(());
            }
        }
    }
}
