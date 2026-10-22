#!/bin/sh
# Real-world consumer evaluation: headless Claude sessions whose only tools are this MCP server work
# three public forensic cases, read over HTTPS from NIST CFReDS and Digital Corpora (nothing is
# downloaded whole, and no image is copied into this repository). Each ends with answers, what the tools
# could not do, and a friction log. Score the answers against each case's published questions.
#
#   evals/realworld/run.sh [OUTDIR]     (needs: claude, uv, network; roughly $4 a run, capped at $5 per case)
#
# cdexp's config and caches live in OUTDIR, never in the user's real ones; so do exports (OUTDIR/CASE/exports).
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
PROJECT=$(dirname "$(dirname "$HERE")")
CDEXP=${CDEXP_MCP_CDEXP:-$HOME/AzureVhdExplorer/.venv/bin/cdexp}
OUT=${1:-$(mktemp -d "${TMPDIR:-/tmp}/cdexp-mcp-realworld.XXXXXX")}

setup() {  # setup CASE NAME URL [NAME URL ...]
  case_dir="$OUT/$1"; shift
  mkdir -p "$case_dir" "$case_dir/exports"
  while [ $# -gt 0 ]; do
    CDEXP_CONFIG="$case_dir/config" CDEXP_CACHE="$case_dir/cache" "$CDEXP" add "$1" "$2" > /dev/null
    shift 2
  done
  cat > "$case_dir/mcp.json" <<JSON
{"mcpServers": {"clouddiskexplorer": {"command": "uv", "args": ["run", "--directory", "$PROJECT", "clouddiskexplorer-mcp"],
  "env": {"CDEXP_MCP_CDEXP": "$CDEXP", "CDEXP_CONFIG": "$case_dir/config", "CDEXP_CACHE": "$case_dir/cache",
          "CDEXP_MCP_EXPORT_ROOT": "$case_dir/exports", "CDEXP_MCP_HIDE_SOURCES": "1"}}}}
JSON
}

setup hacking-case laptop https://cfreds-archive.nist.gov/images/hacking-dd/SCHARDT.001
setup usb-drive-diff \
  usb-0703 http://downloads.digitalcorpora.org/corpora/scenarios/2012-ngdc/tracy-external/tracy-external-2012-07-03-initial.E01 \
  usb-0716 http://downloads.digitalcorpora.org/corpora/scenarios/2012-ngdc/tracy-external/tracy-external-2012-07-16-final.E01
setup data-leakage \
  rm2 'https://cfreds-archive.nist.gov/data_leakage_case/images/rm%232/cfreds_2015_data_leakage_rm%232.E01' \
  rm3 'https://cfreds-archive.nist.gov/data_leakage_case/images/rm%233/cfreds_2015_data_leakage_rm%233_type3.E01'

for task in hacking-case usb-drive-diff data-leakage; do
  (cd "$OUT/$task" && claude -p "$(cat "$HERE/task-$task.txt")" --strict-mcp-config --mcp-config mcp.json --tools "" \
    --allowedTools "mcp__clouddiskexplorer__*" --no-session-persistence --output-format json --max-budget-usd 5 \
    < /dev/null > out.json 2> err.txt \
   && python3 -c "import json, sys; print(json.load(open(sys.argv[1]))['result'])" out.json > report.md) &
done
wait
for task in hacking-case usb-drive-diff data-leakage; do echo "$task: $OUT/$task/report.md"; done
