"""Write the entry's server.py with the changes that an arm names. `v5` changes nothing, and `+` joins changes."""

import sys
from pathlib import Path

CHANGES = {
    "gc": [
        ("import binascii\n", "import binascii\nimport gc\n"),
        ("        await go.serve_http(\n", "        gc.freeze()\n        gc.disable()\n        await go.serve_http(\n"),
    ],
    "wait": [("WAIT_COMPLETIONS = 128\nWAIT_TIME = 0.002\n", "WAIT_COMPLETIONS = 256\nWAIT_TIME = 0.004\n")],
    "wait2": [("WAIT_COMPLETIONS = 128\nWAIT_TIME = 0.002\n", "WAIT_COMPLETIONS = 512\nWAIT_TIME = 0.008\n")],
    "window": [("WRITE_WINDOW = 0.020\n", "WRITE_WINDOW = 0.040\n")],
    "ckpt": [("CHECKPOINT_WRITES = 8192\n", "CHECKPOINT_WRITES = 32768\n")],
    "lazy": [("            wait_max=WAIT_TIME,\n", "            wait_max=WAIT_TIME,\n            lazy_rings=True,\n")],
    "l2": [("            listeners=8,\n", "            listeners=2,\n")],
    #: run.sh sets the environment for this one
    "thp": [],
    "b128": [("            wait_max=WAIT_TIME,\n", "            wait_max=WAIT_TIME,\n            cqe_budget=128,\n")],
}

arm, source, target = sys.argv[1:]
text = Path(source).read_text()
names = [] if arm == "v5" else ["gc", "wait", "window", "ckpt"] if arm == "all" else arm.split("+")
for name in names:
    for old, new in CHANGES[name]:
        if text.count(old) != 1:
            raise SystemExit(f"{name}: expected one place to change, found {text.count(old)}")
        text = text.replace(old, new)
Path(target).write_text(text)
