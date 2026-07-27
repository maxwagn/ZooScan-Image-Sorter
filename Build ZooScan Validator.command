#!/usr/bin/env bash
set -u
cd "$(dirname "$0")"

LOG_FILE="$HOME/Desktop/ZooScan-Validator-build.log"
{
  echo "ZooScan Validator build started: $(date)"
  echo "Project: $PWD"
  echo
  ./build_mac.sh
} 2>&1 | tee "$LOG_FILE"
status=${PIPESTATUS[0]}

echo
if [[ $status -eq 0 ]]; then
  echo "Build complete. The app was opened automatically."
else
  echo "Build failed. A copy of this output is on your Desktop:"
  echo "$LOG_FILE"
fi

echo
read -r -p "Press Return to close this window…" _
exit "$status"
