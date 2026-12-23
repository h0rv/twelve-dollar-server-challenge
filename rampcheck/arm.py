"""Write the entry's server.py with the changes that an arm names. `v5` changes nothing, and `+` joins changes."""

import sys
from pathlib import Path

from python_words import PYTHON_WORDS

CHANGES = {
    "gc": [
        ("import binascii\n", "import binascii\nimport gc\n"),
        ("        await go.serve_http(\n", "        gc.freeze()\n        gc.disable()\n        await go.serve_http(\n"),
    ],
    "wait": [("WAIT_COMPLETIONS = 128\nWAIT_TIME = 0.002\n", "WAIT_COMPLETIONS = 256\nWAIT_TIME = 0.004\n")],
    "wait2": [("WAIT_COMPLETIONS = 128\nWAIT_TIME = 0.002\n", "WAIT_COMPLETIONS = 512\nWAIT_TIME = 0.008\n")],
    "window": [("WRITE_WINDOW = 0.020\n", "WRITE_WINDOW = 0.040\n")],
    "ckpt": [("CHECKPOINT_WRITES = 8192\n", "CHECKPOINT_WRITES = 32768\n")],
    #: how the WAL is copied: never (to see what copying costs), and with commits pausing for it earlier or later
    "ckptnever": [("CHECKPOINT_WRITES = 8192\n", "CHECKPOINT_WRITES = 1 << 40\n")],
    "restart16k": [("RESTART_FRAMES = 65536\n", "RESTART_FRAMES = 16384\n")],
    "restart256k": [("RESTART_FRAMES = 65536\n", "RESTART_FRAMES = 262144\n")],
    "lazy": [("            wait_max=WAIT_TIME,\n", "            wait_max=WAIT_TIME,\n            lazy_rings=True,\n")],
    "l2": [("            listeners=8,\n", "            listeners=2,\n")],
    "l1": [("            listeners=8,\n", "            listeners=1,\n")],
    "vfs": [('os.environ["SQLITE_PATH"], "unix-excl")', 'os.environ["SQLITE_PATH"], "wal-batch")')],
    "rings": [("            wait_max=WAIT_TIME,\n", "            wait_max=WAIT_TIME,\n            open_rings=True,\n")],
    #: the environment that run.sh sets turns these on, and the ones after thp need the lab build
    **dict.fromkeys(["thp", "multi", "renew", "renew32", "noevent", "pollfirst", "newest", "newest512", "aged", "aged256", "oldest", "quickack", "defer", "rcvbuf", "reno", "pcache", "buf1k", "buf512", "flush32", "flush8", "prefetch", "hugetext", "plaincall", "count", "late", "classcall", "nativehttp", "ontime", "ontime300", "quiet", "btrekey", "bthold", "btnolast", "btcopy", "btdirect", "bttail", "btwalk", "btpin", "btfetch"], []),
    "b128": [("            wait_max=WAIT_TIME,\n", "            wait_max=WAIT_TIME,\n            cqe_budget=128,\n")],
}

CHANGES |= PYTHON_WORDS
#: btreedb writes the status line, the headers and the row into one bytes object, which is then sent as it is
CHANGES["btframe"] = [
    ("                    return OK, self.db.feed()\n", '                    return b"", self.db.feed(OK)\n'),
    ("                        row = self.db.post(post)\n", "                        row = self.db.post(post, OK)\n"),
    ("                        return (OK, row) if row else error(", '                        return (b"", row) if row else error('),
]
#: cost.sh and run.sh turn these on, in a gil build
CHANGES |= {"jit": [], "mimalloc": []}
arm, source, target = sys.argv[1:]
text = Path(source).read_text()
names = [] if arm == "v5" else ["gc", "wait", "window", "ckpt"] if arm == "all" else arm.split("+")
for name in names:
    for old, new in CHANGES[name]:
        if text.count(old) != 1:
            raise SystemExit(f"{name}: expected one place to change, found {text.count(old)}")
        text = text.replace(old, new)
Path(target).write_text(text)
