"""Print the builds and the jobs of this run for ramp.yml. Each job runs its arms in turn on one machine."""

import json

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


def cost(name, *arms):
    #: the CPU time per request of each arm against the first one, twice on one machine
    return {"kind": "cost", "name": f"cost {name}", "order": ",".join([AGED, *arms, *arms[::-1], AGED])}


def built(words):
    return AGED.replace("lab:", f"lab+{words}:")


pairs = [
    ("v5", ["lab:v5", f"{BEST}+newest"]),
    ("batch", [f"{BEST}+aged256", f"{AGED}+wait2".replace("+wait+", "+")]),
    ("renew", [f"{AGED}+renew32", f"{AGED}+b128"]),
    ("socket", [f"{AGED}+rcvbuf", f"{AGED}+reno"]),
    ("write", [f"{AGED}+window", f"{AGED}+ckpt"]),
    ("sqlite", [f"{AGED}+vfs", f"{AGED}+pcache"]),
    ("build", [built("v3"), built("alloc")]),
    ("train", [built("train2"), f"{AGED}+defer"]),
]
jobs = [cost(f"{name} {n}", *(arms if n == 1 else arms[::-1])) for name, arms in pairs for n in (1, 2)] + [
    churn(f"long {n}", f"{AGED}+renew32@150000", 900, 0.2) for n in (1, 2)
]
builds = sorted({"base"} | {arm.split(":")[0] for job in jobs for arm in job["order"].split(",")})
print("builds=" + json.dumps(builds))
print("jobs=" + json.dumps(jobs))
