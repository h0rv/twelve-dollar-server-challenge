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


#: (CPU busy in percent, machines, arms)
GROUPS = [
    (92, 9, arms((280000, "newest aged aged256"), (290000, "newest aged aged256"), (300000, "aged aged256"))),
    (97, 6, arms((260000, "newest aged"), (270000, "newest aged aged256"), (280000, "newest aged aged256"))),
]

jobs = [
    {
        "name": f"fixed target {target} {n}",
        "order": ",".join(order if n % 2 else order[::-1]),
        "users": 240000, "hold": 120, "target": target, "profile": 0, "climb": 0, "cap": "1750M",
    }
    for target, machines, order in GROUPS
    for n in range(1, machines + 1)
]
builds = sorted({"base"} | {arm.split(":")[0] for job in jobs for arm in job["order"].split(",")})
print("builds=" + json.dumps(builds))
print("jobs=" + json.dumps(jobs))
