#!/bin/bash
# check6.sh PART, inside Ubuntu 24.04 with the built entry in /srv/entries/clean: `checks` runs the 42 checks at three
# file limits. Any other PART is a list of rounds: kill the server while writers post. After each restart the
# database must pass integrity_check and hold every post the server acknowledged with 201.
set -uo pipefail
PART=$1; SERVER_ENV=""; SLOW_SYNC_MS=300
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq; apt-get install -y -qq --no-install-recommends gcc libc6-dev python3 curl jq openssl procps ca-certificates >/dev/null
id deploy >/dev/null 2>&1 || useradd -m -s /bin/bash deploy
mkdir -p /srv/run; cp /srv/data/tokens.json /tokens.json
D=/srv/entries/clean; SEED=/srv/data/feed.db
cp $SEED /srv/run/feed.db; chown -R deploy:deploy /srv/run $D
cat > /writer.py <<'PY'
import http.client, json, sys, threading, time
lat = {False: [], True: []}
ends = []
T0 = time.time()
tokens = [u["token"] for u in json.load(open("/tokens.json"))[:64]]
TL = time.time() - T0
acked, lock = [], threading.Lock()
def work(k):
    import socket
    s = socket.create_connection(("127.0.0.1", 3000), timeout=5); n = 0; f = s.makefile("rb")
    try:
        while True:
            n += 1
            like = n % 3 == 0
            body = b"" if like else json.dumps({"body": "crash %d %d" % (k, n)}).encode()
            path = "/posts/%d/like" % (n % 500 + 1) if like else "/posts"
            t0 = time.time()
            s.sendall(("POST %s HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer %s\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n" % (path, tokens[k], len(body))).encode() + body)
            status = int(f.readline().split()[1]); size = 0
            while (line := f.readline()) not in (b"\r\n", b""):
                if line.lower().startswith(b"content-length:"): size = int(line.split(b":")[1])
            data = f.read(size)
            lat[like].append((time.time() - t0) * 1000)
            if status == 201 and not like:
                with lock: acked.append(json.loads(data)["post"]["id"])
    except Exception as exc:
        ends.append((round(time.time() - T0, 2), n, repr(exc)[:60]))
