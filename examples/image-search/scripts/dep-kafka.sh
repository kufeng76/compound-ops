#!/bin/sh
cd "$(dirname "$0")/.."
[ -f state/deps/kafka.ok ] || { echo "kafka unreachable"; exit 1; }
echo "kafka broker reachable"
