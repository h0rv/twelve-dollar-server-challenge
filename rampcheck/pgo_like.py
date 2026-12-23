"""Training run for the profile guided build of btreedb. It makes a database shaped like the challenge's seed,
with about four likes per post and twenty times that on one post in a hundred, and runs the server's own read and write paths on it. Nothing from this run is kept except compiler profile data."""

import os
import sys

os.environ.setdefault("JWT_SECRET", "training")
os.environ["SQLITE_PATH"] = path = sys.argv[1]
import server  # noqa: E402

SCHEMA = """
CREATE TABLE users (
  id          INTEGER PRIMARY KEY,
  username    TEXT NOT NULL UNIQUE,
  created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE TABLE posts (
  id          INTEGER PRIMARY KEY,
  user_id     INTEGER NOT NULL REFERENCES users(id),
  body        TEXT NOT NULL CHECK (length(body) BETWEEN 1 AND 500),
  created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE TABLE likes (
  user_id     INTEGER NOT NULL REFERENCES users(id),
  post_id     INTEGER NOT NULL REFERENCES posts(id),
  created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
  PRIMARY KEY (user_id, post_id)
);
CREATE INDEX posts_created_at_id_idx ON posts (created_at DESC, id DESC);
CREATE INDEX likes_post_id_idx       ON likes (post_id);
"""
USERS, POSTS = 50_000, 200_000
#: about 160 characters, the length of a usual post in the seed
WORDS = "server database request latency cache index query coffee morning weekend project deploy release bug feature test"

for suffix in ("", "-wal", "-shm"):
    if os.path.exists(path + suffix):
        os.unlink(path + suffix)
db = server.database()
db.executescript(SCHEMA)
db.executescript(f"""
WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM n WHERE i<{USERS})
INSERT INTO users(id,username) SELECT i,'quiet_otter_'||i FROM n;
WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM n WHERE i<{POSTS})
INSERT INTO posts(id,user_id,body,created_at) SELECT i,i*7919%{USERS}+1,substr('{WORDS} {WORDS}',i%40+1,40+i*37%180),
    strftime('%Y-%m-%dT%H:%M:%fZ','2025-01-01',(i*150)||' seconds') FROM n;
WITH RECURSIVE n(i,k) AS (SELECT 1,0 UNION ALL SELECT i+(k+1>=CASE WHEN i%100=0 THEN 80 ELSE i*13%8 END),
    CASE WHEN k+1>=CASE WHEN i%100=0 THEN 80 ELSE i*13%8 END THEN 0 ELSE k+1 END FROM n WHERE i<{POSTS})
INSERT INTO likes(user_id,post_id) SELECT (i*31+k*131)%{USERS}+1,i FROM n;
ANALYZE;
""")
db.execute("PRAGMA wal_checkpoint(TRUNCATE)")

for step in range(400):
    for _ in range(75):
        db.feed()
    for k in range(8):
        db.post(POSTS - (step * 37 + k * 101) % 5000)
    batch = server.Batch(None)
    for k in range(4):
        user = server.User((step * 13 + k) % USERS + 1, "user")
        batch.commands.append(server.NewPost(user, f"training post {step} {k}"))
        batch.commands.append(server.Like(user.uid, POSTS - (step + k * 17) % 300))
    batch.commit(db)
    if step % 100 == 99:
        db.execute("PRAGMA wal_checkpoint(PASSIVE)")
assert b'"posts":[' in db.feed()
db.close()
