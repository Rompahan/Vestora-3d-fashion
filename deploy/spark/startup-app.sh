#!/bin/sh
set -eu
cd "$(dirname "$0")"
export PYTHONHOME="$PWD/python" PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1
export LD_LIBRARY_PATH="$PWD/python/lib:$PWD/libs"
export VESTORA_DATA_DIR="${VESTORA_DATA_DIR:-$HOME/.vestora-data}"
export VESTORA_FRONTEND_DIR="$PWD/dist" VESTORA_CORS_ORIGINS=""
export BLENDER_USER_RESOURCES="$PWD/profile" BLENDER_USER_CONFIG="$PWD/profile/config"
export BLENDER_EXECUTABLE="$PWD/blender-run"
export VESTORA_BLENDER_THREADS=1 VESTORA_MAX_JOBS=2 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
exec ./python/bin/python -m uvicorn preview:app --host 0.0.0.0 --port "${PORT:-8000}" --workers 1
