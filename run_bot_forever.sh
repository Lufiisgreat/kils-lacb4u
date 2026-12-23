#!/usr/bin/env bash
set -u
set -o pipefail

chust_root="$(cd "$(dirname "$0")" && pwd)"
library_path="$chust_root/libs/usr/lib"
log_dir="${XDG_STATE_HOME:-$HOME/.local/state}/chust"
mkdir -p "$log_dir"
exec 9>"$log_dir/launcher.lock"
if ! flock -n 9; then
  echo "Chust is already running."
  exit 1
fi
log_file="$log_dir/launcher.log"
exec > >(tee -a "$log_file") 2>&1

echo "[$(date --iso-8601=seconds)] Chust launcher started; log: $log_file"
while true; do
  if ! chust_pov="$(python3 "$chust_root/detect_pov.py")"; then
    echo "[$(date --iso-8601=seconds)] Could not read player color; retrying in 2 seconds."
    sleep 2
    continue
  fi
  if [[ "$chust_pov" != w && "$chust_pov" != b ]]; then
    echo "[$(date --iso-8601=seconds)] Invalid POV '$chust_pov'; retrying in 2 seconds."
    sleep 2
    continue
  fi
  turn_state="$(python3 "$chust_root/detect_turn.py" 2>/dev/null || true)"
  play_now=()
  if [[ "$turn_state" == your_move ]]; then
    play_now=(--play-initial-position)
  elif [[ "$turn_state" != opponent_move ]]; then
    echo "Waiting for a readable turn indicator; retrying in 2 seconds."
    sleep 2
    continue
  fi
  echo "[$(date --iso-8601=seconds)] Starting Chust with POV=$chust_pov, turn=$turn_state"
  CHUST_TURN_DETECTOR="$chust_root/detect_turn.py" LD_LIBRARY_PATH="$library_path" "$chust_root/target/release/chust" \
    --pov "$chust_pov" \
    --model-path "$chust_root/chess_detection.onnx" \
    play \
    --screenshot-command "$chust_root/kwin_bridge.py screenshot" \
    --click-command "$chust_root/kwin_bridge.py click {x} {y}" \
    --stockfish-path "$chust_root/stockfish/stockfish-linux-x86-64-universal" \
    --stockfish-depth "${CHUST_STOCKFISH_DEPTH:-22}" \
    --stockfish-move-time-ms "${CHUST_STOCKFISH_MOVE_TIME_MS:-1600}" \
    --screenshot-delay 0.18 \
    --recheck-after-change "${play_now[@]}"
  status=$?
  echo "[$(date --iso-8601=seconds)] Chust exited with status $status; retrying in 1 second."
  sleep 1
done
