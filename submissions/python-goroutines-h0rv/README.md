# Python with goroutines and TonIO

This server speaks HTTP/1.1 directly, without Nginx. It runs on free threaded CPython 3.15.3 with the GIL disabled. I wrote the HTTP parser, request handlers, JWT checks and write queue in Python. The server uses SQLite 3.55.0 through the standard library `sqlite3` driver.

I wrote [goroutines](https://github.com/h0rv/python-goroutines) to try Go's approach to concurrency in Python. Each connection gets a coroutine so it can wait for data without holding up other connections. The build pins goroutines 0.1.0 and [a fork of TonIO 0.10.7](https://github.com/h0rv/tonio/tree/846d814e584307247f022cc481ee71de2545aecc). TonIO uses Rust to schedule coroutines and watch sockets and timers.

## How it works

The box has one CPU, so I use one application worker in one process. The main thread watches for I/O. The worker owns one SQLite connection and runs each query synchronously. That keeps the transaction code simple, but a slow query or commit can delay other requests.

In `streams.py`, the worker tries to read or write on a nonblocking socket first. It registers the socket with TonIO only if it has to wait. Eight Linux listeners share the same port with `SO_REUSEPORT`. Each has its own queue for incoming connections. `TCP_DEFER_ACCEPT` lets Linux wait for request data before waking the worker.

In `server.py`, the worker starts each connection with `go.detach`. It gives other coroutines a turn after 64 accepts or 16 consecutive requests on one connection. Above 50,000 open connections the server sends `Connection: close` with completed replies. At 60,000 active handlers the listeners wait for space. This leaves room under the file descriptor limit. The parser supports `Content-Length`, but not chunked request bodies.

Each read queries SQLite for current data. SQLite builds the JSON for each post and joins the 20 newest posts in order. Python reads the result as bytes, so it does not have to decode and encode the same JSON. The server keeps no responses or query results between requests. It verifies the signature and expiration of every bearer token on a write.

The first writer waits on a 1 ms timer so up to 64 writes can share a commit. Each write has its own SQL statement and reply. The worker does not yield during the transaction. It releases successful replies only after SQLite commits. The database uses WAL with `synchronous=NORMAL`. If 512 writes are already waiting, the server returns HTTP 503 for a new write.

## Run the checks

On Ubuntu 24.04 x86_64, run these commands from the challenge root after generating the seed database. The installer downloads uv 0.13.15 and Rust 1.99.1. The build runs as a normal user and compiles TonIO from source.

```sh
d=submissions/python-goroutines-h0rv
sudo bash "$d/install.sh"
bash test/run.sh "$d"
```
