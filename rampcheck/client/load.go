// A load client with the user loop of bench/load.js. The WHOLE line follows bench/load.js: it counts the ramp and leaves out connect time.
package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"math/rand/v2"
	"net"
	"os"
	"slices"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"syscall"
	"time"
)

var address = os.Getenv("TARGET")

// The first three bytes of the 128 client addresses, so that one server port can take every user.
var source = net.ParseIP(os.Getenv("SOURCE") + ".0").To4()

var thinkScale = 1.0
var freshP = 0.0

const feed = "GET /feed HTTP/1.1\r\nHost: localhost:3000\r\nAccept: application/json\r\nUser-Agent: local\r\n\r\n"

type user struct{ Username, Token string }

// Allocate exact microsecond counts in pages, not one sample per request.
// A rare slow request costs one extra page, not an array up to its latency.
const pageSize = 1024

type histogram struct {
	pages      map[int]*[pageSize]int
	count, max int
}

func (h *histogram) add(us int) {
	if h.pages == nil {
		h.pages = make(map[int]*[pageSize]int)
	}
	key := us / pageSize
	page := h.pages[key]
	if page == nil {
		page = new([pageSize]int)
		h.pages[key] = page
	}
	page[us%pageSize]++
	h.count++
	h.max = max(h.max, us)
}

func (h *histogram) percentile(p int) int {
	if h.count == 0 {
		return 0
	}
	keys := make([]int, 0, len(h.pages))
	for key := range h.pages {
		keys = append(keys, key)
	}
	slices.Sort(keys)
	rank := (h.count - 1) * p / 100
	for _, key := range keys {
		for i, n := range h.pages[key] {
			if rank < n {
				return key*pageSize + i
			}
			rank -= n
		}
	}
	panic("inconsistent histogram")
}

type failure int

const (
	success failure = iota
	dialError
	writeError
	readError
	timeoutError
	protocolError
	statusError
	failureKinds
)

type stats struct {
	latency, lag              histogram
	failures, writes, warmups int
	byKind                    [failureKinds]int
}

type workload struct {
	begin, until       time.Time
	ramp               time.Duration
	paced              bool
	seed               uint64
	users              []user
	dial               func(int) (net.Conn, error)
	open, peak, active atomic.Int64
	wg                 sync.WaitGroup
	mu                 sync.Mutex
	sample, window     stats
	whole              stats
}

func (w *workload) record(start time.Time, elapsed, connect int, write bool, result failure) bool {
	w.mu.Lock()
	defer w.mu.Unlock()
	w.whole.latency.add(elapsed - connect)
	if result != success {
		w.whole.failures++
		w.whole.byKind[result]++
	}
	if w.paced {
		w.window.latency.add(elapsed)
		if result != success {
			w.window.failures++
		}
	}
	if start.Before(w.begin) {
		w.sample.warmups++
		return false
	}
	w.sample.latency.add(elapsed)
	if write {
		w.sample.writes++
	}
	if result != success {
		w.sample.failures++
		w.sample.byKind[result]++
	}
	return result == success
}

func (w *workload) recordLag(due, now time.Time) {
	us := max(0, int(now.Sub(due).Microseconds()))
	w.mu.Lock()
	w.window.lag.add(us)
	if !due.Before(w.begin) {
		w.sample.lag.add(us)
	}
	w.mu.Unlock()
}

