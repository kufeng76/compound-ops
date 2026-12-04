#!/bin/sh
# Deploy the current version: api -> frontend -> vector-search.
# vector-search depends on the Ascend/CANN runtime environment; a missing
# CANN env fails the deploy (realistic partial-deploy outcome).
set -e
cd "$(dirname "$0")/.."
. scripts/lib.sh
mkdir -p state/services logs

echo "$(date '+%F %T') deploying $(cat VERSION)" >> logs/deploy.log

echo "$(date '+%F %T') api $(cat VERSION) listening on :8000" >> logs/api.log
svc_up api

echo "$(date '+%F %T') nginx frontend serving on :80" >> logs/frontend.log
svc_up frontend

if [ ! -f state/cann-env ]; then
  echo "$(date '+%F %T') FATAL vector-search: libascendcl.so not found — CANN runtime environment missing (check CANN_HOME / LD_LIBRARY_PATH)" >> logs/vector-search.log
  echo "ERROR: vector-search failed to start: CANN runtime environment missing" >&2
  exit 1
fi
echo "$(date '+%F %T') vector-search online on ascend npu (index loaded, 1.2M vectors)" >> logs/vector-search.log
svc_up vector-search

cat VERSION > state/deployed-version
echo "deployed $(cat VERSION): api, frontend, vector-search"
