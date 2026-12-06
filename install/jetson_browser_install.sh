#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m venv .venv
.venv/bin/python -m pip install psutil
.venv/bin/python -m unittest bean.tests.test_browser_agent
echo "BEAN browser workspace qualified against disposable memory."
echo "Stop any existing BEAN Core service before attaching the same database."
echo "Launch: .venv/bin/python -m bean.runtime.browser_agent"
echo "Optional: install official Codex CLI for ARM64 and run codex login."
