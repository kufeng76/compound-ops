#!/bin/sh
# Simulated provisioning: middleware up + CANN runtime environment installed.
cd "$(dirname "$0")/.."
mkdir -p state/deps state/services
for d in mysql redis kafka; do : > "state/deps/$d.ok"; done
cat > state/cann-env <<'EOF'
CANN_HOME=/usr/local/Ascend/ascend-toolkit/latest
LD_LIBRARY_PATH=/usr/local/Ascend/ascend-toolkit/latest/lib64:$LD_LIBRARY_PATH
EOF
echo "provisioned: mysql, redis, kafka reachable; CANN runtime environment installed"
