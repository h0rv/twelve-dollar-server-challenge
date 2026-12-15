# Python with goroutines and TonIO

This server speaks HTTP/1.1 directly on `0.0.0.0:80`, without Nginx. It requires free threaded CPython 3.15 or newer with the GIL disabled. The build pins 3.15.3t. The HTTP parser, request handlers, JWT checks and transaction logic are written in Python. The server uses SQLite 3.55.0 through the standard library `sqlite3` driver.

The build uses uv to install [goroutines 0.2.0rc3.dev2](https://github.com/h0rv/python-goroutines/tree/35b5fcb9ca9bd9980c4a75025d011652104bcef5) and [a fork of TonIO 0.10.7](https://github.com/h0rv/tonio/tree/82574fc4180d9234ffb8a9c453b60418c14dd6f4) from pinned Git commits. TonIO uses Rust to schedule coroutines, manage timers and handle TCP sockets with epoll. It does not parse HTTP or access the database.

## How it works

The box has one CPU, so I use one application worker in one process. The main thread watches for I/O. The worker owns one SQLite connection and runs each query synchronously. That keeps the transaction code simple, but a slow query or commit can delay other requests.

`go.serve` starts a handler when a client connects. After replying, the handler either processes buffered input, parks the socket with `conn.park()` or closes the connection. A parked socket gets a new handler when it becomes readable. The handler reads headers with `conn.read_until()`, reads the body with `conn.read_exactly()` and writes with `conn.send_all()`. The connection gives other tasks a turn between groups of 16 reads, even if the data is already buffered.

The server keeps the first 50,000 connections open for reuse. While all those slots are taken, new clients get a `Connection: close` reply. Idle connections count toward the limit of 60,000 connections. This leaves room under the file descriptor limit. The parser supports `Content-Length`, but not chunked request bodies.

Each read queries SQLite for current data. SQLite builds the JSON for each post and joins the 20 newest posts in order. Python reads the result as bytes, so it does not have to decode and encode the same JSON. The server keeps no responses or query results between requests. It verifies the signature and expiration of every bearer token on a write.

`go.Batcher` collects up to 64 writes or waits 1 ms from the first queued write. The collector calls `commit` on the same worker as the reads. Each write has its own SQL statement and reply. The worker does not yield during the transaction. It releases successful replies only after SQLite commits. The database uses WAL with `synchronous=NORMAL`. If 512 writes are already waiting, the server returns HTTP 503 for a new write.

## Run the checks

On Ubuntu 24.04 x86_64, run these commands from the challenge root. If you do not already have `seed/feed.db`, run `bash seed/make-seed.sh` first. The seed and test scripts need Node.js 18 or newer, sqlite3, curl, jq and openssl.

The installer downloads uv 0.13.15 and Rust 1.99.1. The build runs as a normal user and compiles TonIO from source with one build job to limit memory use.

```sh
d=submissions/python-goroutines-h0rv
sudo bash "$d/install.sh"
bash test/run.sh "$d"
```

`test/run.sh` builds the server, starts it on `127.0.0.1:3000` with a fresh database, runs the checks and stops it. For the benchmark, `start.sh` runs in the foreground with the `HOST`, `PORT`, `SQLITE_PATH` and `JWT_SECRET` values from the challenge. It needs no other settings or services.
