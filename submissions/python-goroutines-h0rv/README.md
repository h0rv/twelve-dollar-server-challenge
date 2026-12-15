# Python with goroutines and TonIO

This server speaks HTTP/1.1 directly on `0.0.0.0:80`, without Nginx. It requires free threaded CPython 3.15 or newer with the GIL disabled. The build pins 3.15.3t. I wrote the HTTP parser, request handlers, JWT checks and write queue in Python. The server uses SQLite 3.55.0 through the standard library `sqlite3` driver.

The build uses uv to install [goroutines 0.2.0rc2.dev1](https://github.com/h0rv/python-goroutines/tree/26e5e54fe73eb2cbef7d75be60b47b8b7fd7e4d8) and [a fork of TonIO 0.10.7](https://github.com/h0rv/tonio/tree/d294ca02cce88e06cf8332ca53676518a486d4e7) from pinned Git commits. TonIO uses Rust to schedule coroutines, manage timers and watch sockets with epoll. This version uses the public `go.serve` API and TonIO's standard Python socket wrapper, not its experimental Rust TCP transport.

## How it works

The box has one CPU, so I use one application worker in one process. The main thread watches for I/O. The worker owns one SQLite connection and runs each query synchronously. That keeps the transaction code simple, but a slow query or commit can delay other requests.

`go.serve` accepts connections, runs one handler per client and closes the socket when the handler returns. The handler reads with `conn.recv()` and writes with `conn.send_all()`. Every request follows the same path, including requests on reused connections. After 16 consecutive requests the handler gives other tasks a turn.

The server keeps the first 50,000 connections open for reuse. While all those slots are taken, new clients get a `Connection: close` reply. Idle connections count toward the limit of 60,000 concurrent handlers. This leaves room under the file descriptor limit. The parser supports `Content-Length`, but not chunked request bodies.

Each read queries SQLite for current data. SQLite builds the JSON for each post and joins the 20 newest posts in order. Python reads the result as bytes, so it does not have to decode and encode the same JSON. The server keeps no responses or query results between requests. It verifies the signature and expiration of every bearer token on a write.

The first writer waits on a 1 ms timer so up to 64 writes can share a commit. Each write has its own SQL statement and reply. The worker does not yield during the transaction. It releases successful replies only after SQLite commits. The database uses WAL with `synchronous=NORMAL`. If 512 writes are already waiting, the server returns HTTP 503 for a new write.

## Run the checks

On Ubuntu 24.04 x86_64, run these commands from the challenge root. If you do not already have `seed/feed.db`, run `bash seed/make-seed.sh` first. The seed and test scripts need Node.js 18 or newer, sqlite3, curl, jq and openssl.

The installer downloads uv 0.13.15 and Rust 1.99.1. The build runs as a normal user and compiles TonIO from source with one build job to limit memory use.

```sh
d=submissions/python-goroutines-h0rv
sudo bash "$d/install.sh"
bash test/run.sh "$d"
```

`test/run.sh` builds the server, starts it on `127.0.0.1:3000` with a fresh database, runs the checks and stops it. For the benchmark, `start.sh` runs in the foreground with the `HOST`, `PORT`, `SQLITE_PATH` and `JWT_SECRET` values from the challenge. It needs no other settings or services.
