#!/bin/sh
# Reset the simulated environment: a fresh compute node.
# No middleware, no services, no CANN runtime env, no runs, no experiences.
cd "$(dirname "$0")/.."
rm -rf state logs .ops/runs .ops/knowledge
mkdir -p state logs
echo "environment reset — fresh machine (no CANN runtime env installed)"
