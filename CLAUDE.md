# CloudDiskExplorer-MCP

An MCP server that lets AI agents drive `cdexp`, the command-line tool of Cloud Disk Explorer
(CDE). CDE browses and extracts files from Azure, AWS and GCP disk snapshots and from local
images without downloading the whole disk.

## Remotes

- `origin` fetches from **Hobby Forgejo** (primary; its address is in the git remote configuration, not here). It
  pushes to Hobby Forgejo and to **GitHub** (secondary), `https://github.com/AtomicGaryBusey/CloudDiskExplorer-MCP`.
- **Every commit and every push goes to both, always.** `.git/hooks/post-commit` runs
  `git push origin <branch>` after each commit. Hooks are not versioned, so a fresh clone needs the hook
  added again, and needs `git remote set-url --add --push origin` for both URLs.
- `github` is a fetch-only convenience remote for GitHub alone. Never push to it on its own.
- **Commit trailers.** Every commit message here ends with the trailer lines the coordinating session gives, copied
  exactly. Never copy them from another commit, least of all cdexp's: its commits carry the Cloud Disk Explorer
  session's own `Claude-Session` line. A brief to a subagent that commits must quote the two lines and say "exactly".
- **Known record errors, left in place (owner decision, 2026-11-13: history is not rewritten).** Commits `028cd41`
  and `4ac1c3f` carry `Claude-Session: .../session_016YZEeqxidxLYS8puNTsMrV`, copied from a cdexp commit (that is the
  Cloud Disk Explorer session). Both were written by session `session_016YZEeodnZGTfMi4Qoy6Bep`, as their neighbours
  say. Nothing else in them is affected.
  Commit `22d0c91` (2026-12-04) carries `Claude-Session: .../session_016Q4xuHi1e4NN8dTcmXgxhu`, mistyped by hand: it was
  written by session `session_016YZEeo4RrL1TGP7N4wBofa`, as its neighbours say. Left in place under the same decision.
  Commit `4a1465b` (2026-12-05, branch swap-b78901f-handshake) has no trailers at all, and its message lacks the
  suite's summary: it was written by session `session_016YZEeo4RrL1TGP7N4wBofa`, and its suite against cdexp 17a5eb9a
  gave 7102 passed, 33 skipped (exit 0). Left in place under the same decision.

## Named stable builds (owner decision, 2026-12-04)

Only a named stable build (`mcp-stable-YYYYMMDD`, an annotated tag) is deployed on another machine or pinned by an
evaluation; tier 1 (macOS and Windows 11 x64) must pass before a build is named, tier 2 (Windows 11 ARM64, Linux ARM64)
reports after. The steps and each build's record (what was verified where, and which cdexp it was tested against) are in
`docs/stable-builds.md`. It mirrors cdexp's own named builds.

**Release cycle on this session's judgment (owner, 2026-12-19, to the whole swarm):** when to test a version, name an
`mcp-stable-*` pair, deploy it on this Mac, run an eval round and which of its fixes to build is this session's call,
reported after, not asked first. Each machine's own deploy is its session's call under the same instruction. The
signing, tag verification and tier gates are unchanged.

**Deployment (owner decisions, 2026-12-04, with cdexp's session):** every machine, the Mac included for the owner's
own use, runs two stable checkouts (cdexp-stable, mcp-stable) at a pair of tags, both **signed with the cdexp release
key** (an Ed25519 SSH key; private half in 1Password, Agents vault, item cdexp-release-signing; public half and
`allowed_signers` in `release/`, fingerprint SHA256:Wdw9PQcnFniw/nfIN73US0pE2BzCv8lWhr6ef0jxqtU) and verified with
`git tag -v` before use. The server is registered by its venv's entry point (`.venv/bin/clouddiskexplorer-mcp`, the
`.exe` on Windows), not `uv run`, which syncs on every start. `cdexp_server_info` gives `mcp_server` (version, commit,
mcp-stable-* tag at HEAD, dirty; read once per process from the server's checkout; 7 mutants, all killed after one got a
case), which the post-install check compares. The procedure, with the Windows notes from x64 and RTX, is
`docs/deployment.md`; README's Setup points to it.

