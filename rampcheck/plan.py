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


KEEP_GC = BEST.replace("gc+", "")
jobs = [
    #: the official final: a 60 s ramp and a 5 minute hold, at the load where v5 is close to failing at 240,000
    {
        "name": f"final {n}", "order": ",".join(arms((250000, "aged"), (260000, "aged"), (270000, "aged"))),
        "users": 240000, "hold": 300, "target": 99, "profile": 0, "climb": 0, "cap": "1750M", "fresh": 0,
    }
    for n in range(1, 11)
] + [
    #: does memory grow without the garbage collector while every fifth request ends its connection?
    {
        "name": f"churn {n}", "order": f"{BEST}+aged@150000,{KEEP_GC}+aged@150000",
        "users": 240000, "hold": 900, "target": 0, "profile": 0, "climb": 0, "cap": "1750M", "fresh": 0.2,
    }
    for n in range(1, 3)
]
builds = sorted({"base"} | {arm.split(":")[0] for job in jobs for arm in job["order"].split(",")})
print("builds=" + json.dumps(builds))
print("jobs=" + json.dumps(jobs))
