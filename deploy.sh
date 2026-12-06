#!/bin/sh
# One command for a private deployment. Needs only Python 3.9+, no network, no model, no GPU.
#   ./deploy.sh                 tests, both packages, and an MCP handshake
#   ./deploy.sh model.gguf      the same, plus one messy bid read by that local model
set -e
cd "$(dirname "$0")"
python3 -c 'import sys; assert sys.version_info >= (3, 9), "Python 3.9 or newer is needed"'
./run_offline.sh > /tmp/tradeline_offline.txt
tail -4 /tmp/tradeline_offline.txt
printf '%s\n%s\n' '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}' '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' \
  | python3 -m tradeline.mcp_server | python3 -c 'import sys, json; r = [json.loads(l) for l in sys.stdin]; print("MCP server answers, tools:", ", ".join(t["name"] for t in r[1]["result"]["tools"]))'
if [ -n "$1" ]; then
  echo "Reading one messy bid with $1 (about 30 s on one CPU core)"
  python3 bench/run.py "$1" pipe 0 1
  python3 bench/run.py summary | tail -3
fi
echo "Ready. Connect an agent with: python3 -m tradeline.mcp_server (stdio). Nothing left this machine."