**The team (owner decision, 2026-12-04):** `TEAM.md` at the root of the cdexp repository (`~/AzureVhdExplorer/TEAM.md`,
the cdexp principal's to edit) names this session principal for the MCP server (its repository, evaluation rounds and
`mcp-stable-*` names) and one platform engineer per machine for both products: Cloud Disk Explorer (Windows x86), tier 1;
Cloud Disk Explorer (RTX Windows ARM64) and Cloud Disk Explorer (ZGX Linux ARM64), tier 2. They test the MCP server, own
its deployment on their machines, and report MCP findings here.

## The history, and where a new entry goes

`docs/history.md` is the working record: every adversarial and security review, evaluation round, cdexp adoption and
fix, with its reasons, its tests and what was not done. It was in this file until 2026-12-22, and moved word for word (the
owner's decision, by pop-up): at 631 KB it was loaded into every session. **Do not read it whole. Search it** (grep for a
function, a kind, a note's name, a cdexp commit or a round) before changing behaviour it may explain. "Not done" and "Not
built, decided" there are this repository's backlog and its reasons.

**Each change adds its bullet to `docs/history.md`** (at the end of its Design notes), not here. This file gets a line only
when a rule, a decision or the setup changes.

## Standing decisions and rules

Each has its story in `docs/history.md`.

**What agents may do (the owner's decisions)**
- Case notes and bookmarks are written only where the examiner sets `CDEXP_MCP_CASE_WRITE=1`; every line is marked as an
  agent's. Reading them is refused in a blind examination.
- `confirm_known_bad` is never sent: a known-bad file's bytes are not read here.
- Carving is off unless `CDEXP_MCP_CARVE=1`, and writes only under the export root.
- Shared export roots are refused (`privateroot`, `winfs`); a cloud-synced root gets a warning, not a refusal.
- 1Password: references only, under `CDEXP_MCP_SECRET_PREFIX`, each approved in the native dialog. A new kind of secret is
  the owner's decision.
- cdexp's limits, validation and result-provenance routes are not offered.
- Evidence is shown as it is: nothing is hidden from the examiner except the disks' sources in a blind examination, and
  secrets.
- A name with characters that hide or reorder text also gets `_display`, its escaped form; the name itself stays exact.
- cdexp_flagged's unread list leaves out superseded jobs by the server's own rule; there is no dismissal.
- The real-world prompts ask for complete lists. Scores from before 2026-11-04 do not compare with later ones.
- Dependabot alerts are on; its automatic pull requests are off.

**Agent-visible text**
- It names no evaluation case, answer, round, image or product that was a case's answer route (tests enforce it).
- State only what a source or the image shows, never its converse. Sourcing goes in comments.
- A ready call carries no evidence text: only the agent's own arguments, cdexp's labels, fixed options and numbers. Flags
  and offers are counts and fixed words.
- Every tool description stays under 1,848 characters and the instructions under 3,896.
- Agents act on what results say, not on help: a finding leads the status, the first results page and cdexp_flagged.

**Correctness**
- An older cdexp ignores an option it does not know and answers as if unfiltered: refuse each new option without its
  feature (`_require`, `R1203_OPTIONS`).
- Read a field of cdexp's before any of its words. Counts are integers, never booleans.
- Unknown is never absent: a failed check, an unread folder or a cut list gives no "none" and decides no offer.
- A cost estimate is an upper bound: when unsure, take nothing off. A confirm_cost token binds to its call; true does not
  confirm.
- A pointer, a note or an estimate never makes a call fail.
- Pages are budgeted in the bytes sent (`PAGE_BUDGET`). Any list cdexp can give long is cut, with its count.
- cdexp's text and row cells pass the scrub before anything matches, counts or shows them, and are never cached scrubbed.
- No regular expression that an agent gives runs in this process without a deadline (the killable child, or a refusal).
- `/etc/shadow` hashes, URLs' passwords and the like are evidence: shown, never copied into notes, flags or calls.

**Working rules**
- A change needs: its test (failing first where it is a bug), a mutation check where source changes (on a passing baseline;
  the script restores in `finally`, then `cmp`), the whole suite with exit code 0 and 0 failed, its history bullet, the
  trailers. A survivor is a missing test or dead code: add the case, or remove the code.
- Never edit source while a suite runs. Never commit when the summary shows a failure, whatever its cause: run it again.
- Run the suite against a pinned cdexp (Upstream, below), with its own `--basetemp`.
- Security and custody policy, secrets, scope and publishing are the owner's decisions, asked by pop-up. Releases, eval
  rounds and which fixes to build are this session's.

**Pairs before mcp-stable-20261222e can damage the page cache** (fixed in cdexp d2a3813c; that pair has ff8e8eb4). Two cdexp
processes on one remote disk with one cache folder could leave zeros in cached pages (every system, since 2026-10-30); on
macOS one process was enough where an image inside a remote disk was read beside that disk; and Windows could damage a
cache's last page with a single process (since 2026-10-12). The new cdexp repairs pages, not an index or a result made from
them. 11 kept runs of the USB case hold blanked pages, with no scored answer changed (`docs/history.md`, at its end;
`DAMAGED-CACHES.txt` in the evaluation data folder names them). cdexp's session has its test (3ab4e850) and no longer needs
those caches.

## CodeGraph

This project has a CodeGraph index (`.codegraph/`, created 2026-10-21). Query it before grep or Read, with
`codegraph_explore` (projectPath this folder) or `codegraph explore`. Only `.codegraph/.gitignore` is
committed; the database stays local. A fresh clone has no index: `.codegraph/` holds only its `.gitignore`. There, use grep and Read, unless the person on that machine chooses to build an index (indexing is their decision). No CodeGraph daemon was running for this project when it was created
(a daemon, when one runs here, keeps the index current). So after changing files, run `codegraph sync .`
before relying on it. When it was created, it matched an independent `ast` count exactly: 12 Python files and
2 shell scripts, 233 functions (one of them the shell `setup()`), 23 methods and 8 classes. Its callers of
`_fit` were exactly the six functions `ast` found.

## Upstream

- Source: the cdexp checkout (`CDEXP_SRC`, `~/AzureVhdExplorer` on this Mac) (Python ≥3.10, package `cdexp`, AGPL-3.0-or-later).
  Do not edit it. It belongs to the **Cloud Disk Explorer** Claude session on this Mac.
- Send questions, feature requests (for example, missing `--json`) and cdexp bugs to that session
  with SendMessage, and include the failing command and its output.
- The installed CLI is the checkout's `.venv/bin/cdexp`, which is not on PATH.
  That venv runs Python 3.13, and it is an editable install, so cdexp's main is live.
- Last verified against cdexp `1af1abe5` (2026-12-03, overnight; the tests run against its live main). The README's "cdexp versions" table says which feature
  needs which cdexp.
- **Tests against a pinned cdexp (opt-in; the live tree stays the default, an owner's call to change).** Another session
  edits the live tree, and a half-made edit there once failed a run. `tests/pin-cdexp.sh COMMIT DIR` makes DIR/src (a
  `git worktree add --detach` of cdexp at COMMIT, a pushed one; it writes only into cdexp's .git) and DIR/venv (the
  live venv's base Python, with one .pth putting DIR/src before the live venv's site-packages, so cdexp comes from the
  pin even under `-I` and the live editable install does not come in), and prints the two variables:
  `eval "$(tests/pin-cdexp.sh --env DIR)"`, then run pytest as usual. conftest reads `CDEXP_TEST_CDEXP_SRC` (the
  checkout whose fixtures, hivewriter.py and source the tests read: `conftest.CDEXP_SRC`), `CDEXP_MCP_CDEXP` (its CLI;
  default SRC/.venv/bin/cdexp) and `CDEXP_TEST_CDEXP_PYTHON` (cdexp's own test helpers' Python; default beside the
  CLI), and stops the run (exit 4) when that Python imports cdexp from anywhere but SRC. A commit needing a dependency
  the live venv lacks needs a full install instead, as the eval pins have. Remove with
  `git -C ~/AzureVhdExplorer worktree remove DIR/src`.

## Assessment (2026-10-20, upstream main d80131e)

- CLI: `cdexp/cli.py` `build_parser` (~line 3158). Disk commands take a DISK, which can be a saved
  name, a URL, `ebs://`, `gcp://`, `inner:`, `parts:` or a local path, plus `-v VOLUME`.
- JSON output exists for `diff`, the `check-*` commands, and `--format json` on `journal`,
  `logfile`, `mlog`, `dedup` and `index-slack`. **No JSON** for `info`, `ls`, `tree`, `find`,
  `stat` or `sources`, which are the core browse commands.
- `cdexp/ops.py`: the `run_*` analyses shared by the CLI and the GUI. Each returns a `Result` with
  rows and renderers.
- `cdexp/gui/server.py` `App`: in-process JSON for `disk_info`, `ls`, `entry`, `find`,
  `start_index`, `start_export` and `analyses.start`, plus a `JobManager`. The HTTP API is
  `/api/...` and needs the `X-Cdexp-Token` header.
- Upstream security conventions that the server must keep: errors pass through `scrub()` (they can
  hold SAS URLs), no raw tracebacks, umask 077, and secrets stored 0600.

## Integration contract (agreed with the CDE session, 2026-10-20)

- **Depend on the GUI HTTP `/api`.** The contract is `AzureVhdExplorer/docs/reference/gui-api.md`,
  and `frontend/src/api.ts` is its real client. The routes and fields that `api.ts` uses are
  stable, and CDE will warn before changing one. Do not import `cdexp.gui.server.App`: it is
  internal and changes often. CDE will add `--json` to `info`/`ls`/`tree`/`find`/`stat` on
  request, if the CLI is ever needed.
- Start the server with `cdexp gui --no-browser --port 0`. Stdout prints
  `http://127.0.0.1:PORT/#token=TOKEN`. Send the token as the `X-Cdexp-Token` header. **Never put
  the token in tool results or logs** (SECURITY.md, "The local GUI server").
- JSON integers above 2^53 arrive as decimal strings. Pass refs back exactly as received.
- Volume labels can contain `:`, `@` and `+` (for example `1:apfs0+apfs4`, `1@vss3`). Percent-encode
  each label as one path segment.
- Refer to disks by saved name only, so the MCP server never holds a SAS URL. For file bytes, use
  a download ticket (single use, 60 s, bound to one entry and stream). Export jobs write files, and
  are not offered.
  - File bytes: `POST /api/disks/{disk}/volumes/{label}/download-ticket` (with the token) returns
    `{ticket}`. Then `GET .../download?ticket=...` needs no token.
  - Analysis results: `POST /api/jobs/{id}/result-ticket` with `{format}`, then
    `GET /api/jobs/{id}/result/download?ticket=...`. Both flows are in `frontend/src/api.ts`, at
    about lines 490 and 510.
- Pass cdexp's error messages through unchanged: they are already scrubbed.

## Gating (read-only, except export into a configured root)

- **Calls the cloud:** `azure`/`aws`/`gcp` open, close, preserve and renew, GCP reader VMs, and
  `locate`/`place`. Leave these out of v1.
- **Local config:** add and remove saved disks are not offered. Never pass a URL that an agent supplied to
  `add`: `@FILE` makes cdexp read a local file.
- **Secrets (owner decision, 2026-10-21):** `cdexp_open_secret_disk` and `cdexp_unlock` take a 1Password
  reference only, under `CDEXP_MCP_SECRET_PREFIX` (off when unset). Each use is approved in a native macOS
  dialog (`vault.approve`, osascript, with the agent's text passed as an argument, never inside the script).
  The owner chose that over MCP elicitation, because a client hook could answer an elicitation. Deny is the
  default, two minutes without an answer is a Deny, and a Deny starts a 30 s cooldown. Then `op-agents read`
  runs, and the value goes to cdexp in a POST body with `transient: true` or `save: false`. Errors and results
  are redacted of it (`vault.redact`). The tools check cdexp's features before any dialog. The value never reaches
  the agent; `store-secret` (a CLI subcommand) stores secrets with the value on stdin. Mutation-checked in
  `tests/test_vault.py`. Since 2026-12-31 (the owner's decisions, by pop-up) Windows 11 asks with Windows Hello (`hello.py`),
  a Linux desktop with polkit, and a KeePass database kept for these secrets alone, with a key file, can take 1Password's place
  (`keepass.py`). Each prompt was tried live by the owner before it went to main (2027-01-01); a change to what a prompt shows
  needs the owner's look again. Live-tested with the owner at the Mac on 2026-10-21 (real dialog, real op-agents read: Approve,
  Deny, the cooldown, and a LUKS disk opened and unlocked with nothing leaked).
- **Nested images (allowed since cdexp 2ecf682, owner-approved):** `open-inner` opens an image *file on a
  saved disk* as a transient disk. It is in memory only, never in sources.json, so it fits the saved-names
  rule. Closing uses `DELETE /api/disks/{name}`, which also removes **saved** disks. `cdexp_close_inner`
  therefore deletes only a name that cdexp lists as transient and that no saved disk shares; there is a
  test that removing this guard fails.
- **Export (owner-approved 2026-10-21):** `cdexp_export` drives cdexp's export job (its `safe_destination`
  naming, no overwrites, ADS, free-space stop), and only into a folder inside `CDEXP_MCP_EXPORT_ROOT`. A person
  sets that root; with it unset, export is refused. The agent's folder is relative. Each export gets a
  **new** folder, made with an exclusive mkdir (atomic, and on APFS case- and normalization-insensitive),
  never inside a folder holding our log or a manifest, and with no part starting with a dot. The reason is
  the review of 2026-10-21. Exported evidence can hold `cdexp-mcp-provenance.jsonl` or `cdexp-manifest.csv`.
  With folders reused, it took the place of our log (forged records, with our lines appended to an
  evidence file), or of the manifest (a hostile header could remap `output` and make us re-hash any file on
  the examiner's disk). The folder log is created with O_EXCL before the POST, so cdexp gives evidence of that
  name a suffix. The root's log is in `ROOT/.cdexp-mcp/`. The follower reads the manifest incrementally, off
  the event loop, refuses a header lacking cdexp's columns, re-hashes only files inside the folder, catches
  every error into the `end` record, and checks cdexp's "Exported N of M" count. Mutation-checked: removing
  each of these fails a test in `tests/test_export.py`.
- **Range export and hashing (2026-10-21):** a carved file has no indexed entry, so `cdexp_export` and
  `cdexp_hash_files` cannot reach it. `cdexp_hash_range` and `cdexp_export_range` read any raw range (at most
  64 GiB) through `_raw_chunks` (the `raw-ticket` route). Range export goes through the **same root**, the same
  new-folder rule (`_new_folder`, `export.folder`) and both logs, with `export`, `file` and `end` records. Its one
  file is `DISK-VOLUME-OFFSET-LENGTH.bin`, or the agent's `name`, refused (never altered) unless it is plain ASCII,
  not starting with a dot, not ending in a dot or space, and not the log's or the manifest's name in any case.
  It is created with O_EXCL, mode 0600, and fsynced. The hashes are computed while writing, and the file is
  re-hashed. The disk, the volume and the offset are checked with a 1-byte `bytes` read before any folder is
  made. It runs inline (bounded by `max_seconds`, at most an hour) rather than as a job, because no cdexp job
  exists to follow. Hashing and writing run in a worker thread, in 4 MiB blocks. A timeout waits for the write
  under way before the file is closed. Neither tool gives a hash of part of a range: a timeout or an early end
  fails. A failed export keeps its partial file and names it in the `end` record. Mutation-checked in
  `tests/test_export.py` and `tests/test_tools.py`, except fsync, and O_NOFOLLOW, which O_CREAT|O_EXCL already
  implies.
  - After the review of 2026-10-21, as cdexp's export does (`cdexp/files.py`, `FREE_RESERVE`), a range that would
    leave less than 1 GiB free in the root is refused before anything is made (`export.room_for`). Each block
    is checked again before it is written (`check_room`, fstatvfs), and a block that fails stops with ENOSPC.
    OSError messages keep the errno name and strerror (`_os_error`), but no file names.
  - `end.bytes_written` counts every byte that landed, a failed block's partial writes too
    (`progress["written"]`, from `write_all`). If the end record cannot be written, the error and the result
    say so (`provenance_error`), and never claim it is there.
  - `export.append` tries every log, even when one fails (`AppendError`). It writes each log's records in one
    O_APPEND write(), never continued after a short write. A short write (a full disk) is ended with a newline,
    so the cut line fails to parse and later lines stay whole. Concurrent appenders cannot interleave inside
    one write() on local APFS or Linux filesystems. That is not a POSIX promise, and it does not hold on NFS.
  - Thread work that holds a descriptor runs to its end on cancellation (`_to_end`): creating the file (one
    that is made as the caller is cancelled is closed and named in the `end` record), fsync, log appends and
    the re-hash (stopped early by an Event). A cancellation records `interrupted`.
  - `max_seconds` also bounds the re-hash. A re-hash that it cuts short gives `not_verified`, with the hashes
    computed while writing. The final fsync is not bounded.
  - The folder is made and opened one part at a time, each inside the one before it, with
    O_DIRECTORY|O_NOFOLLOW (`export.open_folder`, which `export.folder` wraps for cdexp_export's path). The
    file, the folder's log and the re-hash use that descriptor (`dir_fd`, `export.At`), so swapping the folder
    for a link afterwards redirects nothing. The root's own `.cdexp-mcp` log is still opened by path, with
    O_NOFOLLOW on its last component only (the root belongs to a person).
  - **Runs (real-world round 6):** both tools take `runs` instead of `offset`/`length` (one or the other, never
    both or neither), in udf-history's `data_runs` syntax, `OFFSET+LENGTH;...` (decimal; a 0x offset too; no
    spaces, no empty run, at most 4096 runs, 64 GiB in all), read in the order given and joined. A two-run GIF had
    been hashed as two partial ranges. Every run must be read whole: a run past the size from the 1-byte read is
    refused before anything is read or made (`_check_runs`), and each run's stream must give exactly its length
    (`_read_range` with `whole`), so a short run cannot be made up by a later one. `max_seconds` bounds all the
    runs together; the free-space check counts their total. Runs that share bytes are allowed, with
    `overlapping_runs` in the result and the `export` and `file` records: the file is what its runs say, and
    refusing would leave hashing them one by one, but no filesystem lays a file out that way. The records list
    `runs` (offset and length each, in order) and `length` (the total); the default name is
    `DISK-VOLUME-runs-FIRSTOFFSET-TOTAL.bin` (each name cut to 78 characters, so it stays within 200). data_runs
    can total more than `size`, and leave out unrecorded extents; cdexp's sha256 covers `size` bytes. Each run
    costs a raw ticket (about 45 ms locally), so 4096 runs take minutes. Mutation-checked in `tests/test_tools.py`
    and `tests/test_export.py`.
  - **Batch (real-world round 8):** `cdexp_hash_ranges(disk, items, volume, max_seconds)` hashes 1 to 100 items,
    each `{offset, length}` or `{runs}` plus an optional `label` (at most 64 characters, echoed back), through
    the same `_hash_one` as `cdexp_hash_range` (16 recovered files had taken 16 calls). Every item is parsed, and
    the items' total checked against 64 GiB, before anything is read; a malformed one refuses the call, naming
    `items[i]`. A 1-byte read at offset 0 first makes an unknown disk or a locked volume fail the call, not
    each item. A past-end or short item gets its own `error`, never a partial hash. `max_seconds` bounds the
    whole call (`asyncio.timeout` per item on what is left, from `time.monotonic`): an item it cuts short is
    not an error but the first of `not_hashed` (their indexes, from `next_index`). A FATAL cdexp error stops
    with `stopped: "error"`. A runs item gives `runs` as a count, and `size` is given once, so 100 items with
    64-character ASCII labels fit in one page (about 36 KB). An item is started only if a hash-sized placeholder
    fits in `RANGES_ROOM` (`PAGE_BUDGET - 600`, less room for source_waiting since 2026-11-12; measured as the SDK sends it), and an item whose real result is longer (a
    long error) is given back and listed again. Mutation-checked in `tests/test_tools.py`.
  - Windows reserved names (`CON`, `NUL.txt`, COM1-9, LPT1-9, CONIN$, CONOUT$, with any extension, any case) and folder parts ending in a dot or a space are refused in `name` and `folder` on every platform (overnight item e, 2026-12-03: export now runs on Windows).
  - Mutation-checked: removing each of these fails a test in `tests/test_export.py`.
- **Raw reads (cdexp 415b92b):** `cdexp_read_bytes` uses the JSON `bytes` route only (64 KiB, read-only). Longer
  ranges are hashed or exported (above), or searched by `cdexp_search_bytes`, which returns matches, never the
  bytes.
  The hexdump is built here from the bytes, not taken from cdexp's `hex`; other encodings are cut to fit a page
  (`returned`, `cut_to_fit`). `cdexp_read_file` is cut the same way (`_fit_bytes`).
- **udf-history** is offered without its `extract` option, which writes files outside the export root; its
  data_runs go to the range tools instead, as `runs`.
- **Zone of record (owner decision, 2026-10-21): read-only.** Agents see `times` and `cdexp_zone`, but setting a
  zone (POST .../zone, saved to zones.json or `save: false` for the session) is not offered, even memory-only: a
  zone changes how every later FAT/exFAT time reads as UTC, and timeline's conversion. The examiner runs
  `cdexp zone`. Summaries carry `times` only where the raw time misleads (local_times, or a utc of null).
- **Blind examinations:** `CDEXP_MCP_HIDE_SOURCES=1` replaces each disk's source description (a URL that names
  a public case) in `cdexp_list_disks` and `cdexp_disk_info`; the real-world eval harness sets it, after agents in
  three rounds said the URL invited outside knowledge. Since the round 21 review it also hides, in cdexp_disk_info
  and check-image's summary, a split image's part file names (the count and format kept) and an E01's acquirer labels
  (`EVIDENCE_LABELS`: description, case number, evidence number, examiner, notes): in a public case they name it
  (SCHARDT.001, cfreds_2015_data_leakage_pc). Hardware fields (model, serial number) and the stored hashes are
  evidence and stay. Round 24's scorer noted that a public image's stored MD5/SHA-1 (and its acquisition tool and OS)
  is a searchable identifier; decided (2026-10-23) to keep them: agents here have no web access, the hashes are what
  an examiner verifies and reports (a scored answer in one case), and hiding them would be a placeholder over evidence.
  Revisit if an eval agent ever gets web access. The harnesses also run claude with `--setting-sources ""` (no CLAUDE.md or settings file loads;
  checked: the MCP server still works), and the real-world one refuses an OUTDIR inside this repository.
- **Saving a job's results (owner decision, 2026-12-24, by pop-up): "Yes, export folder only".** `cdexp_export_results` saves a
  finished analysis's whole CSV under the export root, never overwriting, logged as the other exports are.
- **Saving a find's list (owner decision, 2026-12-28, by pop-up): "Yes, export folder only".** `cdexp_export_find` saves every match
  of a `cdexp_find` as CSV by the same rules: names and details, never contents. One that cdexp cut off is refused.
- **Still not offered:** cp, collect with an output, and `--extract*`. If one is added, it goes through the same root.
- Index builds write only cdexp's cache, but can be large (~400 MB for a macOS system volume) and
  slow. Analyses write their rows to `CDEXP_CONFIG/gui/results/*.jsonl`, which cdexp removes when it
  exits cleanly.
- Everything read from evidence (names, contents, xattrs, E01 notes) is untrusted data. JSON keeps
  terminal escapes and odd bytes as they are. Mark this data as untrusted in tool output.
- The unlock rate limit (5 failures per volume per minute) is per server process.

## Test data

`AzureVhdExplorer/tests/fixtures/`: `floppy-1440.img.gz` (FAT12), `ntfs-slack.img.gz`,
`ntfs-meta.img.gz`, `apfs-times.tar.xz` and `mac-xattrs.tar.xz`. Each has a `.json` file of
expected values beside it. `tests/gui/sweep.py` drives the GUI end to end.

`tests/conftest.py` also builds these archives at test time:
- `winreg`: a SYSTEM hive with the Hacking Case laptop's time zone values, written by cdexp's
  `tests/hivewriter.py` and run with cdexp's own Python, so this project never imports cdexp;
- `case`: a tar holding the floppy image, for `cdexp_open_inner`;
- `android` and `ios`: a phone's data partition and an iPhone's, with the time zone settings cdexp reads (values
  from cdexp's `tests/test_mobile_timezone.py`, which come from real devices).

The registry tests skip if `hivewriter.py` is missing.
