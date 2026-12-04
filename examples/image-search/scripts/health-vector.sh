#!/bin/sh
cd "$(dirname "$0")/.."
[ -f state/services/vector-search.up ] || { echo "vector-search not running"; exit 1; }
echo "vector-search healthy"
