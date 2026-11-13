#!/bin/sh
# Real-world consumer evaluation: headless Claude sessions whose only tools are this MCP server work
# six public forensic cases, read over HTTPS from NIST CFReDS, Digital Corpora and the Internet Archive
# (nothing is downloaded whole, and no image is copied into this repository). Each ends with answers, what
# the tools could not do, and a friction log. Score the answers against each case's published questions.
#
#   CDEXP_EVAL_MODEL=MODEL picks the agents' model (default claude-opus-5-5); OUTDIR/model.txt names it, and
#   OUTDIR/cdexp-commit.txt the cdexp commit the cases run on.
#   evals/realworld/run.sh [OUTDIR]     (needs: claude, uv, network; no cost cap: the owner's plan is not billed per run)
#   CASES="linux-webserver data-leakage-pc" evals/realworld/run.sh [OUTDIR]     (only those cases)
#
# Each case runs in a folder with a neutral name, OUTDIR/caseN (round 22: the agent's working directory, which Claude
# Code puts in its system prompt, named the case); OUTDIR/cases.tsv maps each caseN to its case's name, and the last
# lines printed say where each report is. CASES still takes the cases' names. Below, CASE_DIR is OUTDIR/caseN.
# cdexp's config and caches live in OUTDIR, never in the user's real ones; so do exports (CASE_DIR/exports).
# Each case keeps its whole session as CASE_DIR/transcript.jsonl (stream-json: every tool call and result, for
# scoring which tools ran), out.json (the stream's final result message: result, subtype, num_turns, duration_ms,
# total_cost_usd) and report.md (that message's result text).
#
#   CDEXP_EVAL_FINISH=CASE_DIR evals/realworld/run.sh     (only rebuild out.json and report.md from a transcript)
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
PROJECT=$(dirname "$(dirname "$HERE")")
CDEXP=${CDEXP_MCP_CDEXP:-$HOME/AzureVhdExplorer/.venv/bin/cdexp}

# out.json and report.md from CASE_DIR/transcript.jsonl: the last message of type "result" (a session that ran out of
# budget or turns ends with one too, its subtype saying so). Lines that are not JSON objects are skipped. Fails, and
# writes nothing, when the stream has no result message (claude did not start, or was killed).
finish() {  # finish CASE_DIR
  python3 -I -c '
import json, sys
case = sys.argv[1]
final = None
with open(case + "/transcript.jsonl", encoding="utf-8", errors="replace") as stream:
    for line in stream:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if isinstance(message, dict) and message.get("type") == "result":
            final = message
if final is None:
    sys.exit("no result message in " + case + "/transcript.jsonl")
with open(case + "/out.json", "w", encoding="utf-8") as out:
    json.dump(final, out)
report = final.get("result")
with open(case + "/report.md", "w", encoding="utf-8") as out:
    out.write((report if isinstance(report, str) else "(no result text: " + str(final.get("subtype")) + ")") + "\n")
' "$1"
}

if [ -n "${CDEXP_EVAL_FINISH:-}" ]; then
  finish "$CDEXP_EVAL_FINISH"
  exit
fi

