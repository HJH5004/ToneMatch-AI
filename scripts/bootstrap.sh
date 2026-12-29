#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON="${PYTHON:-python3.11}"
if [[ ! -x .venv/bin/python ]]; then
    "$PYTHON" -m venv .venv
fi
package=.
if [[ "${1:-}" == "--full" ]]; then package='.[analysis,vst,optimizer,dev]'; fi
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e "$package"
.venv/bin/python -m tonematch doctor
.venv/bin/python -m unittest discover -s tests -v
