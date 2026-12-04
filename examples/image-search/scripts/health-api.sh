#!/bin/sh
cd "$(dirname "$0")/.."
[ -f state/services/api.up ] || { echo "api not running"; exit 1; }
echo "api healthy"
