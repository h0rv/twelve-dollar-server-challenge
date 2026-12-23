"""Print the builds and the jobs of this run for ramp.yml. Each job runs its arms in turn on one machine."""

import json

#: with the CPU this busy at 240,000 users, v5 does what it did on the box: it holds 230,000 and fails 240,000
AS_ON_THE_BOX = 92
LADDER = "base:v5@230000,base:v5@240000,base:gc+wait@240000,base:gc+wait@250000,base:gc+wait@260000,base:gc+wait@270000"
PAIRS = [("base:gc+wait", "base:gc+wait2"), ("base:gc", "base:gc+wait")]

jobs = [{"name": f"ladder {n}", "order": LADDER, "users": 240000, "hold": 60, "target": AS_ON_THE_BOX, "profile": 0} for n in range(1, 6)]
jobs += [
    {"name": f"{b} against {a} {target}", "order": f"{a},{b},{b},{a}", "users": 240000, "hold": 60, "target": target, "profile": 0}
    for a, b in PAIRS
    for target in (0, AS_ON_THE_BOX)
]
builds = sorted({"base"} | {arm.split(":")[0] for job in jobs for arm in job["order"].split(",")})
print("builds=" + json.dumps(builds))
print("jobs=" + json.dumps(jobs))