// Progress windows count completions. Final results count requests by start time.
func (w *workload) progress(stop <-chan struct{}, done chan<- struct{}) {
	defer close(done)
	every, calm, slow := 2*time.Second, w.active.Load(), 0
	if breakOver > 0 {
		every = time.Second
	}
	ticker := time.NewTicker(every)
	defer ticker.Stop()
	last := w.begin.Add(-w.ramp)
	for {
		select {
		case <-stop:
			return
		case <-ticker.C:
			w.mu.Lock()
			now := time.Now()
			window := w.window
			w.window = stats{}
			w.mu.Unlock()
			memory, err := os.ReadFile("/sys/fs/cgroup/memory.current")
			if err != nil {
				panic(err)
			}
			used, err := strconv.ParseInt(string(bytes.TrimSpace(memory)), 10, 64)
			if err != nil {
				panic(err)
			}
			info, err := os.ReadFile("/proc/meminfo")
			if err != nil {
				panic(err)
			}
			var available, reclaimable int64
			for line := range bytes.Lines(info) {
				if bytes.HasPrefix(line, []byte("MemAvailable:")) {
					fmt.Sscanf(string(line), "MemAvailable: %d", &available)
				}
				if bytes.HasPrefix(line, []byte("SReclaimable:")) {
					fmt.Sscanf(string(line), "SReclaimable: %d", &reclaimable)
				}
			}
			fmt.Printf("tick s=%.1f users=%d open=%d rps=%.1f errors=%d p95=%.2f p99=%.2f client=%d free=%d lag_p99_us=%d lag_max_us=%d at=%d\n", now.Sub(w.begin).Seconds(), w.active.Load(), w.open.Load(), float64(window.latency.count)/now.Sub(last).Seconds(), window.failures, float64(window.latency.percentile(95))/1000, float64(window.latency.percentile(99))/1000, used>>20, (available-reclaimable)>>10, window.lag.percentile(99), window.lag.max, now.Unix())
			if breakOver > 0 {
				if now.After(w.begin) {
					fmt.Printf("BREAK users=none ramp=%d\n", w.active.Load())
					os.Exit(0)
				}
				p95 := float64(window.latency.percentile(95)) / 1000
				// Almost no replies in a second means that the server has stopped, whatever the few replies took.
				answered := float64(window.latency.count)/now.Sub(last).Seconds() > float64(w.active.Load())/40
				if p95 <= breakOver && (answered || w.active.Load() < 20000) && window.failures == 0 {
					calm, slow = w.active.Load(), 0
				} else if slow++; slow == 3 {
					fmt.Printf("BREAK users=%d p95=%.0f errors=%d\n", calm, p95, window.failures)
					os.Exit(0)
				}
			}
			if used > 6000<<20 || available-reclaimable < 1536*1024 {
				panic("load generator memory guard")
			}
			last = now
		}
	}
}

func clientLimit(err error) bool {
	return errors.Is(err, syscall.EMFILE) || errors.Is(err, syscall.ENFILE) ||
		errors.Is(err, syscall.EADDRINUSE) || errors.Is(err, syscall.EADDRNOTAVAIL)
}

func dialLocal(id int) (net.Conn, error) {
	dial := net.Dialer{Timeout: 30 * time.Second, LocalAddr: &net.TCPAddr{IP: net.IPv4(source[0], source[1], source[2], byte(2+id%128))}}
	return dial.Dial("tcp4", address)
}

// Park a small buffer while waiting for the first byte. Only a request that
// actually fills it needs storage for a larger response, e.g. the feed.
var buffers = sync.Pool{New: func() any { return new(replyBuffer) }}
var bodies = sync.Pool{New: func() any { return new([8192]byte) }}

type replyBuffer struct {
	first [512]byte
	body  *[8192]byte
}

func (buf *replyBuffer) grow(b []byte) []byte {
	if buf.body == nil {
		buf.body = bodies.Get().(*[8192]byte)
		return buf.body[:copy(buf.body[:], b)]
	}
	return slices.Grow(b, 4096)
}

func (buf *replyBuffer) release() {
	if buf.body != nil {
		bodies.Put(buf.body)
		buf.body = nil
	}
	buffers.Put(buf)
}

type response struct {
	body    []byte
	code    int
	close   bool
	failure failure
}

func ioFailure(kind failure, err error) response {
	if clientLimit(err) {
		panic(fmt.Errorf("load generator descriptor or local port limit: %w", err))
	}
	if os.IsTimeout(err) {
		kind = timeoutError
	}
	return response{failure: kind, close: true}
}

func call(c net.Conn, req string, buf *replyBuffer) response {
	if err := c.SetDeadline(time.Now().Add(60 * time.Second)); err != nil {
		return ioFailure(writeError, err)
	}
	if _, err := c.Write([]byte(req)); err != nil {
		return ioFailure(writeError, err)
	}
	closeConn := false
	b := buf.first[:0]
	size, start := 0, 0
	for {
		if len(b) == cap(b) {
			b = buf.grow(b)
		}
		n, err := c.Read(b[len(b):cap(b)])
		if err != nil {
			return ioFailure(readError, err)
		}
		if len(b)+n > 65536 {
			return response{failure: protocolError, close: true}
		}
		b = b[:len(b)+n]
		if start == 0 {
			i := bytes.Index(b, []byte("\r\n\r\n"))
			if i < 0 {
				continue
			}
			start = i + 4
			for line := range bytes.SplitSeq(b[:i], []byte("\r\n")) {
				k, v, ok := bytes.Cut(line, []byte(":"))
				if !ok {
					continue
				}
				if bytes.EqualFold(k, []byte("Content-Length")) {
					size, _ = strconv.Atoi(string(bytes.TrimSpace(v)))
				} else if bytes.EqualFold(k, []byte("Connection")) && bytes.EqualFold(bytes.TrimSpace(v), []byte("close")) {
					closeConn = true
				}
			}
			if size <= 0 || size > 65536-start || i < 12 {
				return response{failure: protocolError, close: true}
			}
		}
		if len(b)-start >= size {
			status, _ := strconv.Atoi(string(b[9:12]))
			return response{body: b[start : start+size], code: status, close: closeConn}
		}
	}
}

