#!/usr/bin/env bash
# Runs the load client in its own network. The client reads the memory of its own control group.
set -euo pipefail
read -r record </proc/self/cgroup
mount --bind "/sys/fs/cgroup${record#0::}" /sys/fs/cgroup
export TARGET=10.9.200.1:3000 SOURCE=10.9.0 GOMEMLIMIT=5000MiB
exec taskset -c 1-3 /srv/data/load "$@"
