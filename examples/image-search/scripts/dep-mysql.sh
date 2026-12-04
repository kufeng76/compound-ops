#!/bin/sh
cd "$(dirname "$0")/.."
[ -f state/deps/mysql.ok ] || { echo "mysql unreachable"; exit 1; }
echo "mysqld is alive"
