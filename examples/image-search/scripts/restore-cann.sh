#!/bin/sh
# Simulated repair: restore the CANN runtime environment on this node.
cd "$(dirname "$0")/.."
mkdir -p state
cat > state/cann-env <<'EOF'
CANN_HOME=/usr/local/Ascend/ascend-toolkit/latest
LD_LIBRARY_PATH=/usr/local/Ascend/ascend-toolkit/latest/lib64:$LD_LIBRARY_PATH
EOF
mkdir -p logs
echo "$(date '+%F %T') CANN runtime environment restored (CANN_HOME, LD_LIBRARY_PATH)" >> logs/vector-search.log
echo "CANN runtime environment restored"
