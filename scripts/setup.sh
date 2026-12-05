#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")/.."
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[api,dev,rl,monitor,browser]'
python -m agentforge doctor