type post struct{ Id int }
type feedData struct{ Posts []post }

var feeds = sync.Pool{New: func() any { return &feedData{Posts: make([]post, 0, 20)} }}

func parseFeed(body []byte, rng *rand.PCG) int {
	data := feeds.Get().(*feedData)
	defer feeds.Put(data)
	// Unmarshal reuses elements. Never inherit a missing field from a prior feed.
	clear(data.Posts)
	data.Posts = data.Posts[:0]
	if json.Unmarshal(body, data) != nil || len(data.Posts) != 20 {
		panic("bad feed")
	}
	return data.Posts[rand.New(rng).IntN(20)].Id
}

type phase int

const (
	readFeed phase = iota
	readPost
	maybeWrite
)

// A client has one owner at a time: its current callback or its pending timer.
// Keep the full PCG state, but no response buffers or stacks between actions.
type client struct {
	w              *workload
	conn           net.Conn
	rng            rand.PCG
	id, postID, ok int
	mu             sync.Mutex
	timer          *time.Timer
	due            time.Time
	next           phase
	first          bool
}

func (c *client) closeSocket() {
	if c.conn != nil {
		c.conn.Close()
		c.conn = nil
		c.w.open.Add(-1)
	}
}

func (c *client) request(req string, status int) bool {
	w := c.w
	isFeed := req == feed
	if freshP > 0 && rand.Float64() < freshP {
		if i := strings.Index(req, "\r\n"); i > 0 {
			req = req[:i+2] + "Connection: close\r\n" + req[i+2:]
		}
	}
	start := time.Now()
	if !start.Before(w.until) {
		return false
	}
	var dialErr error
	connect := 0
	if c.conn == nil {
		c.conn, dialErr = w.dial(c.id)
		connect = int(time.Since(start).Microseconds())
		if dialErr == nil {
			n := w.open.Add(1)
			for p := w.peak.Load(); n > p && !w.peak.CompareAndSwap(p, n); p = w.peak.Load() {
			}
		}
	}
	res := response{failure: dialError}
	if dialErr == nil {
		buf := buffers.Get().(*replyBuffer)
		defer buf.release()
		res = call(c.conn, req, buf)
		if res.close {
			c.closeSocket()
		}
		ok := res.code == status
		if status == 0 {
			ok = res.code == 200 || res.code == 201
		}
		if res.failure == success && !ok {
			res.failure = statusError
		}
	}
	elapsed := int(time.Since(start).Microseconds())
	if clientLimit(dialErr) {
		panic(fmt.Errorf("load generator descriptor or local port limit after %dus: %w", elapsed, dialErr))
	}
	if w.record(start, elapsed, connect, status != 200, res.failure) {
		c.ok++
	}
	if res.failure == statusError {
		return false
	}
	if res.failure != success {
		c.closeSocket()
		time.Sleep(20 * time.Millisecond)
		return false
	}
	if isFeed {
		c.postID = parseFeed(res.body, &c.rng)
	}
	return true
}

func (c *client) post(path, body string) string {
	u := c.w.users[c.id%len(c.w.users)]
	return fmt.Sprintf("POST %s HTTP/1.1\r\nHost: localhost:3000\r\nAuthorization: Bearer %s\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n%s", path, u.Token, len(body), body)
}

