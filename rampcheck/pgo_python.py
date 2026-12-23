"""Training run for an interpreter built from source: python pgo_python.py LIBRARIES SCHEMA DB [ROUNDS].
LIBRARIES has the folders of server.py, btreedb and the packages.
It feeds bytes to the server's connections, as the ring does, so the profile holds
the Python that a request runs: the HTTP parser's calls, routing, token checks, reads, batched writes and tasks. It opens no socket."""

import base64
import hmac
import json
import os
import sys
import time
from pathlib import Path

libraries, schema, path, *rest = sys.argv[1:]
sys.path[:0] = libraries.split(":")
os.environ.update(JWT_SECRET="training", SQLITE_PATH=path, HOST="127.0.0.1", PORT="0")

import goroutines as go
import server
import tonio.colored as t
from goroutines._http import _Config, _Connection
from tonio.http import HeadParser

USERS, POSTS, CONNECTIONS = 2_000, 20_000, 1_000
ROUNDS = int(rest[0]) if rest else 150


class Transport:
    """Takes a reply and drops it. The methods are C functions, so that the profile holds no code of this file for them."""

    write_http = staticmethod(slice)
    write = staticmethod(repr)
    close = abort = pause_reading = resume_reading = staticmethod(dict)


def token(user: int) -> bytes:
    def part(value: bytes) -> bytes:
        return base64.urlsafe_b64encode(value).rstrip(b"=")

    claims = {"sub": str(user), "username": f"quiet_otter_{user}", "iat": int(time.time()), "exp": int(time.time()) + 86400}
    signed = part(b'{"alg":"HS256","typ":"JWT"}') + b"." + part(json.dumps(claims, separators=(",", ":")).encode())
    return signed + b"." + part(hmac.digest(server.SECRET, signed, "sha256"))


def request(line: bytes, *headers: bytes, body: bytes = b"") -> bytes:
    return b"\r\n".join([line + b" HTTP/1.1", b"Host: 10.0.0.1", b"User-Agent: Grafana k6/1.0", *headers, b"", body])


def requests(tokens: list[bytes]) -> list[bytes]:
    """The mix of the load test: a feed and one of its posts in every loop, and a write in about one of six."""
    made = []
    for n in range(10_007):
        user = b"Authorization: Bearer " + tokens[n % len(tokens)]
        if n % 100 < 46:
            made.append(request(b"GET /feed"))
        elif n % 100 < 92:
            made.append(request(b"GET /posts/%d" % (POSTS - n % 40)))
        elif n % 100 < 99:
            made.append(request(b"POST /posts/%d/like" % (POSTS - n * 7 % 4000), user, b"Content-Length: 0"))
        else:
            body = json.dumps({"body": f"training post {n} about a server and its database"}).encode()
            made.append(request(b"POST /posts", user, b"Content-Type: application/json", b"Content-Length: %d" % len(body), body=body))
    return made


def fill(db: server.btreedb.Connection) -> None:
    db.executescript(Path(schema).read_text())
    db.executescript(f"""
        WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM n WHERE i<{USERS})
        INSERT INTO users(id,username) SELECT i,'quiet_otter_'||i FROM n;
        WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM n WHERE i<{POSTS})
        INSERT INTO posts(id,user_id,body,created_at) SELECT i,i*7919%{USERS}+1,'a post about latency and coffee '||i,
            strftime('%Y-%m-%dT%H:%M:%fZ','2025-01-01',(i*150)||' seconds') FROM n;
        INSERT INTO likes(user_id,post_id) SELECT i%{USERS}+1,i FROM (SELECT id AS i FROM posts);""")


async def main() -> None:
    import threading

    db = server.database()
    fill(db)
    state = server.Server(db, threading.Event(), threading.Lock())
    parser = HeadParser(["authorization", "transfer-encoding"], max_head=server.MAX_HEAD, max_content_length=server.MAX_BODY)
    config = _Config(state.handle, parser, b"", (OSError, ValueError), server.MAX_HEAD + server.MAX_BODY)
    transport = Transport()
    connections = [_Connection(config, transport) for _ in range(CONNECTIONS)]
    made = requests([token(user) for user in range(1, 201)])
    start, spent, n = time.perf_counter(), 0.0, 0
    for turn in range(ROUNDS):
        began = time.perf_counter()
        for connection in connections:
            connection.data_received(made[n % len(made)])
            n += 1
        spent += time.perf_counter() - began
        for at in range(turn % 50, CONNECTIONS, 50):
            connections[at].connection_lost(None)
            connections[at] = _Connection(config, transport)
        #: long enough for the batch of this round to commit and answer
        await t.sleep(server.WRITE_WINDOW * 1.5)
    await t.sleep(0.2)
    ((likes,),) = db.execute("SELECT count(*) FROM likes")
    ((posts,),) = db.execute("SELECT count(*) FROM posts")
    assert state.queued_writes == 0 and likes > POSTS and posts > POSTS, (state.queued_writes, likes, posts)
    print(f"trained on {n} requests in {time.perf_counter() - start:.1f} s, {spent / n * 1e6:.2f} us each before the commits")
    db.close()


for suffix in ("", "-wal", "-shm"):
    Path(path + suffix).unlink(missing_ok=True)
go.run(main, threads=0, blocking_threads=1)
