#!/usr/bin/env bash
# Start (or stop) the staged-scene SimWorld server on port 9005, minimized, RAM-claimed as stage_9005, with the city
# built. Never 9001/9003/9004 and never Packaged/: the stage verbs (Hold, AimAt, UseHeld, Fall; mac_server/docs/STAGE.md)
# only exist in a build made after 2026-11-12, and the packaged server on 9001 is older.
#   tools/stage/serve.sh editor|packaged    -> waits for the port, builds the city, prints the pid
#   tools/stage/serve.sh stop
# editor = UnrealEditor -game on the uncooked project (needs `mac_server/scripts/build.sh editor`);
# packaged = mac_server/Packaged_stage/ (made by tools/stage/package.sh).
set -uo pipefail
K="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PORT=9005
MODE="${1:-editor}"; shift || true
OUT="$K/out/stage/server"
PIDF="$OUT/server.pid"
mkdir -p "$OUT"
if [[ "$MODE" == stop ]]; then
  [[ -f "$PIDF" ]] && { P=$(cat "$PIDF"); kill "$P" 2>/dev/null; sleep 4; kill -9 "$P" 2>/dev/null; pkill -f "CrashReport.*pid-$P" 2>/dev/null; rm -f "$PIDF"; }
  exit 0
fi
if lsof -nP -iTCP:$PORT -sTCP:LISTEN >/dev/null 2>&1; then echo "port $PORT busy" >&2; exit 1; fi

# Bodies.json shows the detailed body only to people in frame and big enough, three at most, and the cheap far body
# (no hair) to everyone else; the swap is a 0.4 s fade. A scene has a handful of people a few metres away, and one
# who walks into frame would fade from bald to haired as the film starts on them. The scene server gets its own copy
# where everyone always wears the detailed body (a threshold below zero is met even out of frame), up to eight people.
# STAGE_BODIES_FROM=<file> starts from another catalogue than the server's own (to try bodies before they go in it).
BODIES="$OUT/Bodies.json"
python3 - "${STAGE_BODIES_FROM:-$K/mac_server/Config/Bodies.json}" "$BODIES" <<'EOF'
import json, sys
bodies = json.load(open(sys.argv[1]))
bodies["max_near"], bodies["near_px"], bodies["far_px"] = 8, -1, -1
json.dump(bodies, open(sys.argv[2], "w"), indent=1)
EOF

UE="/Users/Shared/Epic Games/UE_5.8"
LOG="$OUT/server_$MODE.log"
ARGS=(-windowed -ResX=1280 -ResY=720 -cvport=$PORT -log -ABSLOG="$LOG" -nosplash -swminimized -nomouse "-bodies=$BODIES"
      "-ini:Engine:[SystemSettings]:r.SceneCulling.Async.Update=0" "$@")
if [[ "$MODE" == packaged ]]; then
  "$K/mac_server/Packaged_stage/SimWorld.app/Contents/MacOS/SimWorld" "${ARGS[@]}" > "${LOG%.log}.stdout" 2>&1 &
else
  "$UE/Engine/Binaries/Mac/UnrealEditor.app/Contents/MacOS/UnrealEditor" "$K/mac_server/SimWorld.uproject" -game "${ARGS[@]}" > "${LOG%.log}.stdout" 2>&1 &
fi
PID=$!
echo $PID > "$PIDF"
(cd "$K" && .venv/bin/python kokopelli/ops/ram_share.py claim --name stage_9005 --gb 10 --pid $PID >/dev/null)
for _ in $(seq 1 200); do lsof -nP -iTCP:$PORT -sTCP:LISTEN >/dev/null 2>&1 && break; kill -0 $PID 2>/dev/null || { echo "server died; see $LOG" >&2; exit 1; }; sleep 3; done
sleep 20   # let the map finish streaming in
(cd "$K" && simworld/.venv/bin/python -I tools/city_build/build_city.py --port $PORT > "$OUT/build_city.log" 2>&1) || { echo "build_city failed; see $OUT/build_city.log" >&2; exit 4; }
echo $PID
