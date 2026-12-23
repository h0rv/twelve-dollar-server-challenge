# Ramp check

This branch is a test bench for `submissions/python-goroutines-iouring-v5-h0rv`. It is not a submission.

The workflow in `.github/workflows/ramp.yml` builds the entry once. It then runs the entry through a 60 second ramp and a hold with the user loop of `bench/load.js`, and it counts the ramp in the result as k6 does. Each job runs two versions of the entry in turn. `v5` is the merged entry. `b128` is the same entry with `cqe_budget=128`, so the server sends replies after at most 128 completions from each ring.

The server has one CPU. `burn` is the percentage of that CPU that another program takes, which makes the CPU act slower. The runners are shared machines, so the numbers compare versions and do not predict a score.
