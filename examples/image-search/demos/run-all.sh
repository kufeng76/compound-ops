#!/bin/sh
# Run all three demos in order: A (deploy) -> B (diagnose) -> C (experience).
cd "$(dirname "$0")"
for demo in run-demo-a.sh run-demo-b.sh run-demo-c.sh; do
  printf '\n########################################\n# %s\n########################################\n' "$demo"
  "./$demo" || exit 1
done
