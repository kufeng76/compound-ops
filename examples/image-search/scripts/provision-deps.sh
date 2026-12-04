#!/bin/sh
# Simulated provisioning: middleware up, CANN runtime NOT installed.
# (provision.sh brings up the middleware AND installs the CANN runtime.)
cd "$(dirname "$0")/.."
mkdir -p state/deps
for d in mysql redis kafka; do : > "state/deps/$d.ok"; done
echo "provisioned: mysql, redis, kafka reachable; CANN runtime environment NOT installed"
