#!/bin/sh
# Real-world consumer evaluation: headless Claude sessions whose only tools are this MCP server work
# six public forensic cases, read over HTTPS from NIST CFReDS, Digital Corpora and the Internet Archive
# (nothing is downloaded whole, and no image is copied into this repository). Each ends with answers, what
# the tools could not do, and a friction log. Score the answers against each case's published questions.
#
#   evals/realworld/run.sh [OUTDIR]     (needs: claude, uv, network; capped at $5 per case)
#   CASES="linux-webserver data-leakage-pc" evals/realworld/run.sh [OUTDIR]     (only those cases)
#
# cdexp's config and caches live in OUTDIR, never in the user's real ones; so do exports (OUTDIR/CASE/exports).
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
PROJECT=$(dirname "$(dirname "$HERE")")
CDEXP=${CDEXP_MCP_CDEXP:-$HOME/AzureVhdExplorer/.venv/bin/cdexp}
OUT=${1:-$(mktemp -d "${TMPDIR:-/tmp}/cdexp-mcp-realworld.XXXXXX")}
CASES=${CASES:-hacking-case usb-drive-diff data-leakage windows10-desktop linux-webserver data-leakage-pc}

setup() {  # setup CASE NAME URL [NAME URL ...]; skipped unless CASE is in $CASES
  case " $CASES " in *" $1 "*) ;; *) return 0 ;; esac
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
# Windows 10 (NTFS, 15-segment E01): Africa Digital Forensics CTF 2021, week 1, on the Internet Archive.
setup windows10-desktop desktop https://archive.org/download/africa-dfirctf-2021-WK01/001Win10.E01
# Ubuntu 14.04 web server (ext4 on LVM): Ali Hadi's OSDFCon 2019 Linux forensics workshop, case 1.
setup linux-webserver webserver https://archive.org/download/case1-webserver/Webserver.E01
# Windows 7 PC (NTFS with a shadow copy, 4-segment E01): the Data Leakage Case's PC.
setup data-leakage-pc pc https://cfreds-archive.nist.gov/data_leakage_case/images/pc/cfreds_2015_data_leakage_pc.E01

for task in $CASES; do
  (cd "$OUT/$task" && claude -p "$(cat "$HERE/task-$task.txt")" --strict-mcp-config --mcp-config mcp.json --tools "" \
    --allowedTools "mcp__clouddiskexplorer__*" --no-session-persistence --output-format json --max-budget-usd 5 \
    < /dev/null > out.json 2> err.txt \
   && python3 -c "import json, sys; print(json.load(open(sys.argv[1]))['result'])" out.json > report.md) &
done
wait
for task in $CASES; do echo "$task: $OUT/$task/report.md"; done
