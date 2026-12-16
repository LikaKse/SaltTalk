#!/bin/sh
# Run a tool with the same Node.js that is running npm, ahead of stray `node`
# shims that may exist in parent node_modules/.bin directories.
# Usage: sh scripts/with-node.sh <command> [args...]
set -eu
NODE_DIR=$(dirname "$npm_node_execpath")
PATH="$NODE_DIR:$PATH"
export PATH
exec "$@"
