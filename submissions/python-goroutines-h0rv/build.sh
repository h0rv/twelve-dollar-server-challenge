#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export PATH="/opt/python-goroutines-h0rv/bin:$PATH"
export UV_PYTHON_INSTALL_DIR="$PWD/.python"
uv venv --clear --managed-python --python 3.15.3t .venv
export UV_PYTHON="$PWD/.venv/bin/python"
export UV_BUILD_CONSTRAINT="$PWD/.venv/build-constraints.txt"
printf '%s\n' 'maturin==1.16.0' 'uv_build==0.13.0' > "$UV_BUILD_CONSTRAINT"

# Build TonIO from the revision required by goroutines. Use its Cargo.lock.
export CARGO_BUILD_JOBS=1
uv pip install --config-setting maturin.build-args=--locked \
    'tonio @ git+https://github.com/h0rv/tonio.git@82574fc4180d9234ffb8a9c453b60418c14dd6f4'
uv pip install --no-deps \
    'goroutines @ git+https://github.com/h0rv/python-goroutines.git@35b5fcb9ca9bd9980c4a75025d011652104bcef5'
"$UV_PYTHON" -X gil=0 -c 'import goroutines, sqlite3, sys; assert not sys._is_gil_enabled(); assert goroutines.Batcher and goroutines.Connection.park; print(sys.version, sqlite3.sqlite_version)'
