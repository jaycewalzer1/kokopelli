#!/usr/bin/env bash
# Cook + package a server build that has the stage verbs into mac_server/Packaged_stage/, for `tools/stage/serve.sh packaged`.
# NEVER touches mac_server/Packaged/ (queued jobs on 9001 use it; swapping is the owner's call). Same UAT call as
# tools/bodies/package_bodies.sh, with the staged bundle copied to Packaged_stage. Runs under a ram_share hold
# (stage_build, 16 GB). Not needed for filming: `serve.sh editor` runs the uncooked project. A packaged build starts
# faster and needs no editor.
#   tools/stage/package.sh [Development]
set -euo pipefail
K="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ROOT="$K/mac_server"
CONFIG="${1:-Development}"
UE="/Users/Shared/Epic Games/UE_5.8"
LOG="$ROOT/Saved/BuildLogs/package-stage-$(date +%Y%m%d-%H%M%S).log"
mkdir -p "$(dirname "$LOG")"
cd "$K"
.venv/bin/python kokopelli/ops/ram_share.py hold --name stage_build --gb 16 -- \
  "$UE/Engine/Build/BatchFiles/RunUAT.sh" BuildCookRun -project="$ROOT/SimWorld.uproject" -platform=Mac \
  -clientconfig="$CONFIG" -build -cook -stage -pak -unattended -utf8output -nop4 > "$LOG" 2>&1 || { tail -40 "$LOG"; exit 1; }
# Only this script's own output is replaced, and the old one goes to the Trash, not away.
[[ -d "$ROOT/Packaged_stage" ]] && mv "$ROOT/Packaged_stage" ~/.Trash/"Packaged_stage_$(date +%s)"
mkdir -p "$ROOT/Packaged_stage"
ditto "$ROOT/Saved/StagedBuilds/Mac/SimWorld.app" "$ROOT/Packaged_stage/SimWorld.app"
echo "log: $LOG"
echo "archived: $ROOT/Packaged_stage/SimWorld.app ($(du -sh "$ROOT/Packaged_stage/SimWorld.app" | cut -f1))"
