#!/bin/sh
# Simulated rollback: stop all services, clear deployed version.
set -e
cd "$(dirname "$0")/.."
. scripts/lib.sh
mkdir -p state/services
svc_down api
svc_down frontend
svc_down vector-search
rm -f state/deployed-version
echo "rolled back: all services stopped (simulated)"