func (c *client) step(p phase) (phase, time.Duration) {
	rng := rand.New(&c.rng)
	pause := func(min, span float64) time.Duration {
		if !c.w.paced {
			return 0
		}
		return time.Duration((min + rng.Float64()*span) * 1e9 * thinkScale)
	}
	switch p {
	case readFeed:
		if !c.request(feed, 200) {
			return readFeed, pause(3, 4)
		}
		return readPost, pause(3, 4)
	case readPost:
		path := "/posts/" + strconv.Itoa(c.postID)
		c.request("GET "+path+" HTTP/1.1\r\nHost: localhost:3000\r\nAccept: application/json\r\nUser-Agent: local\r\n\r\n", 200)
		return maybeWrite, pause(3, 5)
	case maybeWrite:
		if rng.Float64() < .15 {
			c.request(c.post("/posts/"+strconv.Itoa(c.postID)+"/like", ""), 0)
		}
		if rng.Float64() < .02 {
			u := c.w.users[c.id%len(c.w.users)]
			body := fmt.Sprintf(`{"body":"%s says hi at %s (VU %d)"}`, u.Username, time.Now().UTC().Format(time.RFC3339Nano), c.id)
			c.request(c.post("/posts", body), 201)
		}
		return readFeed, pause(5, 10)
	default:
		panic("invalid phase")
	}
}

func (c *client) schedule(p phase, due time.Time, first bool) {
	w := c.w
	// Don't schedule hundreds of thousands of simultaneous cutoff callbacks.
	// run holds idle sockets until the sample ends and closes them in one pass.
	if !due.Before(w.until) {
		w.wg.Done()
		return
	}
	// A due timer can fire before AfterFunc returns. Publish the timer and
	// its arguments together, and reuse it only from its own callback.
	c.mu.Lock()
	c.next, c.due, c.first = p, due, first
	if c.timer == nil {
		c.timer = time.AfterFunc(time.Until(due), c.fire)
	} else {
		c.timer.Reset(time.Until(due))
	}
	c.mu.Unlock()
}

func (c *client) fire() {
	c.mu.Lock()
	p, due, first := c.next, c.due, c.first
	c.mu.Unlock()
	w := c.w
	now := time.Now()
	w.recordLag(due, now)
	if first {
		w.active.Add(1)
	}
	if !now.Before(w.until) {
		w.wg.Done()
		return
	}
	next, delay := c.step(p)
	c.schedule(next, time.Now().Add(delay), false)
}

func (w *workload) run(n int) []int {
	clients := make([]client, n)
	w.wg.Add(n)
	for id := range clients {
		c := &clients[id]
		c.w, c.id = w, id
		c.rng.Seed(w.seed, uint64(id))
		if w.paced {
			offset := time.Duration(rand.New(&c.rng).Float64() * float64(w.ramp))
			offset += time.Duration(rand.New(&c.rng).Float64() * 5e9 * thinkScale)
			c.schedule(readFeed, w.begin.Add(-w.ramp+offset), true)
		} else {
			go func() {
				defer w.wg.Done()
				p := readFeed
				for time.Now().Before(w.until) {
					p, _ = c.step(p)
				}
			}()
		}
	}
	time.Sleep(time.Until(w.until))
	w.wg.Wait()
	w.active.Store(0)
	counts := make([]int, n)
	for i := range clients {
		clients[i].closeSocket()
		counts[i] = clients[i].ok
	}
	return counts
}

func cpuStats() (used, throttled int64) {
	data, err := os.ReadFile("/sys/fs/cgroup/cpu.stat")
	if err != nil {
		panic(err)
	}
	for line := range bytes.Lines(data) {
		if bytes.HasPrefix(line, []byte("usage_usec ")) {
			fmt.Sscanf(string(line), "usage_usec %d", &used)
		}
		if bytes.HasPrefix(line, []byte("throttled_usec ")) {
			fmt.Sscanf(string(line), "throttled_usec %d", &throttled)
		}
	}
	return
}

var breakOver float64

func validate(n int, paced bool, ramp, duration time.Duration) {
	if n < 1 || n > 600000 || duration <= 0 || ramp < 0 {
		panic("choose 1 to 600000 loopback users and a positive sample time")
	}
	if n > 65000 && (!paced || ramp < time.Minute || duration < 30*time.Second) {
		panic("above 65000 users use -paced, at least -warm=1m and -duration=30s")
	}
}

