package rpc

import (
	"errors"
	"fmt"
	"runtime"
	"sync"
	"sync/atomic"

	"golang.org/x/sys/unix"
)

const (
	readBuffer = 256 << 10
	// Slots of epoll events that are not clients.
	slotWake     = -1
	slotListener = -2
)

// Server listens on 127.0.0.1.
type Server struct {
	loops    []*loop
	listener int
	stop     atomic.Bool
	results  chan result
}

type result struct {
	counts Counts
	err    error
}

// loop is an event loop: one thread with its own connections.
type loop struct {
	server *Server
	index  int
	epoll  int
	// Writing to wake makes the loop look at inbox and at whether to stop.
	wake        int
	connections atomic.Int32
	lock        sync.Mutex
	inbox       []int

	service Service
	paths   []methodPath
	static  *staticTable
	clients []*client
	input   []byte
	// Lent to whichever connection is being handled, so that they all use the same memory.
	output []byte
}

type client struct {
	*connection
	fd int
	// The events epoll reports.
	interest uint32
	// Close once everything is sent.
	closing bool
}

// Start serves on the port until Stop. Each event loop calls newService once. A method is known to
// the service by its place in methods, which are written as /package.Service/Method.
func Start(port int, methods []string, newService func() Service) (*Server, error) {
	listener, err := listen(port)
	if err != nil {
		return nil, fmt.Errorf("listening on port %d: %w", port, err)
	}
	// One loop for each CPU the process may use.
	s := &Server{listener: listener, loops: make([]*loop, runtime.GOMAXPROCS(0))}
	// Go lets only GOMAXPROCS threads run Go code at once, and takes that right away from a thread
	// that waits in a system call, if another could use it. The loops do that all the time, and
	// getting it back is slow. With more to go around than there are loops, they keep theirs.
	runtime.GOMAXPROCS(len(s.loops) + 2)
	s.results = make(chan result, len(s.loops))
	paths := newPaths(methods)
	static := newStaticTable(paths)
	for i := range s.loops {
		l := &loop{server: s, index: i, service: newService(), paths: paths, static: static, input: make([]byte, readBuffer)}
		if l.epoll, err = unix.EpollCreate1(unix.EPOLL_CLOEXEC); err != nil {
			return nil, err
		}
		if l.wake, err = unix.Eventfd(0, unix.EFD_CLOEXEC|unix.EFD_NONBLOCK); err != nil {
			return nil, err
		}
		if err = l.watch(unix.EPOLL_CTL_ADD, l.wake, slotWake, unix.EPOLLIN); err != nil {
			return nil, err
		}
		s.loops[i] = l
	}
	if err = s.loops[0].watch(unix.EPOLL_CTL_ADD, listener, slotListener, unix.EPOLLIN); err != nil {
		return nil, err
	}
	for _, l := range s.loops {
		go func() {
			runtime.LockOSThread()
			counts, err := l.run()
			s.results <- result{counts, err}
		}()
	}
	return s, nil
}

func listen(port int) (int, error) {
	fd, err := unix.Socket(unix.AF_INET, unix.SOCK_STREAM|unix.SOCK_NONBLOCK|unix.SOCK_CLOEXEC, 0)
	if err != nil {
		return -1, err
	}
	if err = unix.SetsockoptInt(fd, unix.SOL_SOCKET, unix.SO_REUSEADDR, 1); err != nil {
		return -1, err
	}
	if err = unix.Bind(fd, &unix.SockaddrInet4{Port: port, Addr: [4]byte{127, 0, 0, 1}}); err != nil {
		return -1, err
	}
	return fd, unix.Listen(fd, 4096)
}

// Stop ends the event loops and returns what they counted.
func (s *Server) Stop() (Counts, error) {
	s.stop.Store(true)
	var total Counts
	var errs []error
	for _, l := range s.loops {
		errs = append(errs, l.notify())
	}
	for range s.loops {
		r := <-s.results
		total.add(r.counts)
		errs = append(errs, r.err)
	}
	return total, errors.Join(errs...)
}

func (l *loop) notify() error {
	// The value is in the byte order of the CPU, and any that is not 0 will do.
	_, err := unix.Write(l.wake, []byte{1, 0, 0, 0, 0, 0, 0, 0})
	return err
}

func (l *loop) watch(op, fd, slot int, events uint32) error {
	return unix.EpollCtl(l.epoll, op, fd, &unix.EpollEvent{Events: events, Fd: int32(slot)})
}

// pin keeps the calling thread on one CPU, if there is one for each loop. Otherwise two loops can
// end up sharing a CPU for a while, and each move to another one loses what is in its caches.
func (l *loop) pin() error {
	var allowed unix.CPUSet
	if err := unix.SchedGetaffinity(0, &allowed); err != nil {
		return err
	}
	if allowed.Count() != len(l.server.loops) {
		return nil
	}
	for cpu, left := 0, l.index; ; cpu++ {
		if !allowed.IsSet(cpu) {
			continue
		}
		if left == 0 {
			var only unix.CPUSet
			only.Set(cpu)
			return unix.SchedSetaffinity(0, &only)
		}
		left--
	}
}

