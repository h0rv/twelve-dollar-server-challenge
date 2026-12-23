"""Print the builds and the jobs of this run for ramp.yml. Each job runs its arms in turn on one machine."""

import json

#: with the CPU this busy at 240,000 users, v5 fails near 240,000 on most machines, as it did on the box
AS_ON_THE_BOX = 92
NET = "quickack+multi+l2+pollfirst+noevent+rings"
SQL = "vfs+pcache"
GROUPS = {
    "steps": ["lab:v5", "lab:gc", "lab:gc+wait", f"lab:gc+wait+{NET}"],
    "order": ["lab:v5", f"lab:gc+wait+{NET}", f"lab:gc+wait+{NET}+newest", f"lab:gc+wait+{NET}+oldest"],
    "whole": ["lab:v5", f"lab:gc+{NET}", f"lab:gc+wait+{NET}+thp", f"lab+train2:gc+wait+{NET}+{SQL}+thp+newest"],
}
MACHINES = 4

jobs = [
    {
        "name": f"climb {name} {n}",
        "order": ",".join(arms + arms[::-1] + arms),
        "users": 240000, "hold": 60, "target": AS_ON_THE_BOX, "profile": 0, "climb": 340000,
    }
    for name, arms in GROUPS.items()
    for n in range(1, MACHINES + 1)
]
builds = sorted({"base"} | {arm.split(":")[0] for job in jobs for arm in job["order"].split(",")})
print("builds=" + json.dumps(builds))
print("jobs=" + json.dumps(jobs))
