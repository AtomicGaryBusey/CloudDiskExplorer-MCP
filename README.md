# CloudDiskExplorer-MCP

An MCP server that lets AI agents browse disks and run forensic analyses with
[Cloud Disk Explorer](https://github.com/AtomicGaryBusey/CloudDiskExplorer) (`cdexp`). It drives cdexp's local GUI server over its HTTP
API (`docs/reference/gui-api.md` in the cdexp repository). Disks stay open and their indexes stay
loaded between calls.

**Documentation:** [the guide to this server](https://docs.clouddiskexplorer.app/mcp/) is on
[docs.clouddiskexplorer.app](https://docs.clouddiskexplorer.app), with the guides to Cloud Disk Explorer.
[api.clouddiskexplorer.app](https://api.clouddiskexplorer.app) describes the HTTP API that this server uses.

It reads evidence and never changes it. A few tools write or change state, each gated:

| Tool | What it writes or changes | Gate |
|---|---|---|
| `cdexp_export`, `cdexp_export_range`, `cdexp_export_results`, `cdexp_export_find`, `cdexp_carve` | files and provenance logs in a new folder (`cdexp_carve`: PhotoRec's carved files and cdexp's manifest; its copy of the disk or volume is in cdexp's cache while it runs) | only inside `CDEXP_MCP_EXPORT_ROOT`, a folder a person sets that is private to this account; unset, export is refused |
| `cdexp_case_note`, `cdexp_bookmark` | a line in the open case's examination record, marked as an agent's | only where a person sets `CDEXP_MCP_CASE_WRITE=1`; off by default |
| `cdexp_open_secret_disk`, `cdexp_unlock` | a disk opened, or a volume unlocked, with a secret from 1Password or KeePass | `CDEXP_MCP_SECRET_PREFIX`, and a person's approval of each use, in the system's own prompt |
| `cdexp_clear_jobs` | forgets finished jobs in cdexp's GUI | refused while any job runs or has unread rows, unless asked with `even_unread` |
| `cdexp_cancel_job` | stops a running job | the job's own results are kept as far as it got |
| `cdexp_close_inner` | closes a disk opened inside another | only a transient disk this server lists, never a saved one |
| `cdexp_index_volume`, `cdexp_run_analysis`, `cdexp_open_inner` | cdexp's own index cache, job results, and in-memory disks | cdexp's own files only |

An agent can:
- list saved disks, inspect volumes and build file indexes;
- list, search, read and hash files, including slack and record slack;
- read the registry, the system's time zone, Windows accounts and network settings;
- browse disk images stored as files on a saved disk;
- run cdexp's analyses;
- export files, with a provenance log, but only into a folder a person configured
  (`CDEXP_MCP_EXPORT_ROOT`). Without that folder, export is refused.

- open a disk from a SAS URL, or unlock an encrypted volume, with a secret held in 1Password or KeePass. A person
  approves each use in the system's own prompt, and the agent never sees the secret (see "Secrets" below).

An agent cannot add or remove saved disks, call Azure, AWS or Google Cloud, or choose where files are
written outside the export folder. An image opened inside a saved disk is a temporary disk in memory, never saved to cdexp's
configuration. cdexp still writes its own files: indexes in its cache, and analysis rows under
`CDEXP_CONFIG/gui/results`, which it removes on a clean exit.

## Requirements

- macOS, Linux or Windows 11 (x64 or ARM64). [docs/stable-builds.md](docs/stable-builds.md) says what each named
  build was tested on. Secrets have needs of their own (see "For secrets only" below). On Windows, a
  cdexp older than `9e298b74` (0.1.1 is newer) could hang on its first request.
- Python 3.13 and [uv](https://docs.astral.sh/uv/).
- An installed `cdexp`, from the Cloud Disk Explorer repository (it is not on PyPI). Install its release
  [0.1.2](https://github.com/AtomicGaryBusey/CloudDiskExplorer/releases/tag/v0.1.2) or later, which has every commit that the table below
  named when it came out; this server's release 0.1.1 was tested with it. 0.1.1 works too, and this server's release 0.1.0 was tested with it, but some of its answers are wrong or silent
  ([docs/stable-builds.md](docs/stable-builds.md) names them); cdexp 0.1.0 is too old. A feature added here since can need cdexp's main: the "cdexp versions" table below says which feature needs which
  commit. Set `CDEXP_MCP_CDEXP` to its path (`.venv/bin/cdexp` in its checkout, `.venv\Scripts\cdexp.exe` on
  Windows), or put it on `PATH`.
- For secrets only: someone at the computer, who approves each use in the system's own prompt: macOS, Windows 11 with Windows Hello, or a
  Linux desktop with polkit (release 0.1.1: macOS and 1Password only). And KeePassXC with a database of its own, or
  1Password's `op-agents` (see "Secrets").

## Setup

**To use the server, follow [the user guide](docs/guide/README.md)**: what an agent can and cannot do, set-up of a named
build, settings, tools and export.

**A machine of this project that runs this server for its agents** installs a named stable build, verified, as
[docs/deployment.md](docs/deployment.md) says: two stable checkouts (cdexp and this server, at signed tags), the
server started by its venv's entry point, and the checks after each install or update. What follows is the
development setup, from a checkout of main.

```sh
git clone https://github.com/AtomicGaryBusey/CloudDiskExplorer-MCP.git
cd CloudDiskExplorer-MCP
uv sync
```

Register the server with Claude Code (user scope, so every project can use it):

```sh
claude mcp add --scope user clouddiskexplorer \
  -e CDEXP_MCP_CDEXP=/path/to/CloudDiskExplorer/.venv/bin/cdexp \
  -- uv run --directory /path/to/CloudDiskExplorer-MCP clouddiskexplorer-mcp
```

On Windows, in PowerShell (a backtick continues a line there; or give it all on one line, which also works in cmd).
Naming uv by its full path (winget puts it in `%LOCALAPPDATA%\Microsoft\WinGet\Links\uv.exe`) starts the server
whatever PATH Claude Code was launched with:

```powershell
claude mcp add --scope user clouddiskexplorer `
  -e CDEXP_MCP_CDEXP=C:\path\to\CloudDiskExplorer\.venv\Scripts\cdexp.exe `
  -- C:\path\to\uv.exe run --directory C:\path\to\CloudDiskExplorer-MCP clouddiskexplorer-mcp
```

Then `claude mcp get clouddiskexplorer` should say Connected. Any other MCP client can run the same command over
stdio.

A person adds disks with the cdexp CLI or GUI, for example `cdexp add web01 /cases/web01.vhd`, or
`cdexp azure open ...`. Agents then use the saved names. This server never accepts a URL or a local
path for a disk, so it never holds a SAS URL. The one path it takes is the path of an image file *on* a
saved disk, for `cdexp_open_inner`.

## Configuration

| Variable | Meaning |
|---|---|
| `CDEXP_MCP_CDEXP` | Path of the `cdexp` executable (default: `cdexp` on `PATH`) |
| `CDEXP_ALLOW_SLEEP` | `1` lets the computer go to idle sleep during long work. By default, macOS and Windows are kept from it while a call works for more than a minute. From mcp-stable-20261230d |
| `CDEXP_CONFIG`, `CDEXP_CACHE` | Passed through to cdexp: its saved disks and keys, and its caches and indexes |
| `CDEXP_MCP_EXPORT_ROOT` | An existing folder, by absolute path, that `cdexp_export`, `cdexp_export_range`, `cdexp_export_results`, `cdexp_export_find` and `cdexp_carve` may write into. Unset (the default): export is off |
| `CDEXP_MCP_STATE_DIR` | A folder, by absolute path, for the record of the job numbers given out (`job-numbers.sqlite`), so that no two servers give one job ID. Default: `.clouddiskexplorer-mcp` in the home folder. A folder that is not there is made, but not the ones above it. As with the export root, no other account may be able to change it. cdexp is not started where it cannot be written, or where it is damaged: it is never begun again by itself, as the numbers given out would not be known. Then name a new folder here for all servers. Do not delete the record, and give all servers the same folder |
| `CDEXP_MCP_CARVE` | `1` turns on `cdexp_carve` (PhotoRec under the export root). Unset or anything else (the default): carving is refused |
| `CDEXP_MCP_SECRET_PREFIX` | The start every usable reference must have, for example `op://VAULT/cdexp-` (1Password) or `keepass://cdexp-` (KeePass). Unset (the default): secrets are off |
| `CDEXP_MCP_OP` | Path of `op-agents` (default `~/.local/bin/op-agents`) |
| `CDEXP_MCP_KEEPASS_DB`, `CDEXP_MCP_KEEPASS_KEY` | Full paths of a KeePass database kept for these secrets alone, and of the key file that opens it without a password (readable by you only) |
| `CDEXP_MCP_KEEPASS_CLI` | Full path of KeePassXC's `keepassxc-cli`. Default: its usual places on macOS and Linux; needed on Windows |
| `CDEXP_MCP_CASE_WRITE` | `1`: agents may write notes and bookmarks into the open case's examination record (`cdexp_case_note`, `cdexp_bookmark`), each marked as an agent's. Unset (the default): they may only read them (`cdexp_case_notes`) |
| `CDEXP_MCP_HIDE_SOURCES` | `1`: blind examinations. Each disk's source description (a URL that can name a public case), the names of an image's own files (a split set's parts, a VMDK's extents, a VHD Set's current file), an image's acquirer labels (case and evidence numbers, examiner, notes, the acquisition command) and parent image names are replaced by placeholders in every result and error. Hardware fields and stored hashes stay |

To turn export on, add `-e CDEXP_MCP_EXPORT_ROOT=/cases/exports` to the `claude mcp add` command above, and for
secrets `-e CDEXP_MCP_SECRET_PREFIX=op://VAULT/cdexp-`.

## Tools

| Tool | What it does |
|---|---|
| `cdexp_server_info` | cdexp version and limits |
| `cdexp_list_disks` | Saved disks, by name, and the temporary disks opened with `cdexp_open_inner` (`transient`) |
| `cdexp_disk_info` | A disk's image type and volumes (label, filesystem, encryption, indexed, and with cdexp 71a30f1a+ the problems its index noted). `journal_warning` first where an XFS or ext volume was not unmounted cleanly: its listing can lack most of its files. The same warning then leads the volume's index, triage and find answers, is in every other listing of it, and is the first flag of `cdexp_flagged` |
| `cdexp_index_volume` | Build a volume's index (a background job) |
| `cdexp_ls` | List a directory, paged; `deleted`: include, exclude or only |
| `cdexp_stat` | All metadata for one entry |
| `cdexp_find` | Search a volume by name pattern and `with_` properties (extended attributes, odd 8.3 names, truncated times, ...), by `deleted`, `under` a folder, `kind` and `exclude`; paged or counted |
| `cdexp_read_file` | Read part of a file or NTFS stream; text is decoded (UTF-8, UTF-16, cp1252), binary comes as base64, or ask for hex or a strings view; `variant` reads slack, record slack, raw data past the valid length, ... |
| `cdexp_read_bytes` | Raw bytes at a byte offset of a disk or a volume (up to 64 KiB; a hexdump up to 4 KiB): partition tables, boot sectors, unallocated space. Every volume tool also takes `at:OFFSET` for a file system the partition table does not list |
| `cdexp_volume_info` | What a volume records about itself, without an index: serial and labels, UUIDs, what formatted and last wrote it and when, last mount path, dirty flags, hidden sectors; notes on what disagrees (formatted elsewhere, an edited boot sector). FAT, exFAT, NTFS, ext, XFS, UDF, ISO 9660, HFS+, APFS |
| `cdexp_case_notes` | The notes and bookmarks in the open case's examination record (cdexp `case notes`), without the chain's hashes or the examiner's machine. Not shown in a blind examination |
| `cdexp_case_note`, `cdexp_bookmark` | Add a note, or a bookmark of one entry (with its sha256 if asked), to the open case's record, marked as an agent's. Off unless `CDEXP_MCP_CASE_WRITE` is set; a line cannot be taken back |
| `cdexp_zone` | The zone of record behind entries' `times` (each time in UTC and local, with its basis), read-only: setting one is the examiner's, with `cdexp zone` |
| `cdexp_triage` | A first look at an indexed volume in one call: counts and sample paths for each anomaly the index shows (NTFS metadata; truncated timestamps on any filesystem), the deleted entries, and the analyses to run next |
| `cdexp_read_files` | Read the start of up to 100 files at once, each with its own error |
| `cdexp_file_types` | What up to 100 files really are, from their first bytes, and whether their extension agrees (`mismatch`): an Office document named `.amr` or `.txt`. Items are indexed paths or raw offsets (fat-orphans' `data_offset` with `length`, udf-history's first run) with a recovered `name`. With cdexp `a21ac27`+, a path item gives cdexp's `file_type` and `type_mismatch`, with this server's result under `signature` and `agree` as a cross-check; raw items always use this server's detection. About 60 types, with the bytes matched (`matched`) as evidence; OOXML and OLE2 Office subtypes from the ZIP's `[Content_Types].xml` and the compound file's root streams. Reads 4 KB, a ZIP's headers up to 64 KB, an OLE2 directory up to 1 MiB; raw reads need cdexp `415b92b` |
| `cdexp_match_hashes` | Files with the same SHA-256 across up to four analyses' rows (fat-orphans, udf-history): the same document recovered from two media; also where given hashes occur. A match of empty files, of files of zeros only (up to 64 MiB), or of a deleted file's overwritten bytes is marked and not counted as one file on two media |
| `cdexp_owner` | Which file's data covers each of up to 1,000 byte offsets (search hits, unreadable sectors, a carved range): path, stream, deleted, offset in the file; a deleted FAT/exFAT file whose clusters were reused comes back `claimed` beside the file that holds them now; `recovered` (a fat-orphans or udf-history job) also lists the recovered files whose data covers each offset |
| `cdexp_search_file` | Find text in one file (a log, a hive, a pagefile): byte offsets and context, in UTF-8 and UTF-16LE; `pattern` can be a list of up to 64 literals, each match saying which (`pattern_index`); bounded by `max_seconds` (default 300), with what was decided by then |
| `cdexp_search_bytes` | Find text in the raw bytes of a whole disk or volume, outside files too (free space, unpartitioned space, a reformatted area, deleted directory records): absolute byte offsets and context, in UTF-8 and UTF-16LE, up to 16 GiB a call; `next_start` and `resume` go on after `max_matches`, `max_seconds`, the page or the range's end, each match reported once; `align` keeps only matches at a multiple of it (sector or cluster starts), `count_only` returns counts per encoding in place of matches, and where the first 20 start (`first_offsets`); `pattern` can be a list of up to 64 literals (`pattern_index`), with all of the above. A range over 4 GiB is refused, with a time estimate and what `max_seconds` would cover, and a `confirm_cost_token`; only that token, passed as `confirm_cost`, starts it (`true` does not) |
| `cdexp_search_files` | Find text in many files at once, selected as `cdexp_find` selects them (`name`, `under`, `deleted`, `exclude`; files only): the files with matches, the files skipped and why, and `next_offset` to continue when a cap (`max_files`, `max_total_matches`, `total_max_bytes`, the page) stopped the run; `pattern` can be a list of up to 64 literals (`pattern_index`) |
| `cdexp_hash_files` | MD5, SHA-1 and SHA-256 of whole files; `data_is` marks those that are only zeros, or empty |
| `cdexp_hash_range` | MD5, SHA-1 and SHA-256 of a raw byte range of a disk or volume (a file carved by offset and size, a partition), up to 64 GiB, no index needed. `short` says when the range runs past the end; a range not read to its end within `max_seconds` fails, never giving a partial hash. Or `runs` (`OFFSET+LENGTH;...`, as udf-history's `data_runs` give them, at most 4096): a file in several pieces, read in that order and hashed as one; each run must be read whole |
| `cdexp_hash_ranges` | `cdexp_hash_range` for 1 to 100 ranges in one call (the files `fat-orphans` or `udf-history` recover): each item `{offset, length}` or `{runs}`, with an optional `label` given back. Each item has its hashes or its own error, never a partial hash; at most 64 GiB in all. When `max_seconds` (for the whole call) or the page budget stops it, the items not hashed are listed from `next_index` |
| `cdexp_open_inner`, `cdexp_close_inner` | Browse a disk image stored as a file on a saved disk (a VM's VMDK, VHD or VHDX, an E01 in a case folder) as a temporary disk, never saved. VMDK means monolithicSparse or streamOptimized; split or flat VMDKs, VMDK snapshots, QCOW, VDI and AFF are refused by name (cdexp 2ecf682+, VMDK 5eb7a61+) |
| `cdexp_timezone` | The time zone the system was set to, with UTC offsets: Windows registry, Unix zoneinfo, iOS and Android settings, exFAT timestamp offsets (cdexp ff8be84+) |
| `cdexp_system` | Each Windows installation on a volume: version, install date, last shutdown and logon, profiles, installed programs; a macOS or Linux system's identity where cdexp reads it |
| `cdexp_usb` | The USB storage devices that each Windows installation recorded: serials, first and last use, drive letters, volume names, and which user's Explorer mounted them |
| `cdexp_registry` | A registry key of a hive file: subkeys, values and last-write times, transaction logs replayed (cdexp ff8be84+) |
| `cdexp_accounts` | Windows local accounts and groups from each SAM hive: SIDs, last logon, logon counts, flags, groups, password hint. Password hashes are never read (cdexp 2f45384+). A list cut to fit a page is read on with `section` and `offset` (`rest_calls`) |
| `cdexp_network` | Windows computer name, domain, adapters (addresses, DHCP leases, DNS), remembered networks with gateway MACs (cdexp 2f45384+); a Linux root's host name, interfaces, DHCP leases, resolvers and hosts (cdexp 4256777+) |
| `cdexp_open_secret_disk` | Open a disk whose SAS URL is in 1Password or KeePass, held by cdexp in memory only. Each use is approved in the system's own prompt (needs cdexp's `transient-disks`) |
| `cdexp_unlock` | Unlock a BitLocker, LUKS, FileVault, ZFS or archive volume, or a whole encrypted image (an Apple disk image, a LUKS qcow2, an AFF4 container: by password, or by the certificate's private key with method `image_keyfile`), with a key in 1Password or KeePass, held in memory only. Each use is approved in the system's own prompt (needs cdexp's `unlock-unsaved`) |
| `cdexp_export` | Copy files or folders into the export folder a person configured, with a provenance log (see below). Off unless `CDEXP_MCP_EXPORT_ROOT` is set |
| `cdexp_carve` | Carve files by their contents with PhotoRec (cdexp `stable-20261218`+), from a whole disk or one volume, into a new folder under the export root: the request recorded in both provenance logs before cdexp is asked (one after the other: where the second append fails, the request stays in the first alone and is not sent), the job or outcome after it, each carved file with its hashes and how the job ended as best-effort records; each carved file is hashed again and compared with cdexp's manifest (`carve_check`); cdexp checks the folder before and after PhotoRec, which works in a private folder of cdexp's cache and never writes in it; the job fails where the copy of the disk or volume does not fit there. Off unless `CDEXP_MCP_EXPORT_ROOT` is set and `CDEXP_MCP_CARVE` is `1` |
| `cdexp_export_range` | Write a raw byte range of a disk or volume (a carved file), or `runs` as `cdexp_hash_range` takes them (a recovered file in several pieces), as one file into a new export folder, with the same provenance log and the same rules (see below). Off unless `CDEXP_MCP_EXPORT_ROOT` is set |
| `cdexp_export_find` | Save everything a `cdexp_find` matches as one CSV file (names, sizes, times and the other fields; never contents) into a new export folder, by the same rules. A search cut off (at 200,000 matches; at 5000 on a cdexp before `41d1243c`) is refused. Off unless `CDEXP_MCP_EXPORT_ROOT` is set |
| `cdexp_export_results` | Save all rows of a finished analysis as one CSV file into a new export folder, with the same provenance log and the same rules (see below). Off unless `CDEXP_MCP_EXPORT_ROOT` is set |
| `cdexp_decode_text` | Decode encoded text found in evidence (base64, base64url, URL, hex, quoted-printable), locally, given as text or taken from a job's own row by a short piece of it; the output is marked untrusted |
| `cdexp_decode_time` | Raw timestamps from evidence bytes (FILETIME, Unix, HFS+, Cocoa, WebKit, FAT/DOS) as RFC 3339 |
| `cdexp_run_analysis` | Start an analysis: `check-volume`, `check-times`, `journal`, `logfile`, `dedup`, `mlog`, `index-slack`, `timeline`, `diff`, `check-archive`, `collect` (dry run), `pageranges`, `check-disk`, `check-image` |
| `cdexp_analysis_help` | One analysis kind's options, file systems and result formats (kept out of `cdexp_run_analysis`'s description, which a client cuts at about 2 KB) |
| `cdexp_job_status`, `cdexp_list_jobs`, `cdexp_cancel_job` | Follow, list and cancel background jobs |
| `cdexp_clear_jobs` | Clear cdexp's finished jobs and their stored results (running ones are kept), and what this server kept of them; refused while results are unread (unless `even_unread`) or an export or index build is still followed |
| `cdexp_job_results`, `cdexp_job_result_text` | An analysis's rows (paged), or its output in a CLI format |

Typical flow: `cdexp_list_disks`, then `cdexp_disk_info`, then `cdexp_index_volume` with
`wait_seconds`, then `cdexp_triage` for a first look and `cdexp_timezone` so that local times read
right, then `cdexp_ls`, `cdexp_find`, `cdexp_read_file`, `cdexp_registry`, or an analysis.

Every page of entries or rows is capped at about 40 KB of text as it is sent, as well as by count.
`next_offset` continues where the page stopped.

Lists inside one answer are cut too, with their count, and each is read on with an option of its own: `section` and `offset`
(`cdexp_accounts`, `cdexp_system`), `group_offset` (`cdexp_match_hashes`), `runs_offset` (the runs of a `recovery-map` job that no carved
file covers, in `cdexp_job_results`), `text_offset` (a long case note), and `subkey_offset`, `value_offset` and `value_data_offset`
(`cdexp_registry`).

## Export and provenance

`cdexp_export` runs cdexp's own export job, the one behind the GUI's Export button:
- names from the evidence are sanitized;
- existing files are never overwritten (a second copy gets a suffix such as ` (ref 266)`);
- NTFS alternate data streams are written beside their files as `NAME[STREAM]`;
- the job stops before the examiner's disk fills.

The agent names only a relative folder inside the root, and each export gets a **new** folder of its own:
- a folder that exists is refused, also when it differs only in case where the file system folds case (macOS and
  Windows by default; on Linux `Case1` and `case1` are two folders, each with its own log);
- so is one inside an earlier export's folder;
- absolute paths, `..`, names starting with a dot, symbolic links (and on Windows junctions), names Windows reserves
  (`CON`, `NUL.txt`, `COM1`, ...) and names ending in a dot or a space are refused too, and on Windows names holding
  any of `< > " | ? *` and a folder's short name (`LONGNA~1`);
- the default is a new folder named after the disk, volume and UTC time.

Exported evidence can hold files named like the log or the manifest. Because folders are never reused, those
files can never stand in for either. Two exports started at once into one folder cannot both begin.

Each export folder holds:
- `cdexp-manifest.csv`, cdexp's manifest: one row per file, with its hashes and timestamps;
- `cdexp-mcp-provenance.jsonl`, the provenance log. It is created before cdexp starts, so an evidence file of
  that name gets a suffix. Each export also appends its records to `.cdexp-mcp/cdexp-mcp-provenance.jsonl`
  in the root, where cdexp never writes, so that log traces every export. An export takes
  other accounts' access to that log away where it finds any, and says so.

The log has these kinds of JSON line:

| Record | Contents |
|---|---|
| `export_request` | in the root's log only, written before cdexp is asked for the export: the time, the `purpose`, the request and the folder. An export that cannot be recorded so is not started. With nothing after it for that folder, the server was killed as the export began: the folder can hold files that no log lists |
| `export` | job, start time, the agent's stated `purpose`, the request (disk, volume, paths, recursive, deleted), the folder, the disk's source, the image details (type, size, and an E01's case details and stored hashes), the volume (label, filesystem, offset), the cdexp and server versions, and the examiner machine and account |
| `file` | one per file: file name; source (image, disk, volume, path, ref, deleted); destination; bytes; MD5, SHA-1 and SHA-256 as cdexp wrote them; `check`, a re-hash of the written file by this server (`verified: true` when all three hashes and the size match; only files inside
the export's folder are read); cdexp's notes (EFS ciphertext, WOF decompressed); and `metadata`, the entry's full file-system metadata as `cdexp_stat` gives it (all timestamps, $FILE_NAME times, attributes, owner, streams) |
| `end` | status, cdexp's message and per-file errors, files logged, files verified, end time. The status is `done_with_gaps` when cdexp's "Exported N of M" count differs from the files logged, and `provenance_error` when following the job failed |

Records are written as each file is copied and flushed to disk. A log with no `end` record belongs to an
export that was interrupted, for example when the server was killed. The log is ASCII: names keep their
escapes, so reading it in a terminal cannot run control sequences hidden in them. Files are mode 0600 and folders
0700 on macOS and Linux; on Windows each folder and file this server makes gets a private access list (you, SYSTEM
and Administrators, nothing inherited), as cdexp gives its own private files, and what cdexp's export writes inside
such a folder inherits it.

`cdexp_export_range` writes a byte range (for example a document carved by offset and size, which has no
indexed file), or a list of runs joined in order (`runs`, for example udf-history's `data_runs`), as one file,
in a new folder made by the same rules, and logs it the same way:
- the file is `DISK-VOLUME-OFFSET-LENGTH.bin` (`DISK-VOLUME-runs-FIRSTOFFSET-TOTAL.bin` for runs), or the
  agent's `name`. A name is refused, never altered, unless
  it holds only letters, digits, `.`, `_`, `-` and spaces, does not start with a dot or end in a dot or space,
  and is not the log's or the manifest's name;
- it is created new (`O_EXCL`; on Windows by handle inside its folder), mode 0600 (on Windows the private access
  list), and flushed to disk; the hashes are computed as it is written;
- the `export` record has the purpose, the requested range, the image and volume details, the versions and
  the examiner; the `file` record has the source range (or every run, in order, and their total) and the disk's size, the bytes written, the
  destination, the hashes, `check` (a re-hash of the written file) and `short` when the range ran past the end;
  the `end` record has the status (`done`, `not_verified` or `failed`), any error, and the bytes written;
- runs must each lie inside the disk or volume and be read whole: one past the end is refused before
  anything is made, and one that ends short fails the export. Runs that share bytes are allowed, and
  `overlapping_runs` in the result and the records says so;
- it runs within the call, up to `max_seconds` (300 s by default, at most an hour, for all the runs
  together). A failure leaves the partly written file in place, and the error and the `end` record name it.

Exported files are evidence. Treat them as possibly malicious, and never run them.

`cdexp_export_results` writes a finished analysis's complete results as one CSV file, in a new folder made by the same
rules, and logs it the same way (the `export` and `file` records name the job, its analysis, options and row count):
- the CSV is cdexp's own. A text cell that starts with `=`, `+`, `-`, `@`, a tab, a carriage return or `'` has one `'`
  put in front, so that a spreadsheet does not run it as a formula; take off the first `'` for the exact value;
- the rows in the file are counted and compared with the job's own count, and the written file is hashed again;
- text the server hides (a secret in use; in a blind examination, the disks' sources) is replaced in the file too;
- a cancelled job's file holds only the rows it kept, and the result and the log say so.

`cdexp_export_find` does the same for everything that a `cdexp_find` matches, one line for each entry, with these differences:
- the CSV is this server's own, with the same `'` before what a spreadsheet would run. A name with characters that hide or
  reorder text has its escaped form beside it (`path_display`), and FAT times say in the file that they are local, not UTC;
- a search that is cut off makes no file: narrow it, and save the parts. That is one of more than 200,000 matches, or of more than 5000 where
  cdexp gives no further pages: before `41d1243c`, and for a search by contents (`types`) or by what inodes hold (some of `with_`);
- what `cdexp_find` says about the search, such as a folder that could not be read, is in the result and the log
  (`search_notes`), not in the file.

## Secrets

SAS URLs and keys stay in 1Password (or KeePass); neither the agent nor cdexp's configuration ever holds them.

1. A person stores the secret in a 1Password vault (`--vault`), in a terminal:
   ```sh
   uv run --directory ~/CloudDiskExplorer-MCP clouddiskexplorer-mcp store-secret cdexp-disk1
   uv run --directory ~/CloudDiskExplorer-MCP clouddiskexplorer-mcp store-secret cdexp-disk1-bek --file disk1.BEK
   ```
   The first command asks for the value twice, without showing it. The second stores the file's bytes as base64.
   The value goes to `op-agents` on its standard input, in an item template, never on a command line. Both print
   the reference to give the agent, for example `op://VAULT/cdexp-disk1/password`.
2. The agent calls `cdexp_open_secret_disk` or `cdexp_unlock` with that reference and a purpose.
3. The server shows the system's own prompt with the operation, the reference and the agent's stated purpose.
   (Release 0.1.1 has the macOS one alone, and no KeePass.)
   - On macOS, a dialog, where **Deny** is the default button.
   - On Windows 11, Windows Hello: the person gives their PIN, finger or face. `CDEXP_MCP_OP` must be set to a full path.
   - On a Linux desktop, polkit: the person gives their account's password. An administrator first installs the policy
     file that `clouddiskexplorer-mcp polkit-policy`, run as the server's account, prints. An account with no password,
     and a server started over SSH, are refused.
   - If nobody answers within two minutes, that counts as a Deny. On Windows the prompt stays on the screen: cancel it.
     Until then, no new one is shown. On Linux, a prompt can be there when a locked screen is unlocked, from a request that
     has ended: cancel it too.
   - After a Deny, no new dialog appears for 30 seconds, so prompts cannot be repeated to wear a person down.
   - The model cannot see or answer the prompt, and no MCP client setting or hook can answer it either. It guards against
     the agent, not against a hostile program of the same account, which could show a false prompt or run `op-agents` itself.
4. Only after the approval does the server read the secret with `op-agents read`. It passes the secret to cdexp in a
   request body over the local, token-protected API. The secret is never on a command line, and the server
   removes it again from anything cdexp answers.
5. cdexp holds the secret in memory only. The disk is transient (`cdexp_close_inner` closes it), an unlock is not
   saved, and after cdexp restarts both need a new approval. With a cdexp before `92823d08` (0.1.0 and 0.1.1 too), files can
   hold part of a disk's link: see [cdexp versions](#cdexp-versions).

A KeePass database can take 1Password's place: the reference is then `keepass://[GROUP/]ENTRY/FIELD`, and KeePassXC's
`keepassxc-cli` reads it. Keep a database for these secrets alone: its key file opens it, so a program that can read both
files has every secret in them. `store-secret` stores in 1Password only; add a KeePass entry in KeePassXC itself.

References outside `CDEXP_MCP_SECRET_PREFIX` are refused before any dialog, so an agent cannot reach other
secrets in the vault. Someone must be signed in at the computer's own screen.

## Security model

- **The session token.** cdexp prints the GUI server's token on the child's stdout. The token stays
  in the server's memory only: it never appears in tool results, errors or logs. httpx request logging
  is silenced, because request URLs carry download tickets.
- **Error messages** are cdexp's own, already scrubbed of SAS tokens, and are passed through unchanged.
  Transport errors are reported by type only.
- **Evidence is untrusted.** Every result read from a disk carries an `_untrusted` note. File names
  and contents can hold terminal escapes or text written to look like instructions.
- **Export** writes only inside `CDEXP_MCP_EXPORT_ROOT`, which only a person can set, and is off without it.
  Every file it writes is in the provenance log.
- **The case record** is the examiner's. Agents read its notes and bookmarks; they write to it only where a
  person set `CDEXP_MCP_CASE_WRITE`, and every line they write starts with a mark saying an agent wrote it.
- **Secrets** are named by reference, approved per use by a person at the computer, in the system's own prompt, and held by cdexp in memory only.
- **Analysis options** are allowlisted per kind. This server refuses:
  - options that write files (`extract*`, `output`);
  - `collect` without `dry_run`;
  - `journal` rules from a file;
  - `diff` and `check-times --also` sources that are not saved disk names.
- **Error text** has control and format characters escaped (ESC, NUL, bidi overrides), since it carries
  no untrusted label. Search previews escape them too.
- **Temporary disks only.** `cdexp_close_inner` removes a disk only if cdexp lists it as transient and no
  saved disk shares its name. cdexp's delete route also removes saved disks, and saved disks are a
  person's to remove.
- **Lifecycle.** The server stops its cdexp gui when stdin closes, and on SIGTERM, SIGHUP or SIGINT. With
  cdexp ff519d1 or later it also stops when the server is killed outright, because cdexp watches a pipe
  only the server holds. Job IDs (`30841234512345678901234567890123-3`) name the cdexp process that ran them, so an ID from before a
  restart, of cdexp or of this server, is refused instead of naming a different job. If cdexp itself exits, the next call starts it again:
  its jobs' results are gone, and `cdexp_list_jobs` and `cdexp_flagged` name them under `lost_jobs`.

## cdexp versions

The server reads `features` from cdexp's `/api/info` and says plainly when a tool needs a newer cdexp.
[docs/stable-builds.md](docs/stable-builds.md) gives, for each named build, the cdexp commit it was tested with.

| Feature | Needs cdexp |
|---|---|
| Browsing, reading, analyses, jobs | any build with the GUI API |
| Stopping cdexp even when the server is killed (`--exit-on-stdin-eof`) | `ff519d1` |
| `cdexp_find` `utc_offset` and `with_: ["mixed-utc-offsets"]` (exFAT times by UTC offset) | `d9a71cf` (refused on older builds, which would ignore it) |
| `deleted`, `under`, `kind` and `exclude` applied before find's 5000-match limit | `c5b40e0` (older builds: filtered here, flagged `incomplete`) |
| `cdexp_timezone`, `cdexp_registry` | `ff8be84` (`dad5f6e` for hives outside `/Windows`, `2ecf682` for `location`, `e76ee55` for iOS and Android) |
| `cdexp_open_inner`, `cdexp_close_inner` | `2ecf682` (`5eb7a61` to open VMDK monolithicSparse and streamOptimized) |
| `cdexp_accounts`, `cdexp_network` | `2f45384` |
| `cdexp_export` | any build with the GUI API (the export route) |
| `cdexp_export` `cut_short` (copies of files that their archive ends inside) | `3dcd0d00` (feature `export-cut-short`) |
| `cdexp_export` `not_whole` (every copy known not to be the whole file, with cdexp's reason) | `7936bf6d` (feature `copies-not-whole`) |
| `cdexp_volume_info` | `558571e` (feature `volume-metadata`) |
| `journal_warning` on XFS, and with figures on ext; `problems` of an index | `71a30f1a` (features `journal-not-replayed` and `index-problems`; before it, ext's warning alone, from `cdexp_volume_info`, `cdexp_index_volume` or `cdexp_triage`) |
| `journal_warning` by cdexp's own verdict for each volume (true, false, or not known, which warns too); without it, by its words | `4c822ad3` (feature `journal-verdict`) |
| `journal_unknown`: an indexed ext or XFS volume whose index does not say what its journal holds, until `cdexp_volume_info` or a rebuilt index has said | `71a30f1a` (feature `index-problems`; said of an index built before `4c822ad3`) |
| `journal_lost` first on a `journal` (NTFS), `logfile`, `ext-journal`, `ext-deleted` or `xfs-log` job, and with `c7b57d85` on a `check-times`, `recycle-bin` or ReFS `journal` one, with `da1fcc66` on a `burns` one: some of the journal lies on sectors that the image's acquisition could not read, so what it recorded there is missing (with `1b7eac5b`, another copy's journal in `check-times` too, and a finding that rests on a missing record is then a note, not inconsistent) | `6503d784` (no feature; an older one says nothing) |
| a live JFFS2 file with a lost or damaged node says so (`entry_note`; `damage_passed` where it is read, hashed or searched; `not_whole` in an export); an older one gives it with older bytes or zeros and no word | `8e198892` (no feature) |
| a FAT file whose 8.3 entry was overwritten is said to be so (`entry_note`), not listed as an empty file of 1980; an entry's note is given on every file system | `cccf4f2e` (no feature) |
| `names_lost_warning`, `names_lost_unknown`: names that a FAT or exFAT folder lost with its last sector can be missing from every listing; an older cdexp says so in check-volume alone | `cccf4f2e` (no feature) |
| HFS+ files keep their size and contents where the volume's attributes file is damaged, with an `entry_note` (an older one gives every such file as empty, with an empty file's hash) | `900dd255` (no feature) |
| `left_out` of an export: entries below its folders with no contents to copy, counted by kind; one asked for by its own path is in `not_exported` with the reason | `0ec24076` (`export-left-out`; before it, `nothing_from` alone tells of a path) |
| a file on ext whose inode reads as zeros: listed with its name's `kind` and an `entry_note` that nothing else of it is known; reading, hashing or exporting it is refused (UFS, EROFS and QNX too) | `4209abdd` (no feature; an older one lists it as `other`, 0 bytes, and gives it as an empty file) |
| `journal_unsure`: whether the volume's journal holds changes that are not in place cannot be told, since some of it lies on sectors that the image's acquisition could not read (also of a replayed view made from it) | `35ad9518` (no feature; an older one can call such a volume clean) |
| `list_unread_warning`: folders, inodes, maps or the MFT that a volume's list of files was made from lie on sectors that the image's acquisition could not read, so files can be missing; `list_unread_unknown` where the index was made before cdexp looked, until it is built again | `d94194c1` (feature `index-never-read`; before it, nothing says so) |
| `replayed_volume` beside `journal_warning`: the view of an ext3 or ext4 volume (with `43e68b59`, an XFS version 5 volume too, and with `e1ed4d18` one of version 4; with `9256c676`, feature `replayed-fast-commits`, ext4's fast commits are in it; with `69e06b41`, feature `replayed-btrfs`, a Btrfs volume) with its journal replayed (`LABEL@replayed`), and `replayed_note` on what is read from it | `4c15fc47` (feature `replayed-view`) |
| `source_changed`, first on a job, on every page of its results and in `cdexp_flagged`: the disk's source changed after it was opened; `source_reads` on a job that has ended | `4ba7956a` (feature `source-reads`; with an older build a change of a local image is not noticed); `b9562348` (feature `result-source-changed`): a job's results say it by themselves, and a job on a local image that changed reads its index (before, an empty one: 0 rows) |
| `source_changed`, first in `cdexp_disk_info`, the hash tools, `cdexp_export_range` and `cdexp_export_find`, and in the logs of the last two; first in every other answer that is read from a disk (a listing, a search, a file) | `245a6e63` (feature `disk-source-changed`) |
| `only_zeros_shown` and `only_zeros_rows` for recovered files of every kind that says it, not ext-deleted alone | `f37183e2` (feature `only-zeros`) |
| `cdexp_run_analysis` diff `under`, `exclude`, `deleted`, `hash`, labels, and moves | `350fb7d` (feature `diff-filters`; refused on older builds, which would ignore them) |
| `cdexp_owner`, `cdexp_run_analysis` kind `owner` | `7c35fa8` (feature `owner`) |
| `cdexp_run_analysis` kind `recycle-bin` (INFO2 and `$I` records) | `6eef35f` (feature `recycle-bin`) |
| check-disk naming an earlier file system's boot sector, with the `at:OFFSET:SIZE` volume that opens it | `438705b` (no feature flag; older builds call it unexplained) |
| `cdexp_owner` on UDF naming the volume's structures and the space bitmap's free blocks | `be4abec` |
| `cdexp_owner` `cluster` (FAT/exFAT cluster numbers); `cdexp_volume_info` FAT and exFAT layout offsets | `1ffcf63`, declared `owner-cluster` in `cda2cb9` (refused without it: an older build reads the numbers as byte offsets) |
| fat-orphans searching clusters an overwritten FAT marks with impossible values, and accounting for FSInfo's free count | `a94d12c` |
| `cdexp_system` (Windows product, owner, install date, last shutdown, installed programs) | `e1d0b27` (feature `system`) |
| `cdexp_run_analysis` kind `evtx` (Windows event logs, filtered by ID, provider and time) | `d68dcbd` (feature `evtx`) |
| `cdexp_find` `created_after`, `created_before`, `modified_after`, `modified_before` | `aebe4e8` (feature `find-times`; refused on older builds, which would ignore them) |
| kinds `browser-history` (`593f0bd` adds IE WebCacheV01), `lnk`, `jumplists`, `shellbags`, `exif`, `prefetch`, `execution`, `logins`; `cdexp_usb`; Linux accounts; ext `owner` | `680e986`, `4256231`, `eb3e5a3`, `ab27b9e`, `0751703`, `40edaca` (each refused unless its feature is declared) |
| prefetch `name` (executable name patterns: only their .pf files are read); exif with no `path` (every file the index names as an image), with progress and cancel | `f0b1ecb` (features `prefetch-names`, refused without it: an older build reads every file; `exif-default-path`, without it exif still needs a path) |
| kinds `ext-deleted`, `ext-journal` (deleted ext inodes; what the jbd2 journal holds) | `a91f4c8` (features of the same names) |
| kind `text-logs` (Linux syslog, auth.log, Apache in UTC, with each syslog line's year source) | `1781389` (feature `text-logs`) |
| kind `doc-meta` (Office documents' own properties: OLE property sets and OOXML docProps) | `5c37dfc` (feature `doc-meta`) |
| doc-meta `by_content` (under the folders in `path`, also files whose first bytes are OLE or OOXML: renamed documents) | `45f7359` (feature `doc-meta-by-content`; refused without it: an older build ignores it and selects by name) |
| doc-meta `recovered` (true: also the documents only the volume's recovery finds: fat-orphans, udf-history, ext-deleted) | `0fac667` (feature `doc-meta-recovered`; refused without it: an older build ignores it) |
| kind `search-index` (the Windows Search index, Windows.edb: files, Outlook mail, IE history, Sticky Notes and offline files it recorded, deleted ones too; `path`, `stores`, `grep`, `text`) | `dfab82f` (feature `search-index`) |
| kind `explorer` (each user's Explorer lists in NTUSER.DAT: WordWheelQuery searches, TypedPaths and TypedURLs, RunMRU, RecentDocs, OpenSavePidlMRU, LastVisitedPidlMRU, the disc burning setting; `path`) | `92f3e86` (feature `explorer`) |
| kind `sticky-notes` (Sticky Notes' StickyNotes.snt, live and deleted notes; not Windows 10's later plum.sqlite; `path`) | `23b0a1d` (feature `sticky-notes`) |
| kind `google-drive` (Google Drive 1.x and Backup and Sync, not DriveFS: sync_log.log events and snapshot.db / sync_config.db rows, live, older copies and deleted; `path`, empty for every user's Drive folders) | `8ef887f` (feature `google-drive`) |
| kind `free-search` (ext2/3/4: a keyword search of only the blocks the bitmaps mark free; `text`, `hex`, `ignore_case`, `max_bytes`; at most 10,000 hits); from cdexp `a9928b42` (feature `free-search-ntfs-fat-exfat`) on NTFS, FAT and exFAT too; cdexp_search_bytes's cost refusal on such a volume gives the call | `7c40051` (feature `free-search`) |
| ext-deleted `after` / `before` on the deletion time (`since` / `until` read so; orphan-list inodes counted in `outside_times`), and `likely_from` | `8a0eb3b` (features `ext-deleted-times`, refused without it: an older build lists every inode; `ext-likely-from`) |
| diff `noise` marked by cdexp per row (`include`, `exclude`, `only`; `summary.noise` as `noise_counts`); moved files' contents compared with `hash` | `6312403`, `5903f87` (features `diff-noise`: without it `exclude` is this server's patterns and `only` is refused; `diff-move-hash`) |
| cdexp_timezone: a Windows finding's `earlier` (what is left of an earlier zone name, with candidates), pointed at by index in `caution` | `7d4e0a8` |
| kind `sqlite` (any SQLite database's records without SQLite: live, older copies in the -wal, deleted ones carved from free space; `path` required, database files; `table`, `state`; `values` cut to 2,000 characters unless `max_cell_chars` is given) | `7012ae8` (feature `sqlite`) |
| shellbags `device` (a phone or camera opened in Explorer, and every folder on it: `USB\VID_xxxx&PID_xxxx\SERIAL`, as cdexp_usb's portable devices) | `3a8b89d` (feature `shellbags-device`) |
| exif `gps_edit_signs` (signs, not findings, that a GPS position was put in by hand or by software) | `650f6a3` |
| cdexp_find `changed_after` / `changed_before` (the change time: ctime, or NTFS's MFT entry modified time) | `3bb37a7` (feature `find-changed`; refused without it: an older build ignores them) |
| kind `clock-changes` (each change of the Windows system clock: System Kernel-General 1 and Security 4616, with the jump), named in Windows triage, and `clock_note` on cdexp_timezone (Windows), cdexp_open_inner and finished evtx jobs | `d2df79b` (feature `clock-changes`) |
| mail `kind` (mail or news) and `newsgroups`; a recovered message's to, cc, attachments and preview filled from its Windows Search index item | `0f13878`, `b79b1d0` |
| F2FS volumes (files, folders, times, owners, contents; live entries only: no deleted, compressed or fscrypt files read) and ReiserFS 3.6 named with the file systems whose index lists live entries only, and triaged as Linux | `33dd47b`, `511e61a` |
| kinds `f2fs-deleted` (deleted files from F2FS's inode copies; `earlier`, `hash`) and `reiserfs-deleted` (ReiserFS 3.6: deleted files and folders from the journal's logged leaves, recent ones only; `hash`): data_runs for the range tools, and the job as `recovered` for cdexp_search_bytes and cdexp_owner; find with deleted only and triage point at them | `c74e27b`, `883bc43` (features of the same names) |
| AFF images (cdexp opens them as the disk inside): in a blind examination the acquisition `command` and `case number` are hidden like an E01's labels (device, serial and stored hashes kept); a raw-opened AFF says cdexp is too old | `a3a9583` |
| EROFS volumes (Android's read-only system partitions): `erofs_note` on cdexp_disk_info (compact inodes show the image's build time; compressed files have no data_runs; what is not read), live entries only | `45912b9` |
| ZFS datasets and snapshots (volumes `PART:zfsID`, fs_type `zfs`, feature `zfs`): live entries only, no data runs, blocks shared by clones and snapshots (a hashed diff's excludes take nothing off), names compared as written | `dde9096a` |
| ZFS earlier pool states: volume `LABEL@txgN` (opened on demand), named by an empty deleted-only find's note | `0f0cb642` |
| Kind `zfs-history` (a ZFS pool's history as `zpool history -il` shows it: each command with its time, host and user, and internal events), and a ZFS triage line where declared | `5ea7638e` |
| VMDK descriptors with flat or split extents and VMDK snapshot chains; qcow2 v2/v3 with backing chains; VirtualBox VDI (dynamic, fixed); AFF inside an archive (open_inner, which never follows parents, backing files or extents): in a blind examination each parent's or backing file's name and a qcow2's internal snapshot names are hidden in `image` (the chain, its depth and the count kept) | `2ea72b4`, `faab46c`, `7322186`, `46a9c9f`, `0cab78d` |
| kind `packages` (Linux: dpkg status, dpkg.log, apt history.log with the command line and Requested-By, rpmdb.sqlite; no options), named in Linux triage | `1269539` (feature `packages`) |
| index builds that could not read a directory reported as `incomplete` (with `unreadable_dirs` and `unreadable_paths`), the folder's `ls` note, and a diff that leaves such folders out (`not_compared`); an older cdexp's are seen here only in the job's messages while this server follows it | `9f48f6e` |
| doc-meta reads PDFs too (Info dictionary, XMP, page count; `format` PDF, a `producer` column, `revision` the number of revisions, notes on what earlier revisions said) | `5a0e5b7` (feature `doc-meta-pdf`; an older build skips PDFs) |
| `mail` reading Thunderbird mbox and Outlook Express .dbx (deleted messages still in the file as orphans) | `998fdaa`, `8669886` (features `mail-mbox`, `mail-dbx`) |
| journal `under` | `48c5a0d`, declared `journal-under` in `d17c205` (refused without it: an older build lists the whole journal) |
| journal `ref` as `"SEGMENT-SEQUENCE"`, `exclude`, `keep_unresolved`, the `renamed_from` column | `26fbabd` (feature `journal-filters`; refused on older builds, which would ignore them) |
| journal `closes_only` (one row per change); evtx `sort` (`"time"`: every file's rows by time) | `ab2a9d3` (feature `journal-closes`), `a632beb` declared `evtx-sort` in `3fbfd7d` (each refused without its feature: an older build would ignore it) |
| journal `name` also keeping the new name of a file renamed from a matching one; ext-deleted `likely_name` | `964eb87` (feature `journal-renames`), `32be2af` (feature `ext-likely-name`); no option, so older builds simply lack them |
| `cdexp_read_file` `offset` read from where it starts (no longer through the bytes before it), offsets past 256 MiB, `tail` | `1f42e31` (feature `download-range`; older builds, and any `variant`, read from the start; `tail` is refused) |
| `cdexp_run_analysis` kind `zipscan` (ZIP records found by their signatures in a file or the disk's bytes) | `f4d8fc2` (feature `zipscan`) |
| `cdexp_run_analysis` kind `mail` (Outlook PST and OST messages; needs cdexp's `[mail]` extra, libpff) | `fe31f69` (feature `mail`) |
| `cdexp_network` profiles of Windows XP's wireless networks (source `WZC`: SSID, BSSID) | `a9fb3b4` |
| diff: files made and moved between A and B reported as moved; a changed disk image's detail pointing inside it (translated in `notes_here`) | `1c76709` |
| `cdexp_ls`/`cdexp_find` `types`, `cdexp_find` `type_mismatch` (file types and extension mismatches from cdexp) | `a21ac27` (feature `file-types`) |
| `times` (UTC and local per time, with basis) and `cdexp_zone` | `0af98af` (feature `times-local`) |
| FAT times as the writer's local clock, marked `local_times` (older builds shifted them by the examining machine's zone) | `2257396` |
| Deleted exFAT entries with `exfat_recovery`, `cdexp_ls` notes on an empty deleted directory, `cdexp_run_analysis` kind `udf-history` | `1cd8cf0` (feature `udf-history`) |
| Deleted FAT entries with `fat_recovery`; `cdexp_run_analysis` kind `fat-orphans` | `0bed38b` (features `fat-deleted`, `fat-orphans`) |
| `cdexp_read_bytes`, `cdexp_search_bytes`, `cdexp_hash_range`, `cdexp_hash_ranges`, `cdexp_export_range`, volume labels `at:OFFSET[:SIZE]` | `415b92b` (feature `raw-read`; an older build answers `at:` labels with `no_volume`) |
| `cdexp_file_types` path items with cdexp's own `file_type` and `type_mismatch` (ours beside them as `signature`, with `agree`); older builds get ours alone | `a21ac27` (feature `file-types`) |
| `cdexp_open_secret_disk`, `cdexp_unlock` | `34b9ca2` (features `transient-disks`, `unlock-unsaved`); refused before any dialog on older builds |
| kinds `srum` (SRUM's SRUDB.dat: per program and user, bytes sent and received, CPU and disk use; `path`, `tables`) and `tasks` (scheduled tasks, files and the registry's copy compared), named in Windows triage | `266f902`, `f309005` (features `srum`, `tasks`) |
| kinds `tcc`, `biome`, `quarantine`, `fsevents`, `persistence`, `installs`, `recent`, `ds-store`, `spotlight`, `unified-log` (macOS: privacy grants, Biome streams, download origins, FSEvents, launchd and background items, install history, recent items, .DS_Store records, Spotlight stores, unified logs or a `.logarchive`), named in APFS and HFS+ triage | `092b70e`, `4a1d6bd`, `3af6fff`, `e2139f7`, `2f486ad`, `8c37a46`, `10c912a`, `d6aaa7d`, `7c8dbb3`, `28f1cba` (features of the same names); installs `files` and `check` need `1245cf3` (feature `installs-files`) |
| kinds `xfs-deleted` and `xfs-log` (XFS only: refused here on another file system, as cdexp refuses them), named in XFS triage | `c8cb279`, `4b65132` (features of the same names) |
| kind `yara` (YARA-X rules over the volume's files; `rules` is the rules' text, at most 1 MiB, `include` refused; a `cost_note`: each file is read whole) | `39ebedc` (feature `yara`) |
| kind `grep` (a content search of the volume's files as a job: `text`, `hex` and `regex` lists, 1 to 64 patterns, checked here as cdexp checks them; `name`, `under`, `exclude`, `deleted`, `max_size`, `max_bytes`, `max_file_hits`, `max_hits`; a `cost_note`) | `40d285db` (feature `grep`) |
| kind `launched` (one row per program Windows recorded as run, across Prefetch, UserAssist, BAM, the Shimcache, Amcache and jump lists; no options; a Windows triage line) | `9476882b` (feature `launched`) |
| kind `forte-agent` (the Forte Agent newsreader's data folders: accounts, subscribed groups, its folders and kept articles; no options; a Windows triage line) | `baf5fc53` (feature `forte-agent`) |
| kind `webapps` (a Linux server's web applications under the roots Apache and nginx serve, and the usual web roots, with their versions from their own files; no options; a Linux triage line) | `b7ea48f4`, `4838cbc6` (feature `webapps`) |
| kind `crypto-inventory` (certificates, private keys by type only, SSH keys and algorithm settings, each classed by what breaks it; no options; a Linux triage line); a range export's file may not take the name cdexp keeps for a manifest's seal | `14dd905b` (feature `crypto-inventory`; stable-20261211b) |
| kind `mft-search` (the NTFS file records found anywhere on a volume, for one whose `$MFT` is lost or was replaced by a format; no options, no index; reads the whole volume), with its call in cdexp_disk_info for a volume that does not open | `d47f30c2` (feature `mft-search`) |
| `data_errors` beside a file's bytes, hash, type and matches: some of it lies on sectors that a floppy image records as read with a data error | `117b9a58` (feature `floppy-data-errors`; an older build says nothing) |
| `errors_unexpected` first on a `grep` or `yara` job, its pages and `cdexp_flagged`: files not searched to their end because of an error cdexp did not expect | `bc5b1ed7` (feature `search-errors-unexpected`; an older build names such files only in the notes) |
| `check-volume` on XFS version 5: the checksum in each block of the volume's own structures | `f5f5a81d` (feature `check-volume-xfs`; refused without it) |
| `check-volume` on Btrfs: every copy of the superblock and of each tree block, and with `integrity` of all data that has a checksum | `baf7121e` (feature `check-volume-btrfs`; refused without it) |
| `journal_warning` on a Btrfs volume whose log tree was not replayed: the files synced last are not listed | `d58244f1` (no feature; with an older build `journal_unknown` is given instead, and nothing settles it) |
| `damage_passed` beside a file's bytes, hash, type and matches: its own record on the volume is damaged (NTFS, Btrfs) | `9c84d85d` (feature `damage-passed`; before, `cdexp_stat`'s `entry_note` alone says it) |
| `partial_dirs` on an index job and in later warnings: folders read in part, told apart from those not read | `9c84d85d` (feature `partial-dirs`; an older build counts both as not read) |
| diff's results as CSV: `cdexp_export_results` and `cdexp_job_result_text` format `csv` for a diff | `ba47d8a6` (feature `diff-csv`; an older build refuses it, naming the formats it has) |
| a job's `source_trying` (a request to the source failed and is tried again), and `cancel_requested` until a cancelled job has ended | `e4f55937` (features `job-source-trying`, `job-cancel-requested`; absent from older builds) |
| kind `ps-history` (PowerShell's PSReadLine history: one row per command, with its program's Prefetch run times as candidates; the history has no times; `path` or every user's) | `72d88134` (feature `ps-history`) |
| diff `older_first: "likely"` also swaps the sides on cdexp's inference (likely_older), said so (`swapped_on_note`) | `09c4ece8` (feature `diff-older-first-likely`) |
| cdexp_find `folder_depth`: `by_folder` counts at that many levels below `under` | (server only) |
| cdexp_job_results `rows_as: "table"`: the column names once (`table_columns`) and each row a list, so a page holds more rows; next_page keeps it | (server only) |
| `cdexp_analysis_help` kind `collect` listing cdexp's built-in targets (`collect_targets`); collect `max_size`; diff `root_a` and `root_b`; check-archive `all`; `cdexp_export` `streams`; `cdexp_clear_jobs` | any build with the GUI API; `root_a` and `root_b` need `c2cd0a0` (feature `diff-roots`; refused without it, since a build from `350fb7d` to before `f44b238` ignores them and diffs the whole volumes) |
| `read_failures` (reads that failed after every retry while a job ran) first on a finished job's status and on every page of its results, with a fixed note, and as a `cdexp_flagged` flag | `d50c6fc` (feature `read-failures`; an older build gives no count) |
| journal lifecycles' `name_times` (when each name was first seen), cut by `max_cell_chars` as `names` is | `cbd52a4` (feature `journal-name-times`) |
| mail `body_preview` up to 300 characters, cut at a word when one falls in its second half, with … when the text goes on (help text) | `bb1fbde` (no feature: an older build gives 120 characters, cut anywhere) |
| ext-deleted `likely_basis` (the rule that gave `likely_name`, as a code) and `likely_from`'s `none:` reasons, never cut by `max_cell_chars` | `4b84a02` (feature `ext-likely-basis`) |
| evtx `decoded` for the Security log's logons (4624, 4625, 4634, 4647, 4648) and XP's W32Time 35, Workstation 3260 and EventLog 6011, named in the evtx note; a finished XP evtx job's `read_also` (every decoded record) | `b4b950b`, `70013a6` (feature `evtx-decoded-logons`) |
| mail `from_owner`, `summary.empty_stores`, and `clients_not_read` (other mail programs' files not parsed) first on the finished job and as a `cdexp_flagged` flag | `46de0c3`, `0fe3148` (feature `mail-owner`) |
| browser-history `host`, `search_from` and `same_as`; a finished job with copies gives `same_as_copies` and a `read_with` that keeps each visit once, and `login_names` counts no copy | `fdebf4a` (feature `browser-host-same-as`) |
| exif on MP4 and QuickTime videos (`media`, `duration`); `videos_not_read` first on the finished job and as a `cdexp_flagged` flag | `47c0832` (feature `exif-video`) |
| journal lifecycles' `deleted_as` (never cut by `max_cell_chars`), and `deleted_as_counts` on the finished job with cdexp's caveat: the journal records no actor | `21acf2e` (feature `journal-deleted-as`) |
| a cancelled analysis's kept rows: `cdexp_job_results` and `cdexp_job_result_text` serve them with `partial_rows` and a caveat first; `cdexp_flagged` lists them as `partial_result` and marks the job's flags and its `unread` entry partial; free-search's progress gives its speed and time left | `2f07dd5` (feature `analysis-partial`) |
| recycle-bin `removed` and `removed_how` (when an item left the bin, from the change journal; `removed` never cut by `max_cell_chars`); a finished job gives `bin_emptied` (items purged within 2 s of each other, an inference), also a `cdexp_flagged` flag | `979739e` (feature `recycle-bin-removed`) |
| diff `folder_depth` (1 to 64, refused without the feature) and `summary.by_folder`, its first 20 folders on the page at offset 0 with `by_folder_count` | `5fbcffc` (feature `diff-by-folder`) |
| ext-deleted and ext-journal `journal_volume` (the volume holding an external journal; refused without the feature) | `dc90676` (feature `ext-external-journal`) |
| recycle-bin `path` ($I and INFO2 files anywhere, renamed ones by content; refused without the feature) | `928ad14` (feature `recycle-bin-paths`) |
| timeline `clock_corrected` (times written on a fast clock later set back, corrected; refused without the feature); clock-changes' `wrong_since` and `logged_again` in the help | `4d42d62` (feature `clock-corrected`) |
| diff `into_images` (changed disk images compared inside, one level, rows IMAGE#PATH, which offer no next_calls; refused without the feature) | `be15488` (feature `diff-into-images`) |
| kind `mail-diff` (two volumes' mail by Message-ID: `other_disk`, `other_volume`, `path`), with `sides` on the started job; mail's `message_id` | `5477eee` (feature `mail-diff`) |
| `cdexp_read_bytes` `decode: "fat"` (FAT directory entries decoded from raw bytes, fitted to a page, resumed at an entry's first slot) | `ce6b45b` (feature `fat-entries`) |
| cdexp_registry reads subkeys whose names differ only in case, each by its exact name (only exactly equal names are refused), and passes `case_duplicate` and `notes` through | `a826212` (feature `registry-case-duplicates`) |
| cdexp_system `profiles` (ProfileList's last logon and logoff, `*_utc` times, trimmed as a list) | `6e099f9` (feature `system-profiles`) |
| cdexp_accounts `since_backup` and `backup` (accounts against /etc/passwd-, shadow- and group-), in the description | `f040280` (feature `accounts-backup`) |
| in the help: pcap `local_side`, `local_from`, `summary.flows_local`; check-archive on a folder (`archive` column); check-times on FAT and exFAT; doc-meta `text_preview`; ext-deleted `likely_seen`, `earlier_file`, `names_now`; on_volume's live and missing | `cff9188`, `1438bb0`, `8ce3442`, `822d6ef`, `fcdfbfd`, `8aeb570`, `ce3c83d`, `e7fa69f` (features `pcap-local`, `check-archive-folder`, `check-times-fat`, `doc-meta-text`, `ext-likely-seen`, `ext-earlier-files`, `ext-names-now`, `on-volume-words`) |
| paths `@SEGMENT-SEQUENCE` (NTFS), `@N` at a FAT offset the index lacks, and `@at:OFFSET` (UDF File Entries), named in cdexp_stat's path | `0ce7899`, `6312e4e`, `aaa6aef` (features `ref-sequence`, `fat-carved-ref`, `at-ref`) |
| `503 source_unreachable` (a source that did not answer, retryable) gets the call-again note, counts as not open for check-image's refusal, and counts waiting calls as a timeout does | `7e675fa` (feature `source-unreachable`; before it, `no_disk` or `open_failed`) |
| `read_failures` counted per job, with `failed_reads` (a digest of the source's file, offset, length) and a note that no longer says the count can include another job's | `7e675fa`, `fe8566c` (feature `read-failures-per-job`) |
| cdexp_find under a directory the index build could not read: cdexp's note, with `not_read`, in place of "the folder exists; nothing in it matches" | `e7a061f` (feature `find-unread-note`) |
| in the help: text-logs' year from the file's last write when no zone is known (`time_local`, `time` null) | `7e675fa` (feature `text-logs-utc-year`) |
| in the help: doc-meta's `text_preview` for Word 97-2003 `.doc` files (none for an encrypted or Word 6/95 one) | `5a112bb` (feature `doc-meta-doc-text`) |
| lnk `all` (every .lnk on the volume, live and deleted; not with `path`); the default's summary `covered` and `elsewhere` | `98b38d4` (feature `lnk-coverage`) |
| diff `older_first` (swap the sides when the other volume is the earlier; refused without the feature) and cdexp's own `summary.sides_order`, shown in place of this server's reading; moves by a reused record left out (`records_reused`) | `fbfe6f8` (features `diff-sides-order`, `diff-record-reuse`) |
| zipscan's `implausible` end records (and "not confirmed" EOCDs), `summary.end_records_implausible`; a scan cut at 256 MiB gives `scan_on`, the call that goes on from `summary.next_offset` (repeats in the 136 KiB overlap dropped by offset) | `46f0ae9` (feature `zipscan-implausible`) |
| in the help: prefetch's `executable_path` and `loaded_only_here` (every .pf read before the first row: a running job says so, `rows_note`); a `path` column asked of prefetch names `file` and `executable_path` | `aa3445d` (feature `prefetch-only-here`) |
| browser-history: one search is one row (`times_seen`, `search_url_count`), and `search_urls` for one row per visit of it (refused without the feature) | `322ec93b` (feature `browser-searches`) |
| browser-history `search_once` (one search row per terms, `times_seen`, `last_time`; refused without the feature; narrower only with `kinds` that leave visits out) | `977e830` (feature `browser-search-once`) |
| the journal's `deleted_as` "recycled" and "no delete record", counted in `deleted_as_counts` | `1231a02`, `707e224` (feature `journal-recycled`) |
| clock-changes `check_times` (up to 50 times a report rests on: whether the clock that stamped each was wrong, answered first as `checked_times`; refused without the feature) | `3b54947` (feature `clock-changes-check-times`) |
| clock-changes' `already_past_old`, `slow_since` and `stamped_early` on each large jump's records, with a note that keeps the two counts apart | `7946010` (feature `clock-changes-slow`) |
| recycle-bin `contents_info` (each item's contents typed and hashed; refused without the feature; offered where items are only in a shadow copy; a cost note over a network) | `b6e55b3` (feature `recycle-bin-contents-info`) |
| in the help: mail's `attachment_sha256` (never cut by `max_cell_chars`) | `f7d61f4` (feature `mail-attachment-hashes`) |
| ext: cdexp_ls lists the deleted names a folder's blocks still hold after its indexed entries, paged on from an offset past them; `owner` on ls and find rows when fields name it (or full); `@N` of a deleted inode | `26779b6`, `5b8e2c2` (feature `ext-deleted-entries`) |
| text-logs' `repeated`: a count or distinct over such lines gives `events_counted` | `8447789` |
| a diff's `images_older` (an inner disk's image acquired first, no order of the sides), `acquired_from` | `dc50113`, `a1f6be6` |
| in the help: doc-meta's `text_preview` for `.xls` and `.ppt` files | `8c92515` (feature `doc-meta-xls-ppt-text`) |
| Linux accounts' `line_moved` (flagged as `accounts_line_moved` in cdexp_flagged) | `440c9e8` (feature `accounts-line-moved`) |
| cdexp_network on a Linux root (host name, interfaces, DHCP leases, resolvers, hosts), named in Linux triage | `4256777`, `a6fed61` (feature `network-linux`) |
| persistence on a Linux root (cron, systemd, init scripts, rc.local, ld.so.preload, authorized keys), named in Linux triage | `d0478a2` (feature `persistence-linux`) |
| `503 source_waiting` (another read of the disk waits out an outage of its source; answered at once) from a volume's `bytes` and `raw`: a call-again note on the error; a raw search read again after a cut stops with `read_error: "source_waiting"`; hash_ranges, search_files and registry subkey_values stop there (`stopped: "source_waiting"`, resumable), with cdexp's text | `a8fe9d0` (feature `raw-lock-per-chunk`; before it, such a read queues: the 1-byte size read before a raw read is then given up at what is left of max_seconds) |
| `503 source_waiting` from the volume routes (metadata, entry, ls, find, download, timezone, registry, the Windows views): the same note; a volume check answered so is unknown and not kept, and an offer decided on it is left out (`offers_waiting_note`) | `a9865a5` (feature `volume-source-waiting`; before it, such a call queues) |
| a shadow copy's clock-changes and evtx (provider cdrom) offers held back where a run on the live volume covers them and each log they read still holds the copy's records (burns never: it reads the change journal too) (the same oldest record number and written time, a newest number no lower), from one evtx `ranges` job per volume that this server starts itself (`server_check` on its status); before it, only a log file unchanged since the copy holds such an offer back | `34c8bc8`, `91251e2` (feature `evtx-ranges`) |
| kind `nonzero-map` (a volume's non-zero ranges, any volume, with or without a file system or index; `start`, `min_run`, `granularity`, `max_runs`); refused over 4 GiB from `start` on a source not known to be local, with an estimate and a token; a finished job names the raw tools for its runs (`read_first`), and one cut at `max_runs` gives `scan_on` | `fd6040e` (feature `nonzero-map`) |
| ext: cdexp pages a folder's deleted slack names by offset and limit after its indexed entries, and this server pages as it does (before it, this server places them itself and counts the indexed entries); cdexp's note on them passes through, scrubbed, and is never read as the unread note | `34eda16` (feature `ls-slack-paged`) |
| a hashed diff's excludes take off each excluded file's `allocated` (its bytes on the volume; 0 where cdexp gives null), so the estimate stays an upper bound (before it, its size); `allocated` on ls and find rows when fields name it (one record read per row; refused without the feature) | `f29c0fd` (feature `find-allocated`) |
| ls and find say `not_read` from cdexp's own flag (`X-Cdexp-Unread`), never from the note's words, which begin with a folder's path; a not-found error under such a folder says the path is not known to be absent (before it, the note is read only in cdexp's exact form, so no folder name can hide it) | `52aa865` (feature `unread-flag`) |
| ext: ls gives `total` (the folder's indexed entries plus its slack names) on every page past the indexed entries, `total_at_least` where cdexp capped the slack names, and `slack_state` (`read`, `capped`, or `not-read`: the deleted names are not known), apart from `not_read` | `52aa865` (feature `ls-slack-counts`) |
| a diff's `root_a` or `root_b` that is not a live folder on its side is refused before the job starts, with cdexp's words; a hashed diff's gate asks cdexp where each side is compared from (`GET .../diff-root`), takes a side's excludes off only where that is `/`, and sizes a side compared from a folder by that folder's files (one find; the whole volume where the find is cut off), so the estimate stays an upper bound (before it, this server copies cdexp's Time Machine folder test and sizes such a side by its whole volume) | `b3ef4a4` (feature `diff-root-route`) |
| a long diff's narrowing note reads each side's folder from its summary's `roots` alone (before it, cdexp's Time Machine note is read where a summary has no roots); it says that on a side compared from a folder the exclude patterns are paths below that folder, and gives the Windows patterns only for a side compared from its whole volume | `b3ef4a4` (feature `diff-summary-roots`) |
| a not-found error from cdexp_stat, cdexp_read_file(s), cdexp_open_inner and cdexp_registry under a folder the index build could not read says the path is not known to be absent (before it, only ls says so: a not-found elsewhere is cdexp's own words, with no claim either way) | `df59af5` (feature `unread-flag`) |
| a `503 source_waiting` error, and the stop notes of a stalled or refused read, say when to try again (`retry_after`, the seconds until the waiting read next tries the source, not when it is back), as does cdexp_disk_info's `source_waiting_note` (before it, "in a few minutes") | `f53dd88` (feature `source-waiting-retry-after`) |
| a hashed diff's side compared from a folder is sized by cdexp's own total of the folder's live files (`GET .../diff-root`'s `bytes`, no row limit), less the files its excludes leave out, matched relative to the folder (before it, one find under the folder, cut off by cdexp's find limit, so a large backup folder was sized by its whole volume) | `d99a49b` (feature `diff-root-bytes`) |
| the "disk's volumes are not listed just now" error (cdexp_triage, cdexp_unlock, cdexp_export, cdexp_export_range, a disk-wide `recovered` search) says when to try again from the disk's `retry_after`; the offer checks read a not-found under a folder the index build could not read as not known, never as absent | `f53dd88` (feature `source-waiting-retry-after`), `df59af5` (feature `unread-flag`) |
| cdexp_job_status of a running analysis, and cdexp_run_analysis's result for one still running after `wait_seconds`, give `estimated_seconds_left` (an estimate from cdexp's `progress` and the time since `started`, once progress is at least 5% and the job has run 10 s; never on an index build, nor while the job waits out an outage; fat-orphans and udf-history by phase, from this server's own reads of the job: the scan's estimate covers the scan only, and the read is estimated by bytes where cdexp gives their total, `259157f`) | `a1f6be6` (`progress`, clamped to 1); fat-orphans and udf-history `63bdb55`, diff `2eaf942` report it every 2 s |
| find-based offer checks (the event logs, Windows.edb, Outlook stores, StickyNotes.snt, XP's logs and IE history, captures, and the shadow-copy file states) read find's `X-Cdexp-Unread` with no `under`: a not-found there is not known, and decides no offer; cdexp_find's `not_read_note` says an unread folder could hold matches | `4fbf780` (feature `find-unread-anywhere`) |
| a hashed diff with `deleted` sizes a side compared from a folder with its deleted file entries' bytes too (`GET .../diff-root`'s `deleted_bytes`), so the estimate covers what it can hash | `4fbf780` (feature `diff-root-deleted`) |
| a file download cut off after bytes is read on from the cut: cdexp_search_file, cdexp_search_files (within its `max_seconds`; a file still cut is listed with `stopped: "read_error"` and the matches decided before the cut, where it had been a `files_skipped` error), cdexp_read_file and cdexp_read_files (`read_retries`) | `1f42e31` (feature `download-range`; without it, or with a `variant`, a cut is an error as before) |
| a read on from a cut, and a ranged cdexp_read_file (`offset`, `tail`), end where the file's data ends, also past its recorded size; `tail` still counts back from the recorded size, so a file that gives more says so (`tail_note`, `truncated` true) | `8ad316b` (feature `download-range-to-eof`; before it, a range stops at the recorded size, so such an end is never taken for the file's: `stopped: "read_error"` with `read_end_unknown`, or `truncated` null with `truncated_note`) |
| a file download still cut off after the reads on (or one that cannot be read on) gives cdexp_read_file and cdexp_read_files the bytes before the cut, marked `partial` with `read_error` and `cut_at` (where it had been the error alone); cdexp_hash_files, cdexp_file_types' path items and the capture check read a cut file on and fail where it stays cut, never giving a hash or a type of part of it (`read_retries`); cdexp_server_info's `reads_on_note` says when this cdexp cannot end a read on at a known end | `1f42e31` (feature `download-range`, to read on), `8ad316b` (feature `download-range-to-eof`, for a known end) |
| a finished nonzero-map job's pace is what it read (`bytes_read`) over its time, so a map cut at `max_runs` no longer reads slow | `fc58473` (feature `nonzero-bytes-read`; before it, the span from `scanned_from` to `scanned_to`) |
| a finished prefetch, lnk or nonzero-map job whose reads waited out an outage keeps its pace where the waits (`outage_waited_seconds`) are at most a quarter of its time, from its whole time, so the estimate errs slow, by at most a third | `fc58473` (feature `outage-waited-seconds`; before it, no pace from a job with `reads_recovered`) |
| a finished analysis that ran while another job ran in the same cdexp gui gets `concurrent_jobs` and its note first (status, the started result, every results page) and a cdexp_flagged flag: its results may be missing records; cdexp_run_analysis refuses to start an analysis while another job runs, with a `confirm_cost` token; this server's own evtx ranges job is never started beside another job | before `51afd86` (where cdexp's features lack `parse-thread-safe`, `39683b1`); with it, nothing changes |
| a call whose route reads parse (cdexp_stat, ls on ext, the registry tools, cdexp_volume_info, file reads, cdexp_open_inner, the unlocks) while a job runs in the same cdexp gui gets `parsed_beside_jobs` and its note first and a cdexp_flagged flag; a job those reads overlapped gets `concurrent_reads`; such reads wait only for this server's own evtx ranges job; cdexp_index_volume refuses a build while a job runs, with a `confirm_cost` token, and a build that ran beside a job or such a read gets `index_beside_jobs` (and a stronger note with `unreadable_dirs`) and a flag | before `51afd86` (where cdexp's features lack `parse-thread-safe`); with it, nothing changes and the job list is not read |
| a hashed diff's folder side is sized by its whole volume where cdexp's folder total leaves out folders the index build could not read (`unread_dirs`, `unread_dirs_unnamed`); totals past 2^53, sent as decimal text, are taken | `f9dcc5d` (feature `diff-root-unread`) |
| a shadow copy's offer is kept where an evtx ranges row's note says its numbers may not be the log's (the file cut short, chunk headers counting more than the file holds, a missing last record header, a failed checksum) | `62ae75c` |
| nonzero-map takes `live`: each run's bytes in live files' extents (`live_bytes`), and the summary's totals (it needs the volume's index) | `167368b` (feature `nonzero-live`; refused without it) |
| cdexp_stat says `details_may_be_gaps` where cdexp was seen waiting out an outage of the disk's source around the read: such a cdexp could answer an entry then with its details left out | before `3476402` (feature `source-waiting-all-routes`); with it, nothing changes |
| a hashed diff's side compared from its whole volume is sized by cdexp's total for `/` (less its excludes' logical sizes, plus deleted entries' bytes with `deleted`), not by the volume's size | `d99a49b` (feature `diff-root-bytes`; before it, the volume's size) |
| cdexp_read_file and cdexp_read_files give the entry's `kind`, and a symbolic link's target as `link` (its bytes are the target's text) | `3570b56` (feature `download-kind-header`) |
| nonzero-map without `live` offers itself with `live` in next_calls; with `live`, not_recovered bounds the bytes in no live file (`not_live`) | `167368b` (feature `nonzero-live`) |
| max_cell_chars cuts a URL in its middle, keeping its fragment (a search actually run); browser-history's `url` column brings `state` | `13cc012` (state names a search kept in the fragment) |
| ls, find and job pages count deleted ext names that share an inode (`shared_inode_rows`) | `45a14df` (`ext_recovery.inode_names`) |
| with `live`, not_recovered's `not_live` is exact for each run whose parts in no live file cdexp lists whole (`runs_by_ranges`); a list cut at 256 ranges keeps the bounds | `69ad3b8` (feature `nonzero-not-live-ranges`) |
| nonzero-map's help and not_recovered's note say what counts as live: a file's blocks whole (its slack is live), folders' own blocks on NTFS, UDF and ext; elsewhere `not_live` includes folders' blocks (an upper bound) | `8302027` (ext folders; before it, ext as FAT) |
| a link target cut at 4,000 characters is said by cdexp (`link_cut`), not guessed from its length (`link_may_be_cut`) | `69ad3b8` (feature `download-link-cut`; before it, the guess by length) |
| the help names cdexp's newer words: a volume's MBR type in hex with its meaning, mail-diff's two kinds of deleted copy, doc-meta's text not read for a large document and a .ppt master's text last, check-archive's `folders`, prefetch's program started from another volume | `38da9a0`, `4a01e1a`, `2ff1dda`, `233c123`, `680fa33` (text only; nothing here reads those words) |
| cdexp_read_file whose `max_seconds` runs out mid-read gives the bytes so far (`partial`, `stopped: "max_seconds"`, `cut_at`); cdexp_hash_files and cdexp_read_files take `max_seconds` for the whole call, the files not reached listed for another call; the capture check is bounded for the whole check; a cdexp_search_files file still flowing at `max_seconds` stops there | any |
| a whole-volume hashed diff side whose total from cdexp is more than its volume (hard links counted per name) was sized by the volume until 2026-12-26, and by that total since; on APFS, Btrfs, XFS and ReFS (shared extents) its excludes take nothing off; a find cut off by cdexp's limit decides no offer; ls and find carry `index_warning` while the volume's last index build ran beside other parsing | any (the last one before `51afd86`, where cdexp's features lack `parse-thread-safe`) |
| udf-history rows whose runs hold sectors the image's acquisition could not read (`unread_bytes`): `unread_bytes_rows` first on the job and its first page, `unread_bytes_shown` on each page, a cdexp_flagged flag; cdexp_match_hashes marks their groups and keeps them out of `groups_across_jobs`; `recovered` placements, cdexp_hash_range, cdexp_hash_ranges' items and cdexp_export_range of their runs say so (a range of the whole disk by each volume's start) | `f84b8b8` (feature `udf-history-unread-bytes`) |
| cdexp_server_info gives `commit`, the git commit cdexp runs from; the real-world harness writes it to OUTDIR/cdexp-commit.txt beside model.txt | `452ecab` (feature `info-commit`) |
| a diff's `sides_order.likely_older`, with a note that it is an inference from file times; older_first and next_calls never swap on it | `f3a15af` (feature `diff-likely-older`) |
| prefetch `list: true` lists the .pf files from the index, reading none, never refused for its cost (not with `files`); the prefetch refusal and cost note point at it; a list run covers no read | `910128a` (feature `prefetch-list`; refused without it) |
| nonzero-map's live is not offered on APFS, nor where a map's summary says `live_not_available`, and not_recovered gives no live bounds there; on a cdexp before it an APFS map's live 0 gets `live_note`; XFS folders count as live | `d6f6a47` (before it, an APFS map's live bytes were 0 and said nothing) |
| the help names doc-meta's wrapped editing time and a blank document's counts, browser-history's IE local time with its UTC, and Dhcp 1007's MAC with no adapter | `452ecab`, `86b90b8`, `7e4b69f` (text only) |
| cdexp_hash_range, cdexp_hash_ranges' items, cdexp_export_range (its result and its `export` and `file` records), cdexp_read_bytes and cdexp_search_bytes ask cdexp for the image's unread sectors in their exact range (runs too) and give `unread_bytes`, `unread_ranges` and `unread_range_count` with a fixed note: such a hash or such bytes are of the image, not the source medium; nothing where the image keeps no record, and a failure of the route never fails the call. The udf-history row overlap is kept for an older cdexp | `5032cd3` (feature `unread-route`) |
| fat-orphans', ext-deleted's, f2fs-deleted's and reiserfs-deleted's rows with `unread_bytes` are counted (`unread_bytes_rows`, first on the job), marked on each page (`unread_bytes_shown`), flagged, and kept out of cdexp_match_hashes' `groups_across_jobs`, as udf-history's are | `5032cd3` (feature `recovery-unread-bytes`) |
| the journal help and deleted_as' note say that "recycled: deleted from inside a Recycle Bin" is an inference from where the file lay, counted as recycled; cdexp_network names systemd-networkd's .network files | `25494a6`, `414e485` (text only) |
| udf-history's read phase "B of T bytes" is estimated by bytes, as fat-orphans' is (the form without T gets no estimate) | `4e9c049` (no feature: told by the line's shape) |
| nonzero-map's live is offered on APFS, its not_recovered bounds given and no `live_note` added, where cdexp says it places APFS files; without the feature APFS is treated as before (a cdexp from `382a1f8` to before `50f94aa` places them but cannot say so), and `live_note` then says only that this server cannot tell | `382a1f8`, declared from `50f94aa` (feature `apfs-extents`) |
| not_recovered's `not_live_note` and the nonzero-map help say whether FAT and exFAT folders' own clusters count as live (with the feature they do, FAT12 and FAT16's root region too; without it not_live there is an upper bound that includes them); HFS+ and APFS folders have no blocks of their own | `56881b9`, declared from `50f94aa` (feature `fat-folders-live`) |
| `shared` on ls and find rows when fields name it: `shared_bytes`, `shared_with` and `shared_with_more` (what of a file's extents other live entries hold too: clones, reflinks, other hard links); it needs the volume's extent table, which cdexp_owner builds (`extents_not_built` until then, with a note saying so). On APFS, Btrfs, XFS and ReFS a hashed diff's whole-volume excludes then take off each excluded file's bytes that no other live entry holds, and one file whole of each group of files that only excluded entries share (nothing without the table, or with `deleted` where deleted entries are indexed) | `50f94aa` (feature `find-shared`; `shared` refused without it; before it, nothing was taken off on those file systems) |
| a running one-phase analysis's `estimated_seconds_left` is from its `busy_seconds` (its time less its reads' outage waits) where cdexp gives it; `busy_seconds` and `outage_waited_seconds` pass through on the job. Kept paces still come from a job's whole time | `50f94aa` (feature `job-busy-seconds`; told by the field) |
| runs (cdexp_hash_range, cdexp_hash_ranges, cdexp_export_range, cdexp_read_bytes) ask the image's unread sectors of every run in one request per 256 runs, so each run's `unread_bytes` is cdexp's own; a list cdexp cut is read on from its last part; `unread_ranges` and `unread_range_count` are the disk's or volume's ranges, each once and joined (`unread_range_count_at_least` where a list could not be read whole) | `f24224f` (feature `unread-many`; without it the runs' one span is asked and its cut list read on, `unread_bytes_at_least` where it could not be) |
| a finished fat-orphans, ext-deleted, f2fs-deleted or reiserfs-deleted job's `unread_bytes_rows` is cdexp's own count of every row (`summary.rows_with_unread_bytes`), as udf-history's is, in place of this server's count of the rows it read | `f24224f` (feature `recovery-unread-rows`; told by the field; before it, the rows counted here) |
| a hashed diff's whole-volume excludes take a file off only where every name of it is excluded: on FAT and exFAT (one name a file) by its size as before; elsewhere from find's `shared` where cdexp has built the volume's extent table (hard links share all their extents), else on ext from each inode's link count, else nothing (a file's other name, which no exclude names, is still read). Where the gate met `extents_not_built`, its refusal says that cdexp_owner run once on that volume builds the table | `50f94aa` (`find-shared`) and `ext-deleted-entries` (owner's `links`); without them nothing is taken off outside FAT and exFAT (before, a hard-linked file was taken off by one name) |
| two-phase (fat-orphans, udf-history) and restarted estimates take a stretch's time from the change in `busy_seconds` between its first point and its latest, where both carry one, so an outage wait between two reads of the job is not in its pace; else the wall time between them, as before | `50f94aa` (feature `job-busy-seconds`; told by the field) |
| `shared` on ls and find also shows `shared_cut` (true where cdexp stopped looking after 100,000 overlapping extents, so the other three can be short); a hashed diff's excludes read `shared` only from a cdexp that gives it, and never take off a file whose `shared_cut` is not false (it still counts as excluded where another file lists it) | `759d82d` (feature `find-shared-cut`); from `50f94aa` to before it, `shared` takes nothing off (a short `shared_bytes` had no sign) |
| XFS: cdexp_ls lists the deleted names left in a folder's directory blocks after its indexed entries, paged and counted (`total`, `slack_state`) as on ext; their rows have `ref` and `size` null and no inode number, so `xfs_slack_rows` counts them with a fixed note (their paths are in no index; their times are the free inode's; cdexp_run_analysis kind xfs-deleted reads a free inode's old blocks); cdexp_find with deleted "only" on XFS points at xfs-deleted and at ls | `759d82d` (feature `xfs-slack-names`); xfs-deleted `c8cb279` |
| XFS slack rows carry `carved` and `xfs_recovery` (`inode`, null where no number is left; `inode_low32`; `offset_in_directory`), shown as a field and in the summary; `xfs_slack_rows` counts them with a note that names the inode (and `xfs_slack_without_inode` where none is left) | `4c06bef6` (feature `xfs-slack-recovery`); before it, the older note (no inode) |
| A 404 for a deleted slack name's path (ext and XFS: cdexp_stat, cdexp_read_file(s), cdexp_hash_files, cdexp_file_types, cdexp_open_inner, cdexp_registry's hive) says it is not an absence, with a pointer to `@N` built from the inode number (on ext that inode is the name's only where cdexp_ls lists it with that ref); cdexp_find's `under` and the /etc doubt of cdexp_accounts and cdexp_timezone read it so too | `4c06bef6` (feature `slack-name-404`); the registry's hive `ff679557` (`slack-name-404-hive`) |
| A hashed diff's whole-volume excludes take nothing off on a FAT32 volume whose current FAT is not the first (mirroring off), on exFAT TexFAT (the second FAT active), and, with `deleted`, on an exFAT volume with no allocation bitmap cdexp could read; the refusal says so. cdexp_ls, cdexp_find and cdexp_stat count deleted exFAT entries read with no free check (`exfat_unchecked_rows`), and, on a volume with no bitmap, files an older index labels "clusters in use again" (`exfat_relabel_rows`: rebuild the index) | `4c06bef6` (features `fat-active-copy`, `exfat-no-bitmap`); without them as before |
| cdexp_case_notes reads the open case's notes and bookmarks; cdexp_case_note and cdexp_bookmark write them where `CDEXP_MCP_CASE_WRITE` is set | `cf346834` (feature `case-notes`; refused without it) |
| the lines cdexp_case_note and cdexp_bookmark write also carry `written_by` (an AI agent, through this server), which cdexp records and shows; the text mark is kept beside it | `a9970861` (feature `case-written-by`) |
| mail `message` (one message's whole body by its identifier, no other message's text), and `read_bodies` on a mail page whose bodies were left out | `53a88fd0` (feature `mail-message`) |
| cdexp_find `mode` (setuid, setgid, sticky, world-writable or octal bits; on file systems that keep a POSIX mode, an ISO's Rock Ridge tree since `3186ae96`), entries' `unix_owner` and `writer_utc_offsets`, persistence's Linux setuid rows and text-logs' IRC chat logs in the help | `0161e57b`, `d7f55df1`, `bfaef56f`, `4c0134b7` (features `find-mode`, `unix-owner`, `writer-utc-offsets`) |
| text-logs `address` (one address's events from every log and the login records, in time order) | `587a3326` (feature `text-logs-address`; refused without it) |
| browser-history `url_accounts` (the accounts URLs name), counted on the job and in cdexp_flagged | `c53a3361` (feature `browser-url-accounts`) |
| browser-history `url_kind` (web, file, file share, mail and others) | `7620a9b7` (feature `browser-url-kind`) |
| `cdexp_accounts` on Linux: the log lines about each account, and the accounts that only the logs name | `60f660bc` (feature `linux-account-logs`) |
| browser-history `ai_service` (the AI service that an address is of; its summary counts them, and triage names it) | `0a016fca` (after 0.1.2, feature `browser-ai-service`) |
| `sqlite`'s deleted rows of `WITHOUT ROWID` tables | `22147afd` (no feature name) |
| `mail`'s `mime_parts`: the types of the parts a message's copy has | `66a77d68` (feature `mail-mime-parts`) |
| `diff`'s `category` for what Windows writes itself (browser history, event logs, registry, NTFS metadata, Windows upkeep) | `63080341` (feature `diff-categories-windows`) |
| `recovery` on read_file, read_files, hash_files, file_types, search_file and search_files: whether a deleted file's clusters are in use again | `e5003e47` (feature `deleted-clusters-in-use`) |
| The same on exported files, and counted in the export's summary (the manifest's last two columns) | `62fd5d5b` |
| ext-deleted's `deleted_again` (the paths deleted, usually replaced, more than once), counted on the job and in cdexp_flagged | `bf2b83fb` (feature `ext-deleted-again`) |
| `journal`: `wipe_renames` on `lifecycles` rows, counted first on the job and in `cdexp_flagged` | `6de6f90c` (feature `journal-wipe-renames`; older builds: no such column) |
| `journal`: `path_before_delete` (where a file was before Windows 10 renamed it into `/$Extend/$Deleted`) and `path_now`; `under` no longer leaves those deletions out | `33f115b2` (features `journal-path-before-delete`, `journal-path-now`) |
| `journal` and `lnk`: `clock_corrected` (refused without the feature) | `a6da1186` (feature `clock-corrected-journal-lnk`) |
| `srum`: `clock_corrected` (refused without the feature) | `ffa1f4b8` (feature `srum-clock-corrected`) |
| `time_estimated` with `clock_corrected`: an estimate beside the recorded time, labelled as one | `a055c3fa` (feature `clock-time-estimated`) |
| kind `systemd-journal` (the entries of systemd's journal files; `path`, `unit`, `grep`, `after`, `before`, `limit`, `fields`; `listed` false for an entry no list in its file leads to; a Linux triage line) | `01190ed1`, `663d85e5` (feature `systemd-journal`) |
| the volumes of an APFS container or a ZFS pool at an offset (`at:OFFSET:apfs0`, `at:OFFSET:zfs68`), listed by `cdexp_volume_info` on `at:OFFSET` and unlocked by their labels | `9cc24047`, `e59a312f` (feature `volume-at-containers`) |
| `problems`: every warning of an index build (damaged NTFS records among them) | `d3e0cd7e` (feature `index-warnings-kept`) |
| `cdexp_volume_info` of `at:OFFSET@replayed` | `d3e0cd7e` |
| `header_note` where one of a LUKS2 volume's two headers is damaged | `d3e0cd7e` (feature `luks2-header-choice`) |
| LVM on a disk with no partition table (`lvm:VG/LV`), and what a RAID, LVM or LUKS volume leaves in doubt, in its `description` | `2108a855` (feature `volumes-as-linux`) |
| `not_read_note` of a FAT or exFAT folder read in part | `cf7d9d60` (feature `fat-damaged-folders`) |
| `lost_folder_rows`: entries under a folder whose own MFT record is damaged | `1ffd1ab6` (feature `ntfs-damaged-records`) |
| `cdexp_ls`: the times of a deleted XFS name's inode apart from the name (`xfs_recovery.inode_fields`) | `f92685b1` (feature `slack-inode-fields`) |
| `read_failures`, with its note, on analyses that ended in an error or were cancelled | `48d04402` (feature `read-failures-always`) |
| volume `0:zip`: a ZIP near the end of a disk with no partition table, beside the volume the disk starts with (before, only the ZIP was listed) | `600807b4`, `cf635218` (feature `zip-beside-volume`) |
| a damaged or wiped GPT read from its second copy: `partition_table` entries `in` `GPT backup`, and `check-disk`'s regions for what no GPT keeps | `9255b980`, `36516c16` (feature `gpt-backup`) |
| `fat-orphans`' `end_check`: whether a recovered file ends as its type does | `3bd61328` (feature `fat-orphans-end-check`) |
| `fat-orphans`' rows `unplaced@BYTE`: directories that do not fit the volume's geometry, by name and time, nothing read by their cluster numbers | `f719cc7f` (feature `fat-orphans-unplaced`) |
| An XFS file whose inode or list of extents fails its checksum is marked as read past damage (`damage_passed`, and `read_past_damage` in an export) | `bccfce8e` (feature `xfs-checksums-said`) |
| `check-disk`'s `placed` (a region in a file system the partition table does not list) and `fill_pattern` with `by_sector`, `runs` and `runs_total` | `f367459d`, `0559a643` (feature `check-disk-placed`) |
| `owner`'s shared sentences whole on their first row, "(same as [N] above: ...)" on later ones; a note where more than one live entry holds the byte | `58fd313b` |
| errors where a damaged VHDX, qcow2, VDI or DMG read as zeros or other bytes; a split set with a part missing, and a VHD whose end is cut, said on the image line | `36cd81c1`, `cbc21e1e`, `04896bc6`, `3c108659`, `54913c5c`, `7a159da9` |
| `check-disk`'s rows `not readable: ...` (`nonzero` null) for a damaged or missing part of an image, and `disk_not_read` first on the finished job and as a `cdexp_flagged` flag; an older build stops with an error at the first such place | `96954937`, `aeb3928c` (feature `check-disk-not-readable`) |
| a file whose archive ends inside it: `cut_short` on its row and on every read, search and type of it; not hashed, with the reason | `6d515341`, `62e50bb0` (feature `archive-cut-short`) |
| `entry_note` on a live entry's row (what is damaged or odd in it; on ext and XFS, a link whose target could not be read) | `ab01012d` (ext and XFS; no feature) |
| A hashed diff is of the index builds its cost was told by, or reads no file | `fd0a8787` (feature `expect-builds`; with older builds the cost told is the whole volumes', never an estimate's) |
| A hashed diff reads no file past its size in the index (its cost is still a forecast: with a remote side it needs a `confirm_cost`, or a small `fetch_limit`) | `1ce2b3de` (feature `diff-held-sizes`) |
| diff's `fetch_limit`: a run that `cdexp` ends before it asks remote sources for more; with one of at most 4 GiB a hashed diff needs no `confirm_cost`, and the server adds one of 256 MiB itself where the figures are small (`fetch_limit_added`) | `35d3314b` (feature `diff-fetch-limit`) |
| diff's `hash_changed`: only the files whose entries differ already are hashed, inside images too with `into_images` | `c8d81e8a` (feature `diff-hash-changed`) |
| `clock_stretches`: each stretch of times on a wrong clock in fields, with a verdict of a few words; `basis` and `explained_by` on `clock-changes` rows | `c2846b80` (feature `clock-changes-basis`) |
| `earlier_volumes`: the boot sectors of earlier FAT file systems that place directories `fat-orphans` could not, each with the call that indexes its volume | `42e72ada` (no feature) |
| A search whose regular expression takes too long is stopped, and said not to have ended: `pattern_timeout` in `cdexp_flagged`, and the rows it kept come with `partial_rows` and why first | `a089a371` (feature `pattern-timeout`; with an older build no regular expression is sent: `grep` with `regex`, and `grep` of `text-logs`, `systemd-journal`, `search-index` and `unified-log`, are refused) |
| udf-history's `renamed` and `renamed_json`: when an entry got another name in its folder | `7f270b2f` (feature `udf-renamed`) |
| An image of one file system with no partition table, cut short, is said not to be whole (`image_incomplete_note`, and `image_incomplete` in `cdexp_flagged`) | `7ef9914f` (feature `volume-missing-bytes`) |
| `check-image` on a DMG, against the CRC-32s stored in it | `3d2d9295` (feature `check-image-dmg`) |
| `cdexp_stat`: the extended attributes of a file on ext or XFS (`xattrs`) | `9ec4f956` (feature `linux-xattrs`) |
| `cdexp_read_file` with variant `ea` on ext and XFS | `1433f7ab` (feature `linux-xattr-download`) |
| Both of these on Btrfs; on F2FS and EROFS | `dc225829` (feature `btrfs-xattrs`); `3d2ee523` (feature `f2fs-erofs-xattrs`) |
| `cdexp_find` `with_` `user-ea` and `acl`, and `ea` on ext and XFS | `bde8fb83` (feature `find-xattrs`; refused without it) |
| `cdexp_find` `with_` `metacopy` | `f63f9ac7` (feature `overlay-metacopy`; refused without it) |
| `known_bad_copies` of `cdexp_export`: copies that match a known-bad hash set | `12eaf59a` (feature `export-known-bad`) |
| `known_bad_compared` of `cdexp_export`: how much of the volume was looked up in a known-bad hash set | `daaea3e7` (feature `export-known-bad-compared`) |
| `unix_owner` of a file on APFS and HFS+ | `8a802180` (feature `mac-owner`) |
| What macOS keeps in `._NAME` files: `xattrs` in `cdexp_stat`, rows of the analysis `quarantine`, and the offer of it | `e7405f72` (feature `appledouble`; not offered without it) |
| `mac_flags` of a file on APFS and HFS+; `cdexp_find` `with_` `mac-hidden`, `mac-dataless`; `dataless` of an empty folder in `cdexp_ls` | `fcd706b8` (feature `mac-flags`; the filters are refused without it) |
| `cdexp_find` `with_` `ea`, `user-ea` and `acl` on Btrfs, F2FS and EROFS | `437ec63b` (feature `find-xattrs-btrfs-f2fs-erofs`; older builds refuse it there) |
| An APFS folder that macOS keeps for iCloud or another cloud service and has not fetched: `not_here_dirs` of an index job, `dataless` in `cdexp_ls`, and notes that say its files are not on this disk | `a6e7adb2` (feature `apfs-cloud-folders`; an older one lists it as empty or in part, with no word) |
| A file of an overlay whose contents are in a lower layer is refused on EROFS too, and one with no block whose attributes are damaged is refused | `a6e7adb2` (feature `overlay-metacopy-erofs`; an older one reads zeros) |
| The end of files in compressed EROFS images made with `mkfs.erofs -E fragments` or `all-fragments` | `f7f5b0f7` (no feature; an older one can read them wrong, with no error or note, so read, hash or export such files again) |
| A file on EROFS whose map header contradicts itself is refused, as Linux refuses it | `51842676` (no feature; an older one gives bytes, mostly zeros, with no error or note) |
| `event_records_lost` leaves out event logs that were only cleared once | `d8639b4f` (no feature; from `de0861cd` to it, the flag's counts are wrong for such a log, as Windows installed from a prepared (sysprep) image can have) |
| `cdexp_find` `with_` `compressed-end`: the NTFS-compressed files whose contents and hashes older builds gave wrong | `ec4fbf1e` (feature `find-compressed-end`; refused without it). The contents are right from `9f449d0f` on |
| `log_damage`: a `$LogFile` not read whole, first on the job and in `cdexp_flagged` | feature `logfile-damage-fields` (older builds say it in a note, `check-times` in its coverage only) |
| `cdexp_accounts`: the sudo rules that match no account (`sudo_unmatched`) | `fef7609d` (feature `linux-sudo-unmatched`; older builds: how many there are) |
| `journal`: `overwritten_before_delete` on `lifecycles` rows; `fat-orphans`: `summary.volume_geometry` | `3f0d3183`, `5655b4e0` (features `journal-overwritten-before-delete`, `fat-orphans-volume-geometry`; older builds do not give them) |
| ext-deleted: rows whose blocks are not known to be the file's (`blocks_unsure_rows`): another deleted inode names them, or their list can be another file's; blocks that only the journal's block bitmaps show given to another file since are `overwritten` | `f9bb54f9`, `5b47778a`, `259a1160` (no feature: older builds call such rows recoverable, with a hash; the first are marked there too) |
| xfs-deleted and reiserfs-deleted: the same rows, with no hash (`blocks_unsure_rows`); xfs-deleted's hashes of extents that the log does not confirm are marked with any cdexp (`extents_unlogged_rows`) | `72d22a68` (no feature: older builds call such rows free now, with a hash) |
| `check-volume` on XFS: quota records checked too; on FAT and exFAT, the finding `folder` | `b8ea249a`, `c717b954` (no feature) |
| `persistence` on ext and XFS: programs with file capabilities | `371367a5` (feature `persistence-capabilities`) |
| kind `containers` (the containers, pods, images, volumes and registry logins that Docker, Podman and containerd recorded, and what nothing names any more; `root` for a store on a volume of its own; a Linux triage line) | `5c343d33` (feature `containers`) |
| `mail` reads Maildir (Dovecot, Postfix, KMail); a row's `file_ref` (`@N`) in `message` and in `read_bodies` | `31a4aab6`, `15aa334d` (feature `mail-maildir`; refused without it) |
| `mail` reads .eml files and Apple Mail's .emlx, with `file_ref` as for Maildir; a message named by `message` is read whole whatever was read before it | `b3ac96c2` (feature `mail-eml`), `641967f7` (an older one counts them in `clients_not_read`) |
| `mail` gives every text part of a message (an older one gives only the first of an mbox, `.dbx`, `.eml` or Maildir message, and does not say so) | `603e0333` |
| `mail` reads Eudora's mailboxes | `94825e7d` (feature `mail-eudora`) |
| `cdexp_registry` includes a running Windows 11's newest changes, where the hive's logs are shown to be newer than the hive | `01d3f49e` (feature `registry-newer-logs`) |
| `without_logs` of `cdexp_registry`: the hive file alone | `d7a36bb2` (feature `registry-without-logs`; refused without it) |
| `cdexp_registry` leaves out log entries that are older than the hive, and says so (an older one applies them, which can put older contents back) | `fddea847` |
| kind `linuxaudit` (the events of the Linux audit log: sign-ins, commands, account changes, refusals, and numbers missing from the log; a Linux triage line) | `01f5b480` (feature `linuxaudit`) |
| `lnk`, `jumplists`: the arguments, folder and icon that Windows uses, where a shortcut hides them behind an overlong text | `2f374992` (feature `lnk-as-windows`) |
| The link of a disk from `cdexp_open_secret_disk` is in no file. Before: its host and path (never the query, where an Azure or AWS link has its signature) in cdexp's cache, its log of failed opens and an export's manifest, and until this server's next build in the export logs' lines for each file. `cdexp_carve` could write the signature too, into the manifest of the carve's folder, for a disk made of several links or an image opened inside another disk, as could an export with cdexp 0.1.0 | `92823d08` (no feature: an older one writes them with no note) |
| `cdexp_registry` says where newer changes are in a hive's logs and not in the reading, and `out_of_sequence` shows them | `b849e09a` (an older one says only that entries were not applied) |
| Connections to cdexp are kept and used again | `a1bc5abb` (feature `keep-alive`; an older one gets a new connection for each request) |
| Matches with a known-bad set stay after cdexp stops, and are made by `cdexp hashset` too | `5661af9f` (feature `known-bad-kept`), `dbe82f7d` |
| `cdexp_carve` refuses before it makes a folder where the carve could not run, gives `copied_first_bytes`, and asks for `confirm_cost` where over 4 GiB of a disk that is not local is copied first | `b3608435` (feature `carve-plan`) |
| Files of EROFS images made with dedupe; a note where the whole index of a compressed file is zeros, whose bytes and hash are not the file's | `070655e3`, `ed132f08` (no feature; an older one refuses the first, and gives the second with no note) |
| Windows programs installed for one account alone, in `cdexp_system` and kind `launched`, with the accounts that could not be read | `7dccb17c` (feature `system-user-programs`; with an older one they are missing, and `ran_not_installed` can name them: this server's next build says so) |
| Windows answers that were wrong or silent: `persistence` says that it reads nothing of Windows, `tasks` keeps a Windows.old apart, `ps-history` reads every profile, `crypto-inventory` finds SSH keys on Windows and macOS, a forwarded event in `evtx` has its time | `ed242bb2` (no feature; with an older one this server's next build warns in a `persistence` job of 0 rows, and in the help of the others) |
| EROFS images made with both `ztailpacking` and `fragments`: the ends of their files are read right | `f79d186e` (no feature; an older one can give wrong bytes there with no note: index such a volume again after the update) |
| `left_out_no_time` on an `evtx`, `browser-history`, `text-logs` or `journal` job and in `cdexp_flagged`: the rows that a time filter left out because their time is not known | `fba9bcb9` (feature `left-out-no-time`, after 0.1.2; an older one leaves them out with no count) |
| `cdexp_find` `with_` `encrypted`: files and folders that the file system itself encrypts (EFS, fscrypt); and the note "encrypted (fscrypt)" on an entry of ext4 or F2FS | `287aff21` (feature `fscrypt-said`, after 0.1.2; the filter is refused without it, and an older one says nothing of fscrypt on ext4) |
| The browsers of Android in `browser-history`, the `TCC.db` of iOS in `tcc`, the records of other devices in `biome`, with the counts `other_places` and `other_devices` | `b5489f23` (feature `phone-places`, after 0.1.2; an older one answers "none found" for Android's browsers) |
| `header_times_other` of an `evtx` job, and `header_time` of its rows | `09d54204` (feature `evtx-header-time`, after 0.1.2) |
| `system_in_folder` in `cdexp_accounts`, `cdexp_network`, `cdexp_system` and `cdexp_timezone`: a Linux or macOS whose files are in a folder, as in a collection's zip, and were not read | `6c9ce059` (feature `systems-in-folders`, after 0.1.2; an older one gives an empty `found` with no word of it) |
| `elsewhere_count` on ten Windows kinds (files of the kind in `Windows.old`, another Windows folder or a copy, not read), and `installations_count` on `execution` and `launched` | `6c9ce059` (feature `elsewhere`, after 0.1.2) |
| `programs_unlisted` in `cdexp_system`, and `system_component`, `parent_key` and `release_type` of a program | `6c9ce059` (feature `program-system-component`, after 0.1.2) |
| `encrypted` (`efs` or `fscrypt`) on a file that is read, hashed, typed or searched as it is stored, encrypted | `60b42151` (feature `encrypted-said`, after 0.1.2; an older one gives such bytes and hashes with no word of it) |
| `store_packages` in `cdexp_system`, a list of its own with `section`: the Microsoft Store apps of each account | `062b9348` (feature `store-packages`, after 0.1.2; with an older one a note says that they are not listed) |
| `store_package` of a `launched` row | `955398bf` (feature `launched-store-package`, after 0.1.2) |
| A file of NTFS that was deleted together with its folder is listed in that folder, and not under `/$Orphan` | `21f81ead` (after 0.1.2, no feature: an index that has deleted files is made again once; a path in an earlier report can differ, the ref does not) |
| Analysis `persistence` on Windows: Run keys, Winlogon, Startup folders, services, drivers, WMI subscriptions, accounts' COM classes, open commands and Group Policy scripts, and what of them was not read (`persistence_not_whole`) | `4cd64861` (after 0.1.2, feature `persistence-windows`) |
| kind `ai-agents` (the AI agents and AI apps that a volume has or had, for which account, and where each keeps its sessions, prompts, settings and instructions; by names and places, no file is opened; a triage line on every system) | `102ab2b7` (after 0.1.2, feature `ai-agents`) |
| kind `ai-settings` (what the settings files of AI agents start, allow and trust: hooks, MCP servers, permissions, trusted folders, addresses; how many turn a check off and how many files were not read lead the result; a triage line on every system) | `3d80c29a` (after 0.1.2, feature `ai-settings`) |
| `ai-settings` counts the places that look like a command, its arguments or an address and are in no row (`places_not_known`), and the result leads with them | `456f7302` (after 0.1.2, no feature name) |
| `ai-settings` kind `instructions` (rules, skills, commands, subagents and memory of AI agents), and how many of those files have hidden text | `0e10a50a` (after 0.1.2, feature `ai-settings-instructions`) |
| `launched` names apart the programs that only a jump list shows and that no installed program's name matches (`ran_not_compared`); with an older one a note says that they are in `ran_not_installed`, compared with nothing | `c003751d` (after 0.1.2, feature `launched-not-compared`) |
| `ai-agents` names the apps whose places are not known (`apps_not_known`) | `d883a5c6` (after 0.1.2, feature `ai-agents-not-known`) |
| `ai-agents` has the AI apps in Windows' lists of installed programs too (kind `installed`), and the result leads with the registry hives that were not read (`ai_installed_not_read`) | `7c12748d` (after 0.1.2, feature `ai-agents-installed`) |
| The help of `collect` says what a `{name}` in a pattern stands for (`collect_groups`) | `08d2e179` (feature `collect-groups`) |
| `collect` (a dry run: names only) has the targets `ai-agents` (sessions, prompts, settings, rules and logs of AI apps) and `ai-agents-keys` (the files with their sign-ins and keys); neither is a default | `fa127ef7` (after 0.1.2, feature `collect-ai-agents`) |

## Changes that break older callers

- `include_deleted` (true/false) became `deleted`: `include`, `exclude` or `only`.
- Job IDs are `GENERATION-ID` strings such as `30841234512345678901234567890123-3`, not cdexp's bare numbers.
- `cdexp_search_file` reports `stopped` (`max_matches` or `scan_max_bytes`) and `reached_end` instead of
  `complete`.
- `cdexp_read_files` and `cdexp_hash_files` give `next_index` to resume, and `not_read`/`not_hashed` is
  `null` when the left-over list alone would not fit a page.
- `cdexp_job_results` with `where` and an `offset`: the offset counts the where's matching rows. One that no call of
  that where (same job, where and `rows_from`) gave is still used, and the page says first what it skipped
  (`skipped_matches`). One that a page without where gave as next_offset is read as `rows_from` (`offset_read_as`).
  Page on with the `next_offset` a page gives. (Between r1109 and r1110b such an offset was ignored, `offset_ignored`.)
- `cdexp_run_analysis` diff with `hash: true`, where a side's volume is over 4 GiB and either side is not known to be
  local, is refused with an estimate and a `confirm_cost_token`; pass that token as `confirm_cost` to start it.

## Tests

```sh
uv run pytest -q
```

The tests start a real `cdexp gui` over cdexp's own test images, with `CDEXP_CONFIG` and `CDEXP_CACHE`
in a temporary folder. Your saved disks are never touched. They look for cdexp at
`~/AzureVhdExplorer/.venv/bin/cdexp` (where the maintainer's Mac has its cdexp checkout). Elsewhere, point them at your
cdexp checkout with `CDEXP_TEST_CDEXP_SRC` (its fixtures, test helpers and source) and `CDEXP_MCP_CDEXP` (its CLI),
and the fixtures folder with `CDEXP_FIXTURES`. `tests/pin-cdexp.sh` makes a pinned checkout and prints both.

## Consumer evaluation

`evals/run.sh` runs two headless Claude sessions whose only tools are this server: a cover-up case and a
malware triage, on cdexp's test images. Each ends with its findings and a friction log. Score the
findings against `tests/fixtures/ntfs-slack.json` and `ntfs-meta.json` in the cdexp repository; the
friction logs show what to fix next. Both harnesses run the agents on the model in `CDEXP_EVAL_MODEL` (default
`claude-opus-5-5`), so rounds stay comparable when the CLI's default model changes; the real-world one writes it
to `OUTDIR/model.txt`. Runs count against the subscription's usage, with no cost cap.

### On real cases

`evals/realworld/run.sh` gives the same kind of agents six public forensic cases, read over HTTPS
(`CASES="..."` runs only some of them):
- NIST's Hacking Case laptop, with the case's own questions;
- the 2012 NGDC scenario's USB drive, imaged on 2012-07-03 and 2012-07-16, to say what changed;
- two removable media from NIST's Data Leakage Case, one of them reformatted. It tests whether an agent
  reports "not determined" rather than "no evidence";
- the Data Leakage Case's Windows 7 PC: registry, browsers, Outlook, USB and cloud traces, the Recycle Bin
  and a shadow copy, scored against NIST's published answers;
- a Windows 10 desktop from the Africa Digital Forensics CTF 2021 (week 1): Recycle Bin `$I` records, Chrome,
  Edge and Brave history, FileZilla, PowerShell history, prefetch and photo metadata;
- a compromised Ubuntu 14.04 web server from Ali Hadi's Linux forensics workshop: ext4 on LVM, logs,
  accounts and a web shell.

Over three rounds on 2026-10-21, the agents answered the Hacking Case's published questions from the
evidence, without outside knowledge. That covers the owner, computer name, network addresses, hacking
tools, email and IRC identities, and, once the registry and time zone tools existed, the time zone and
install date read directly. They also kept to "not determined" wherever the evidence was out of reach.

### Forensic test images: credits

No image is copied into this repository; the evaluations read them from where their authors publish them.
- **NIST's [Computer Forensic Reference Data Sets (CFReDS)](https://cfreds.nist.gov)** project, which
  catalogues and hosts the Hacking Case and the Data Leakage Case (authors: NIST).
- **[Digital Corpora](https://digitalcorpora.org)**, founded by Simson Garfinkel, and the Naval Postgraduate
  School, for the 2012 National Gallery DC scenario. As Digital Corpora asks of those who use its data, we
  cite: Simson Garfinkel, Paul Farrell, Vassil Roussev and George Dinolt, "Bringing science to digital
  forensics with standardized forensic corpora", *Digital Investigation* 6 (2009), S2-S11, proceedings of
  DFRWS 2009, Montreal, [doi:10.1016/j.diin.2009.06.016](https://doi.org/10.1016/j.diin.2009.06.016).
- **Ali Hadi** (Champlain College), for the compromised web server of his OSDFCon 2019 Linux forensics
  workshop, published on the [Internet Archive](https://archive.org/details/case1-webserver).
- **[DFIR.Science](https://dfir.science)** and the organisers of the **Africa Digital Forensics CTF 2021**, for
  the week 1 Windows 10 image, published on the [Internet Archive](https://archive.org/details/africa-dfirctf-2021-WK01).

## Accessibility

[ACCESSIBILITY.md](ACCESSIBILITY.md) says what to expect, what does not work well, and how to report a barrier.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Report a vulnerability privately, as [SECURITY.md](SECURITY.md) says.

The project's records:

- [docs/guide](docs/guide/README.md): the user guide, one file for each page of the documentation site.
- [docs/stable-builds.md](docs/stable-builds.md): the named builds, what each was tested on, and its known faults.
- [docs/history.md](docs/history.md): every change, with its reasons, its tests and what was not done. It is long: search it.
- [docs/swap-test.md](docs/swap-test.md): the test of the export folder against a second account on the same machine.
- [CLAUDE.md](CLAUDE.md): the rules and decisions that the coding agents working on this repository follow.

## License

MIT; see [LICENSE](LICENSE).

Cloud Disk Explorer itself is AGPL-3.0-or-later. This server runs it as a separate program over HTTP and does
not import or include its code.
