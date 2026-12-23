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


#: without the renewal, with two intervals, and with the oldest requests answered first as the published library does
KINDS = [f"{BEST}+aged", f"{BEST}+aged+renew", f"{BEST}+aged+renew32", f"{BEST}+renew"]
jobs = [
    churn(f"churn {n + 1}", ",".join(f"{arm}@100000" for arm in KINDS[n:] + KINDS[:n]), 120, 0.3) for n in range(4)
]
builds = sorted({"base"} | {arm.split(":")[0] for job in jobs for arm in job["order"].split(",")})
print("builds=" + json.dumps(builds))
print("jobs=" + json.dumps(jobs))
