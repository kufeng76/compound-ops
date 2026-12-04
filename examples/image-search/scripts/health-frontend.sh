#!/bin/sh
cd "$(dirname "$0")/.."
[ -f state/services/frontend.up ] || { echo "frontend not running"; exit 1; }
echo "frontend healthy"
