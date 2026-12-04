#!/bin/sh
cd "$(dirname "$0")/.."
[ -f state/deps/redis.ok ] || { echo "redis unreachable"; exit 1; }
echo "PONG"