func (l *loop) run() (Counts, error) {
	var counts Counts
	if err := l.pin(); err != nil {
		return counts, err
	}
	events := make([]unix.EpollEvent, 64)
	for !l.server.stop.Load() {
		n, err := unix.EpollWait(l.epoll, events, -1)
		if err != nil && err != unix.EINTR {
			return counts, err
		}
		for _, event := range events[:max(n, 0)] {
			switch slot := int(event.Fd); slot {
			case slotListener:
				if err := l.server.accept(); err != nil {
					return counts, err
				}
			case slotWake:
				if err := l.takeInbox(); err != nil {
					return counts, err
				}
			default:
				c := l.clients[slot]
				if c == nil || l.ready(c, slot, event.Events) {
					continue
				}
				c.close()
				counts.add(c.counts)
				l.clients[slot] = nil
				l.connections.Add(-1)
				if err := unix.Close(c.fd); err != nil {
					return counts, err
				}
			}
		}
	}
	for _, c := range l.clients {
		if c != nil {
			counts.add(c.counts)
		}
	}
	return counts, nil
}

// accept takes all waiting connections, each for the loop that has the fewest.
func (s *Server) accept() error {
	for {
		fd, _, err := unix.Accept4(s.listener, unix.SOCK_NONBLOCK|unix.SOCK_CLOEXEC)
		if err != nil {
			// Also when out of file descriptors: the listener stays ready, so this is tried again.
			return nil
		}
		if err := unix.SetsockoptInt(fd, unix.IPPROTO_TCP, unix.TCP_NODELAY, 1); err != nil {
			if err := unix.Close(fd); err != nil {
				return err
			}
			continue
		}
		least := s.loops[0]
		for _, l := range s.loops[1:] {
			if l.connections.Load() < least.connections.Load() {
				least = l
			}
		}
		least.connections.Add(1)
		least.lock.Lock()
		least.inbox = append(least.inbox, fd)
		least.lock.Unlock()
		if err := least.notify(); err != nil {
			return err
		}
	}
}

func (l *loop) takeInbox() error {
	// Reading resets it. Nothing to read means that it was already handled.
	_, _ = unix.Read(l.wake, make([]byte, 8))
	l.lock.Lock()
	defer l.lock.Unlock()
	for _, fd := range l.inbox {
		slot := 0
		for slot < len(l.clients) && l.clients[slot] != nil {
			slot++
		}
		if slot == len(l.clients) {
			l.clients = append(l.clients, nil)
		}
		if err := l.watch(unix.EPOLL_CTL_ADD, fd, slot, unix.EPOLLIN); err != nil {
			return err
		}
		l.clients[slot] = &client{connection: newConnection(l.service, l.paths, l.static), fd: fd, interest: unix.EPOLLIN}
	}
	l.inbox = l.inbox[:0]
	return nil
}

func isTemporary(err error) bool { return err == unix.EAGAIN || err == unix.EINTR }

// ready reads, handles and writes as much as possible. If it returns false, the connection is over.
func (l *loop) ready(c *client, slot int, events uint32) bool {
	if cap(c.out) == 0 {
		c.out, l.output = l.output, nil
	}
	if events&unix.EPOLLOUT != 0 && !c.send() {
		return false
	}
	if events&^unix.EPOLLOUT != 0 && !c.closing && !c.isFull() {
		n, err := unix.Read(c.fd, l.input)
		switch {
		case n > 0:
			c.closing = !c.receive(l.input[:n])
		case err == nil || !isTemporary(err):
			return false
		}
	}
	if !c.send() {
		return false
	}
	interest := uint32(0)
	switch {
	case c.unsent() > 0:
		interest = unix.EPOLLOUT
	case c.closing:
		return false
	case cap(l.output) == 0:
		c.out, l.output = nil, c.out
	}
	if !c.closing && !c.isFull() {
		interest |= unix.EPOLLIN
	}
	if interest != c.interest {
		c.interest = interest
		return l.watch(unix.EPOLL_CTL_MOD, c.fd, slot, interest) == nil
	}
	return true
}

// send sends until the socket is full or there is nothing left to send. If it returns false, the
// connection is over.
func (c *client) send() bool {
	for {
		for c.unsent() > 0 {
			n, err := unix.Write(c.fd, c.out[c.sent:])
			if n > 0 {
				c.sent += n
			}
			if err == unix.EAGAIN {
				break
			}
			if err != nil && err != unix.EINTR {
				return false
			}
		}
		blocked := c.unsent() > 0
		if !blocked {
			c.out, c.sent = c.out[:0], 0
		} else if c.sent > len(c.out)/2 {
			c.out, c.sent = c.out[:copy(c.out, c.out[c.sent:])], 0
		}
		if c.closing || !c.canResume() {
			return true
		}
		before := len(c.out)
		c.closing = !c.receive(nil)
		if blocked || len(c.out) == before {
			return true
		}
	}
}
