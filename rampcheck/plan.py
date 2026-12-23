"""Print the builds and the jobs of this run for ramp.yml. Each job compares one arm with base:v5 on one machine."""

import json

ARMS = ["v3:v5", "defer:v5", "alloc:v5", "train:v5", "base:lazy", "base:thp", "base:l2"]
TARGETS = [0, 92]
PROFILE = ["sym:v5"]

jobs = [
    {"name": f"{arm} {target}", "order": f"base:v5,{arm},{arm},base:v5", "users": 240000, "hold": 60, "target": target, "profile": 0}
    for arm in ARMS
    for target in TARGETS
] + [{"name": f"profile {arm}", "order": f"{arm},{arm}", "users": 240000, "hold": 60, "target": 0, "profile": 1} for arm in PROFILE]
builds = sorted({"base"} | {arm.split(":")[0] for arm in ARMS + PROFILE})
print("builds=" + json.dumps(builds))
print("jobs=" + json.dumps(jobs))
