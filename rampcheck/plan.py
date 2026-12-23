"""Print the builds and the jobs of this run for ramp.yml. Each job runs its arms in turn on one machine."""

import hashlib
import json
from pathlib import Path

#: with the CPU this busy at 240,000 users, v5 fails near 240,000 on most machines, as it did on the box
AS_ON_THE_BOX = 92
NET = "quickack+multi+l2+pollfirst+noevent+rings"
FULL = f"gc+wait+{NET}"
BEST = f"lab:{FULL}+thp"
#: The official shape at fixed users: a 60 s ramp and a 120 s hold, scored as a whole. A climb cannot judge the order of answers,
#  because it stops at the first slow seconds, which the official score forgives when few requests are slow.
ALL = f"lab+train2:{FULL}+thp+vfs"
WIDE = f"lab+train2:gc+wait2+{NET}+thp+vfs"
def arms(*runs):
    return [f"{BEST}+{order}@{users}" for users, orders in runs for order in orders.split()]


FIXED = f"{BEST}+aged+renew"


def churn(name, order, hold, fresh):
    #: users that end their connections, a share `fresh` of all requests
    return {
        "name": name, "order": order, "users": 240000, "hold": hold, "target": 0, "profile": 0, "climb": 0,
        "cap": "1750M", "fresh": fresh,
    }


AGED = f"{BEST}+aged"


def cost(name, *arms, base=None, shape="quick"):
    #: the CPU time per request of each arm against the first one, twice on one machine
    return {"kind": "cost", "name": f"cost {name}", "shape": shape, "order": ",".join([base or AGED, *arms, *arms[::-1], base or AGED])}


def built(words):
    return AGED.replace("lab:", f"lab+{words}:")


def machines(count, name, *arms, base=None, shape="quick"):
    #: every other machine runs the arms in the opposite order
    return [cost(f"{name} {n + 1}", *(arms if n % 2 == 0 else arms[::-1]), base=base, shape=shape) for n in range(count)]


#: every candidate in one build, so that arms differ only in their switches
ALL = built("btree+later+kernel+kernel2")
PYTHON = "python+later"
READS = "btpin+bttail+btcopy+btdirect+btrekey"
CODE = "hugetext+plaincall+prefetch"
#: the full shape showed the same gap between v5 and the new version on every machine, in the ramp and in the hold
TOGETHER = f"{ALL}+{PYTHON}+{READS}+{CODE}"
#: without the poll before a receive, and with accepts only for connections that wait
LEAN = f"{built('btree+later+kernel+kernel2+kernel3')}+count+{PYTHON}+{READS}".replace("+pollfirst", "")
V5 = LEAN.split(":")[0] + ":v5"
#: the ring answers whole HTTP requests with one call into Python. `off` is the same build without the switch.
OFF = LEAN.replace("+kernel3:", "+kernel3+kernel4+native:")
NATIVE = f"{OFF}+nativehttp"
DIRECT = NATIVE.replace("+native:", "+kernel5+native+closing:")
#: the same server on other builds of CPython 3.15.3. The ones with the GIL only measure what free threading costs.
PYV3, OWN, GIL = (DIRECT.replace("+closing:", f"+closing+{words}:") for words in ("pyv3", "own+bolt", "gil"))
#: who is answered first when the server is behind: newest first as before, in order, or in order with overdue requests last
AGED6 = DIRECT.replace("+kernel5+", "+kernel5+order+") + "+prefetch"
ONTIME, INORDER = AGED6.replace("+aged+", "+ontime+"), AGED6.replace("+aged+", "+")
RULES = [f"{AGED6}@300000", f"{ONTIME}@300000", f"{INORDER}@300000", f"{ONTIME}@310000"]
#: sends that leave no completion, and replies that btreedb writes together with their HTTP head
QUIET = ONTIME.replace("+order+", "+order+quiet+frame+") + "+quiet"
#: the official probe: a 60 s ramp and a 120 s hold. The official v5 passed it at 230,000 and failed it at 240,000.
ONECALL = f"{DIRECT}+prefetch"
#: the slow replies come at the end of the ramp, while the WAL still grows, so these copy it at other times
WAL = [f"{ONECALL}{word}@290000" for word in ("", "+ckpt", "+ckptnever", "+restart16k", "+restart256k")]
#: the finished v6 against the build with switches that it comes from, and v5 just above what the box accepts
CLEAN = "clean:thp"
V6 = [f"{CLEAN}@270000", f"{CLEAN}@280000", f"{CLEAN}@290000", f"{ONECALL}@280000", "base:v5@240000"]


def probe(name, order):
    return {"name": name, "order": ",".join(order), "users": 240000, "hold": 120, "target": 99, "profile": 0, "climb": 0, "cap": "1750M", "fresh": 0}


jobs = [probe(f"v6 {n + 1}", V6[n % 5 :] + V6[: n % 5]) for n in range(15)]
#: connections that end and come back, and far more users than the server can answer
jobs += [churn(f"churn {n + 1}", f"{CLEAN}@100000", 200, 0.3) for n in range(2)]
jobs += [probe(f"overload {n + 1}", [f"{CLEAN}@330000", f"{CLEAN}@200000"]) for n in range(2)]
HERE = Path(__file__).parent
ENTRY = HERE.parent / "submissions/python-goroutines-iouring-v5-h0rv"
#: the files that each word of a build's name uses, so that a build is made again only when one of them changes
USES = {
    "base": [], "v3": [], "alloc": [], "sym": [], "train": ["pgo_seed.py"], "train2": ["pgo_like.py"],
    "lab": ["patches/rings.patch", "patches/lab.patch", "patches/rings.goroutines.patch", "patches/wal_vfs.h"],
    "btree": ["patches/btree.entry.patch"],
    "clean": ["library/v6.entry.patch", "library/v6.tonio.patch", "library/v6.goroutines.patch"],
    "later": ["patches/later.goroutines.patch"], "layout": ["patches/layout.goroutines.patch"],
    "frame": ["patches/frame.entry.patch"], "native": ["patches/native.goroutines.patch"], "closing": ["patches/closing.goroutines.patch"],
}

USES |= {
    "gil": ["patches/gil.tonio.patch", "patches/gil.goroutines.patch"], "pyv3": [], "bolt": [],
    "own": ["cpython.sh", "pgo_python.py", "arm.py", "python_words.py", "../schema.sql"],
}


def key(build):
    files = [HERE / "build.sh", *sorted(path for path in ENTRY.rglob("*") if path.is_file())]
    files += [HERE / name for word in build.split("+") for name in USES.get(word, [f"patches/{word}.patch"])]
    return hashlib.sha256(b"".join(hashlib.sha256(path.read_bytes()).digest() for path in files)).hexdigest()[:20]


names = {arm.split(":")[0] for job in jobs for arm in job["order"].split(",")}
if any(job.get("kind") != "cost" for job in jobs):
    names.add("base")  # run.sh measures the machine with it
builds = [{"name": name, "key": key(name)} for name in sorted(names)]
print("builds=" + json.dumps(builds))
print("jobs=" + json.dumps(jobs))
