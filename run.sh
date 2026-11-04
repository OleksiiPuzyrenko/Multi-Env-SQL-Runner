#!/bin/sh
# Messi on macOS and Linux: the .venv next to the app when there is one, else python3.
cd "$(dirname "$0")"
if [ -x .venv/bin/python ]; then PY=.venv/bin/python; else PY=python3; fi
exec "$PY" multi_env_sql_runner.py
