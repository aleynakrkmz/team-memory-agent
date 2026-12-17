#!/usr/bin/env bash
# Bootstrap a fresh machine for the Team Memory project and Live Mode.
# Runtime packages come from pyproject.toml / uv.lock, or from requirements.txt
# when uv is not installed. faster-whisper, kokoro, and soundfile stay optional.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

WITH_AUDIO=0
WITH_DEV=0
PULL_MODEL=0

usage() {
  cat <<'EOF'
Usage: ./init_env.sh [--with-audio] [--with-dev] [--pull-model]

  --with-audio   Install optional speech packages (requirements-audio.txt).
                 Versions are pinned: av==15.1.0, faster-whisper==1.2.1, kokoro==0.9.4.
  --with-dev     Install pytest and httpx (requirements-dev.txt).
  --pull-model   Ask Ollama to pull qwen3:8b. Skipped with a message if
                 Ollama is missing or not running.

Creates .venv, copies .env.example to .env when .env does not already exist,
and prints how to start Live Mode. An existing .env is never overwritten.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --with-audio) WITH_AUDIO=1 ;;
    --with-dev) WITH_DEV=1 ;;
    --pull-model) PULL_MODEL=1 ;;
    -h|--help) usage; exit 0 ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
  shift
done

python_is_312() {
  "$1" -c 'import sys; raise SystemExit(0 if (3, 12) <= sys.version_info < (3, 13) else 1)'
}

find_python() {
  local candidate version
  local too_new="" too_old=""
  for candidate in python3.12 python3; do
    if ! command -v "$candidate" >/dev/null 2>&1; then
      continue
    fi
    version="$("$candidate" -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])')"
    if python_is_312 "$candidate"; then
      echo "$candidate"
      return 0
    fi
    if "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 13) else 1)'; then
      too_new="$candidate $version"
    else
      too_old="$candidate $version"
    fi
  done
  if [[ -n "$too_new" ]]; then
    echo "Python 3.12 is required (this project does not support 3.13 or newer). Found ${too_new}." >&2
  elif [[ -n "$too_old" ]]; then
    echo "Python 3.12 is required. Found ${too_old}, which is too old." >&2
  else
    echo "Python 3.12 is required and was not found on PATH." >&2
  fi
  echo "Install Python 3.12, or install uv (https://docs.astral.sh/uv/) and re-run ./init_env.sh." >&2
  return 1
}

venv_python() {
  if [[ -x .venv/bin/python ]]; then
    echo ".venv/bin/python"
  elif [[ -x .venv/Scripts/python.exe ]]; then
    echo ".venv/Scripts/python.exe"
  else
    echo "The virtual environment has no Python interpreter." >&2
    return 1
  fi
}

activate_hint() {
  if [[ -d .venv/bin ]]; then
    echo "  source .venv/bin/activate"
  else
    echo "  source .venv/Scripts/activate"
  fi
}

install_audio() {
  local py="$1"
  echo "Installing optional audio packages from requirements-audio.txt."
  echo "These are not required for the server or the tests."
  echo "Pinned: av==15.1.0 (faster-whisper 1.2.1 fails with PyAV 16+), faster-whisper==1.2.1, kokoro==0.9.4."
  if command -v uv >/dev/null 2>&1; then
    # --python: install into this project's environment even when uv is set to use the system Python
    # (Colab sets that, and a plain "uv pip install" then misses .venv).
    uv pip install --python "$py" -r requirements-audio.txt
  else
    "$py" -m pip install -r requirements-audio.txt
  fi
}

check_ollama() {
  if ! command -v ollama >/dev/null 2>&1; then
    echo "Ollama is not installed. B1 runs with no model."
    echo "Agent and B2 need Ollama and qwen3:8b: https://ollama.com/download"
    echo "After installing, start it and run: ollama pull qwen3:8b"
    if [[ "$PULL_MODEL" -eq 1 ]]; then
      echo "Skipped --pull-model because the ollama command was not found."
    fi
    return 0
  fi
  local listing
  if ! listing="$(ollama list 2>&1)"; then
    echo "Ollama is installed but not running yet."
    echo "Start it with: ollama serve"
    echo "Then pull the model with: ollama pull qwen3:8b"
    if [[ "$PULL_MODEL" -eq 1 ]]; then
      echo "Skipped --pull-model because Ollama is not responding."
    fi
    return 0
  fi
  if grep -q 'qwen3:8b' <<<"$listing"; then
    echo "Ollama is installed and qwen3:8b is available."
    return 0
  fi
  echo "Ollama is installed. qwen3:8b is not pulled yet. B1 does not need it."
  if [[ "$PULL_MODEL" -eq 1 ]]; then
    echo "Pulling qwen3:8b..."
    if ! ollama pull qwen3:8b; then
      echo "Could not pull qwen3:8b. When Ollama is running, retry: ollama pull qwen3:8b"
    fi
  else
    echo "For Agent and B2, run: ollama pull qwen3:8b"
    echo "Or re-run setup with: ./init_env.sh --pull-model"
  fi
}

echo "Team Memory setup in ${ROOT}"

if command -v uv >/dev/null 2>&1; then
  echo "Using uv ($(uv --version))."
  if [[ "$WITH_DEV" -eq 1 ]]; then
    uv sync --python 3.12
  else
    uv sync --python 3.12 --no-dev
  fi
else
  echo "uv is not installed. Falling back to python3 -m venv and pip."
  PY_BOOT="$(find_python)"
  echo "Using $($PY_BOOT -V) at $(command -v "$PY_BOOT")."
  if ! "$PY_BOOT" -m venv .venv; then
    echo "Could not create .venv. On Debian/Ubuntu install the venv package, for example:" >&2
    echo "  sudo apt install python3.12-venv" >&2
    echo "Or install uv (https://docs.astral.sh/uv/) and re-run ./init_env.sh." >&2
    exit 1
  fi
  VENV_PY="$(venv_python)"
  "$VENV_PY" -m pip install --upgrade pip
  "$VENV_PY" -m pip install -r requirements.txt
  if [[ "$WITH_DEV" -eq 1 ]]; then
    "$VENV_PY" -m pip install -r requirements-dev.txt
  fi
fi

PY="$(venv_python)"

if [[ "$WITH_AUDIO" -eq 1 ]]; then
  install_audio "$PY"
fi

if [[ ! -e .env ]]; then
  cp .env.example .env
  echo "Created .env from .env.example. Edit it if you use a model other than qwen3:8b."
else
  echo "Keeping the existing .env (not overwritten)."
fi

check_ollama

echo "Checking imports and python -m app.web --help..."
"$PY" -c 'import dotenv, fastapi, multipart, ollama, pydantic, rank_bm25, uvicorn'
if [[ "$WITH_AUDIO" -eq 1 ]]; then
  "$PY" -c 'import faster_whisper, soundfile'
fi
"$PY" -m app.web --help >/dev/null
echo "Sanity check passed."

cat <<EOF

Activate the environment:
$(activate_hint)

Launch Live Mode:
  python -m app.web --db data/live/memory.sqlite --port 8000

Then open http://127.0.0.1:8000 and choose Live Mode.
Replay Mode does not need the server: open gui/index.html.
EOF