OUT=${1:-$(mktemp -d "${TMPDIR:-/tmp}/cdexp-mcp-realworld.XXXXXX")}
# Never inside this repository: its CLAUDE.md holds the cases' answers, and would load as a parent folder's memory
# (round 21 review). --setting-sources "" below also keeps every CLAUDE.md and settings file out of the session.
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd -P)
case "$OUT/" in
  "$(cd "$PROJECT" && pwd -P)"/*) echo "OUTDIR must be outside $PROJECT (its CLAUDE.md holds answers)" >&2; exit 2;;
esac
# The agents' model, named on every run (round r1109: with none, the CLI's default moved between runs of one round, so
# their scores did not compare). The model the stream reports is in each transcript.
MODEL=${CDEXP_EVAL_MODEL:-claude-opus-5-5}
printf '%s\n' "$MODEL" > "$OUT/model.txt"
CASES=${CASES:-hacking-case usb-drive-diff data-leakage windows10-desktop linux-webserver data-leakage-pc}

dir_of() {  # dir_of CASE: the case's neutral folder name, fixed per case so that rounds compare
  case "$1" in
    hacking-case) echo case1 ;; usb-drive-diff) echo case2 ;; data-leakage) echo case3 ;;
    windows10-desktop) echo case4 ;; linux-webserver) echo case5 ;; data-leakage-pc) echo case6 ;;
    *) echo "unknown case: $1" >&2; return 2 ;;
  esac
}
: > "$OUT/cases.tsv"
for task in $CASES; do
  dir=$(dir_of "$task") || exit 2
  printf '%s\t%s\n' "$dir" "$task" >> "$OUT/cases.tsv"
done

# Open each image once before the agent does, and retry: a remote read that times out while cdexp sniffs the format
# made it open an E01 as a raw disk (round 14, two cases void), and cdexp keeps a disk as first opened. This also warms
# the case's cache. An E01 that never reads as one fails its case instead of handing an agent a raw disk.
preflight() {  # preflight CASE_DIR NAME URL
  tries=0
  while [ $tries -lt 5 ]; do
    tries=$((tries + 1))
    info=$(CDEXP_CONFIG="$1/config" CDEXP_CACHE="$1/cache" "$CDEXP" info "$2" 2>&1) || true
    case "$3" in *.E01|*.e01) echo "$info" | grep -q "EWF" && return 0 ;; *) [ -n "$info" ] && return 0 ;; esac
    echo "preflight: $2 did not open as expected (try $tries of 5)" >&2
    sleep 20
  done
  echo "preflight: $2 failed; its case is skipped" >&2
  : > "$1/preflight-failed"
}

setup() {  # setup CASE NAME URL [NAME URL ...]; skipped unless CASE is in $CASES
  case " $CASES " in *" $1 "*) ;; *) return 0 ;; esac
  case_dir="$OUT/$(dir_of "$1")"; shift
  mkdir -p "$case_dir" "$case_dir/exports"
  while [ $# -gt 0 ]; do
    CDEXP_CONFIG="$case_dir/config" CDEXP_CACHE="$case_dir/cache" "$CDEXP" add "$1" "$2" > /dev/null
    preflight "$case_dir" "$1" "$2"
    shift 2
  done
  cat > "$case_dir/mcp.json" <<JSON
{"mcpServers": {"clouddiskexplorer": {"command": "uv", "args": ["run", "--directory", "$PROJECT", "clouddiskexplorer-mcp"],
  "env": {"CDEXP_MCP_CDEXP": "$CDEXP", "CDEXP_CONFIG": "$case_dir/config", "CDEXP_CACHE": "$case_dir/cache",
          "CDEXP_MCP_EXPORT_ROOT": "$case_dir/exports", "CDEXP_MCP_HIDE_SOURCES": "1"}}}}
JSON
}

# cdexp's optional readers are extras; a cdexp without one reads nothing of that format and its job still says done (a
# pinned cdexp without libpff read no .ost in three runs, 2026-11-04). Refuse to run without the readers these cases need.
if [ -n "$(echo $CASES)" ]; then
  # The venv's own python beside cdexp where there is one (review of 5c4129e: a shebang can name another interpreter,
  # or a wrapper), else the shebang's.
  CDEXP_PY="$(dirname "$CDEXP")/python"
  [ -x "$CDEXP_PY" ] || CDEXP_PY=$(head -n 1 "$CDEXP" | sed 's/^#!//')
  (cd / && "$CDEXP_PY" -I -c 'import pypff, yara_x, zstandard, indexed_gzip') 2>/dev/null || {
    echo "cdexp at $CDEXP lacks an optional reader (pypff, yara_x, zstandard, indexed_gzip): install its extras" >&2; exit 2; }
  # The cdexp build the cases run on, beside the model (backlog item 65: cdexp 452ecab's about.commit, which its
  # /api/info gives as commit): 40 hex digits, else "unknown" (an installed package, or a cdexp before 452ecab).
  commit=$(cd / && "$CDEXP_PY" -I -c 'from cdexp import about; print(about.commit() or "")' 2>/dev/null) || commit=""
  case "$commit" in *[!0-9a-f]*|"") commit=unknown ;; esac
  [ ${#commit} -eq 40 ] || commit=unknown
  printf '%s\n' "$commit" > "$OUT/cdexp-commit.txt"
fi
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
  dir="$OUT/$(dir_of "$task")"
  [ -e "$dir/preflight-failed" ] && { echo "$task: skipped, an image did not open (see above)" > "$dir/report.md"; continue; }
  (cd "$dir" && claude -p "$(cat "$HERE/task-$task.txt")" --setting-sources "" --model "$MODEL" --strict-mcp-config --mcp-config mcp.json --tools "" \
    --allowedTools "mcp__clouddiskexplorer__*" --no-session-persistence --output-format stream-json --verbose \
    < /dev/null > transcript.jsonl 2> err.txt || echo "claude exited with status $?" >> err.txt
   finish "$dir") &
done
wait
for task in $CASES; do echo "$task: $OUT/$(dir_of "$task")/report.md"; done
