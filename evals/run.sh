#!/bin/sh
# Consumer evaluation: headless Claude sessions whose only tools are this MCP server do realistic
# forensic tasks against cdexp's own test images, and end with a friction log. Their findings are then
# scored by hand against the fixtures' ground truth (tests/fixtures/ntfs-slack.json, ntfs-meta.json).
#
#   evals/run.sh [OUTDIR]        (needs: claude, uv, gunzip; costs roughly $1-2 per run)
#
# cdexp's config and cache live in OUTDIR, never in the user's real ones.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
PROJECT=$(dirname "$HERE")
CDEXP=${CDEXP_MCP_CDEXP:-$HOME/AzureVhdExplorer/.venv/bin/cdexp}
FIXTURES=${CDEXP_FIXTURES:-$(dirname "$(dirname "$(dirname "$CDEXP")")")/tests/fixtures}
# The agents' model, named on every run (round r1109: the CLI's default moved between runs of one round).
MODEL=${CDEXP_EVAL_MODEL:-claude-opus-5-5}
OUT=${1:-$(mktemp -d "${TMPDIR:-/tmp}/cdexp-mcp-eval.XXXXXX")}
mkdir -p "$OUT/img"
export CDEXP_CONFIG="$OUT/config" CDEXP_CACHE="$OUT/cache"
for image in ntfs-slack ntfs-meta floppy-1440; do gunzip -c "$FIXTURES/$image.img.gz" > "$OUT/img/$image.img"; done
"$CDEXP" add evidence01 "$OUT/img/ntfs-slack.img" > /dev/null
"$CDEXP" add evidence02 "$OUT/img/ntfs-meta.img" > /dev/null
"$CDEXP" add usbstick "$OUT/img/floppy-1440.img" > /dev/null
cat > "$OUT/mcp.json" <<JSON
{"mcpServers": {"clouddiskexplorer": {"command": "uv", "args": ["run", "--directory", "$PROJECT", "clouddiskexplorer-mcp"],
  "env": {"CDEXP_MCP_CDEXP": "$CDEXP", "CDEXP_CONFIG": "$OUT/config", "CDEXP_CACHE": "$OUT/cache"}}}}
JSON
# The two tasks use different disks, so they can run at once without sharing an index.
for task in cover-up malware-triage; do
  claude -p "$(cat "$HERE/task-$task.txt")" --setting-sources "" --model "$MODEL" --strict-mcp-config --mcp-config "$OUT/mcp.json" --tools "" \
    --allowedTools "mcp__clouddiskexplorer__*" --no-session-persistence --output-format json \
    < /dev/null > "$OUT/$task.json" 2> "$OUT/$task.err" &
done
wait
for task in cover-up malware-triage; do
  python3 -c "import json, sys; d = json.load(open(sys.argv[1])); print(d['result'])" "$OUT/$task.json" > "$OUT/$task.md"
  echo "$task: $OUT/$task.md"
done
