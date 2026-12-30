#!/usr/bin/env bash
# Installs PySSARV as docs/car.md says, then runs all tests.
set -euo pipefail

if [ "$(id -u)" = 0 ]; then # a container, which has nothing yet
    apt-get update -q
    apt-get install -qy curl ca-certificates iproute2
fi
curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
uv venv --python 3.13
uv pip install -e ".[fast,dev]"
.venv/bin/pyssarv info --backend numba
.venv/bin/python -m pytest