func main() {
	var w workload
	n := flag.Int("n", 64, "number of local virtual users, not open sockets")
	duration := flag.Duration("duration", 8*time.Second, "sample window")
	flag.DurationVar(&w.ramp, "warm", 3*time.Second, "warm-up time")
	flag.Float64Var(&breakOver, "break", 0, "stop when p95 stays above this many ms for three seconds in a row, or when the ramp ends")
	flag.BoolVar(&w.paced, "paced", false, "stagger arrivals and use think times")
	flag.Float64Var(&thinkScale, "scale", 1.0, "multiply every think time")
	flag.Float64Var(&freshP, "fresh", 0.0, "probability that a request asks the server to close the connection")
	flag.Uint64Var(&w.seed, "seed", 0, "workload seed (random if zero)")
	flag.Parse()
	if w.seed == 0 {
		w.seed = rand.Uint64()
	}
	validate(*n, w.paced, w.ramp, *duration)
	b, e := os.ReadFile("/tokens.json")
	if e != nil || json.Unmarshal(b, &w.users) != nil || len(w.users) == 0 {
		panic("tokens unavailable")
	}
	c, e := net.DialTimeout("tcp4", address, time.Second)
	if e != nil {
		panic(e)
	}
	res := call(c, "GET /health HTTP/1.1\r\nHost: localhost:3000\r\n\r\n", new(replyBuffer))
	c.Close()
	if res.code != 200 {
		panic("health check failed")
	}
	used, throttled := cpuStats()
	w.dial = dialLocal
	w.begin = time.Now().Add(w.ramp)
	w.until = w.begin.Add(*duration)
	if clock := os.Getenv("BOX_CLOCK"); clock != "" {
		stamp := fmt.Sprintf("%d %d\n", w.begin.UnixNano(), w.until.UnixNano())
		if err := os.WriteFile(clock+".tmp", []byte(stamp), 0644); err != nil {
			panic(err)
		}
		if err := os.Rename(clock+".tmp", clock); err != nil {
			panic(err)
		}
	}
	stop, done := make(chan struct{}), make(chan struct{})
	if w.paced {
		go w.progress(stop, done)
	}
	counts := w.run(*n)
	if w.paced {
		close(stop)
		<-done
	}
	if w.open.Load() != 0 {
		panic("client sockets still open")
	}
	endUsed, endThrottled := cpuStats()
	fmt.Printf("generator seed=%d cores=%.3f throttled_ms=%.1f\n", w.seed, float64(endUsed-used)/1e6/time.Since(w.begin.Add(-w.ramp)).Seconds(), float64(endThrottled-throttled)/1000)
	slices.Sort(counts)
	fmt.Printf("WHOLE requests=%d p50=%.1fms p95=%.1fms p99=%.1fms max=%.0fms errors=%d error_percent=%.3f timeouts=%d statuses=%d dials=%d\n", w.whole.latency.count,
		float64(w.whole.latency.percentile(50))/1000, float64(w.whole.latency.percentile(95))/1000, float64(w.whole.latency.percentile(99))/1000, float64(w.whole.latency.max)/1000,
		w.whole.failures, 100*float64(w.whole.failures)/float64(w.whole.latency.count), w.whole.byKind[timeoutError], w.whole.byKind[statusError], w.whole.byKind[dialError])
	all := &w.sample
	m := all.latency.count
	if m == 0 {
		panic("no requests")
	}
	p50, p95, p99 := all.latency.percentile(50), all.latency.percentile(95), all.latency.percentile(99)
	if name := os.Getenv("SERVER_NAME"); name != "" {
		fmt.Print(name, " ")
	}
	fmt.Printf("paced=%t n=%d warm=%s sample=%s requests=%d writes=%d rps=%.1f p50=%.2fms p95=%.2fms p99=%.2fms errors=%d client_ok_min=%d client_ok_median=%d client_ok_max=%d peak_open=%d warm_requests=%d window_s=%.3f "+
		"p95_us=%d p99_us=%d lag_p99_us=%d lag_max_us=%d lag_samples=%d dial_errors=%d write_errors=%d read_errors=%d timeout_errors=%d protocol_errors=%d status_errors=%d\n",
		w.paced, *n, w.ramp, *duration, m, all.writes, float64(m)/duration.Seconds(), float64(p50)/1000, float64(p95)/1000, float64(p99)/1000, all.failures, counts[0], counts[len(counts)/2], counts[len(counts)-1], w.peak.Load(), all.warmups, (w.ramp + *duration).Seconds(),
		p95, p99, all.lag.percentile(99), all.lag.max, all.lag.count, all.byKind[dialError], all.byKind[writeError], all.byKind[readError], all.byKind[timeoutError], all.byKind[protocolError], all.byKind[statusError])
}
