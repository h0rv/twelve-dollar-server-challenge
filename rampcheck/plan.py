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


#: which change keeps kernel memory after a connection has closed?
LEAK = ["lab:v5", f"{BEST}+aged", "lab:gc+wait+multi+l2+rings", "lab:gc+wait+pollfirst+noevent+rings", "lab:gc+wait+quickack"]
jobs = [
    {
        "name": f"final {n}", "order": ",".join(["lab:v5@230000", "lab:v5@240000"] + arms((250000, "aged"))),
        "users": 240000, "hold": 300, "target": 99, "profile": 0, "climb": 0, "cap": "1750M", "fresh": 0,
    }
    for n in range(1, 11)
] + [
    {
        "name": f"churn {n}", "order": ",".join(f"{arm}@100000" for arm in (LEAK if n % 2 else LEAK[::-1])),
        "users": 240000, "hold": 200, "target": 0, "profile": 0, "climb": 0, "cap": "1750M", "fresh": 0.3,
    }
    for n in range(1, 3)
]
builds = sorted({"base"} | {arm.split(":")[0] for job in jobs for arm in job["order"].split(",")})
print("builds=" + json.dumps(builds))
print("jobs=" + json.dumps(jobs))