ts = [threading.Thread(target=work, args=(k,)) for k in range(64)]
[t.start() for t in ts]; [t.join() for t in ts]
json.dump(acked, open(sys.argv[1], "w"))
print("VERIFY writer ends", sorted(ends)[:2], sorted(ends)[-1:], "token load s", round(TL, 2))
for like in (False, True):
    v = sorted(lat[like])
    if v: print("VERIFY writer %s n=%d p50=%.0fms p90=%.0fms p99=%.0fms max=%.0fms over100ms=%d" % ("like" if like else "post", len(v), v[len(v)//2], v[len(v)*9//10], v[len(v)*99//100], v[-1], sum(1 for x in v if x > 100)))
PY
PY=$D/.venv/bin/python
PRELOAD=""
build_slow() {
  cat > /slow.c <<C
#define _GNU_SOURCE
#include <dlfcn.h>
#include <time.h>
#include <unistd.h>
static void nap(void) { struct timespec t = {$SLOW_SYNC_MS / 1000, ($SLOW_SYNC_MS % 1000) * 1000000L}; nanosleep(&t, 0); }
int fsync(int fd) { static int (*real)(int); if (!real) real = dlsym(RTLD_NEXT, "fsync"); nap(); return real(fd); }
int fdatasync(int fd) { static int (*real)(int); if (!real) real = dlsym(RTLD_NEXT, "fdatasync"); nap(); return real(fd); }
C
  gcc -O2 -shared -fPIC -o /slow.so /slow.c -ldl && chmod 755 /slow.so && PRELOAD="LD_PRELOAD=/slow.so"
  echo "VERIFY slow sync shim: $SLOW_SYNC_MS ms per fsync, preload=[$PRELOAD]"
}
build_slow
start() { runuser -u deploy -- env $SERVER_ENV $PRELOAD JWT_SECRET=twelve-dollar-challenge HOST=127.0.0.1 PORT=3000 SQLITE_PATH=/srv/run/feed.db bash -c "ulimit $LIMIT; exec bash $D/start.sh" >>/srv/run/server.log 2>&1 &
  for _ in $(seq 60); do curl -sf http://127.0.0.1:3000/health >/dev/null && return 0; sleep 0.5; done; return 1; }
SLOW=$PRELOAD; PRELOAD=""
if [ "$PART" = checks ]; then for LIMIT in "-n 65535" "-Sn 1024" "-n 1024"; do
  cp $SEED /srv/run/feed.db; rm -f /srv/run/feed.db-wal /srv/run/feed.db-shm; chown deploy:deploy /srv/run/feed.db
  start || { echo "VERIFY CHECKS limit=[$LIMIT] server did not start"; tail -5 /srv/run/server.log; continue; }
  pid=$(pgrep -f "python -X gil=0 .*server.py" | head -1)
  echo "VERIFY CHECKS limit=[$LIMIT] $(awk '/open files/{print "soft="$4,"hard="$5}' /proc/$pid/limits) $(bash /srv/test/test.sh http://127.0.0.1:3000 2>&1 | grep -E 'FAIL|^passed=' | tr '\n' ' ')"
  kill -TERM $pid; while kill -0 $pid 2>/dev/null; do sleep 0.2; done
done; PART=""; fi
LIMIT="-n 65535"
r=0
for RUN_S in $PART; do
  r=$((r + 1))
  case $RUN_S in often*)
    # The WAL starts over every few hundred writes instead of every 256 MB, so that kills land in that step.
    sed -i 's/^RESTART_FRAMES = 65536$/RESTART_FRAMES = 512/; s/^CHECKPOINT_WRITES = 8192$/CHECKPOINT_WRITES = 256/' $D/server.py
    [ "$(grep -cE '^(RESTART_FRAMES = 512|CHECKPOINT_WRITES = 256)$' $D/server.py)" = 2 ] || { echo "VERIFY round $r settings not changed"; exit 1; }
    if [ $RUN_S = often ]; then PRELOAD=""
    else SLOW_SYNC_MS=20; build_slow; PRELOAD=$SLOW; fi
    echo "VERIFY restarts often, preload=[$PRELOAD]"; RUN_S=2.3;;
  esac
  if [ $RUN_S = slow ]; then PRELOAD=$SLOW; RUN_S=35; echo "VERIFY slow round, $SLOW_SYNC_MS ms added to every flush"; fi
  start || { echo "VERIFY round $r server did not start"; tail -5 /srv/run/server.log; break; }
  pid=$(pgrep -f "python -X gil=0 .*server.py" | head -1)
  python3 - <<'PY'
import http.client, json, time
tok = json.load(open("/tokens.json"))[100]["token"]
c = http.client.HTTPConnection("127.0.0.1", 3000); t0 = time.time()
for i in range(10):
    c.request("POST", "/posts", json.dumps({"body": "split %d" % i}), {"Authorization": "Bearer " + tok}); r = c.getresponse(); r.read()
print("VERIFY split head and body: %.1f ms per request, last status %d" % ((time.time() - t0) * 100, r.status))
PY
  python3 /writer.py /srv/run/acked-$r.json & w=$!
  sleep $RUN_S; wal=$(stat -c %s /srv/run/feed.db-wal 2>/dev/null); kill -9 $pid; wait $w
  seq=$(od -An -tu1 -j12 -N4 /srv/run/feed.db-wal | awk '{print $1*16777216+$2*65536+$3*256+$4}')
  sleep 1
  python3 - "$r" "$wal" "$seq" <<'PY'
import json, sqlite3, sys
r, wal, seq = sys.argv[1:]
acked = json.load(open(f"/srv/run/acked-{r}.json"))
db = sqlite3.connect("/srv/run/feed.db")
ok = db.execute("PRAGMA integrity_check").fetchone()[0]
have = {i for (i,) in db.execute("SELECT id FROM posts WHERE id >= ?", (min(acked, default=0),))}
lost = [i for i in acked if i not in have]
print(f"VERIFY CRASH round={r} wal_bytes_at_kill={wal} wal_restarts={seq} acknowledged={len(acked)} lost={len(lost)} integrity={ok}")
PY
done
PRELOAD=""
LIMIT='-n 65535'; start && echo "VERIFY final restart healthy, feed bytes=$(curl -s http://127.0.0.1:3000/feed | wc -c)"
grep -c "Traceback" /srv/run/server.log | sed 's/^/VERIFY tracebacks=/'; grep -a "Traceback" -A6 /srv/run/server.log | head -14 | sed 's/^/VERIFY log /'
echo "VERIFY end"
