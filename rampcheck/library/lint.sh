#!/usr/bin/env bash
# Compare the complaints of rustfmt and clippy with and without the working tree's changes.
set -euo pipefail
cargo fmt --version; cargo clippy --version
complaints() {
    cargo fmt --all -- --check | grep -c '^Diff in' >"/tmp/fmt-$1" || :
    touch src/lib.rs
    cargo clippy --locked --message-format short 2>&1 | grep -E '^src/.*(warning|error)' | sed -E 's/:[0-9]+:[0-9]+:/:/' | sort >"/tmp/clippy-$1" || :
}
complaints new
git diff >/tmp/change.patch; git apply -R /tmp/change.patch
complaints old
echo "rustfmt: $(cat /tmp/fmt-old) places before, $(cat /tmp/fmt-new) after"
echo "clippy: $(wc -l </tmp/clippy-old) before, $(wc -l </tmp/clippy-new) after"
diff /tmp/clippy-old /tmp/clippy-new
[[ $(cat /tmp/fmt-new) -le $(cat /tmp/fmt-old) ]]
