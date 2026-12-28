#!/usr/bin/env bash
# bambu-easy first-time setup for macOS and Linux. Creates a virtual environment,
# installs the package from this folder and starts the setup wizard.
# On Windows run:  py -m venv .venv  then  .venv\Scripts\activate  then  pip install -e .  then  bambu-easy --setup

set -euo pipefail
cd "$(dirname "$0")"

PY=${PYTHON:-python3}

if ! command -v "$PY" >/dev/null; then
  echo "python3 was not found. Install Python 3.10 or newer from https://www.python.org/downloads/"
  exit 1
fi

if ! "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
  echo "Python 3.10 or newer is required. Found: $("$PY" --version)"
  exit 1
fi

if [ ! -d ".venv" ]; then
  echo "Creating virtual environment in .venv"
  "$PY" -m venv .venv
fi

# shellcheck disable=SC1091
source .venv/bin/activate

echo "Installing bambu-easy"
pip install --quiet --upgrade pip
pip install --quiet -e .

echo
echo "Starting the setup wizard"
echo
bambu-easy --setup

echo
echo "Next time, activate the environment before using it:  source $(pwd)/.venv/bin/activate"
