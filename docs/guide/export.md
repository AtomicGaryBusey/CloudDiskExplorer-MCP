# Export and provenance

An agent can copy files out of a disk only if you set `CDEXP_MCP_EXPORT_ROOT` to a folder ([Settings](settings.md)). The folder must exist, and only your account may have access to it: the server refuses a shared one. A folder that a cloud service copies elsewhere gets a warning.

**Exported files are evidence. Treat them as possibly malicious, and never run them.**

## What can be exported

| Tool | What it writes |
|---|---|
| `cdexp_export` | Files and folders, with NTFS alternate data streams beside their files as `NAME[STREAM]` |
| `cdexp_export_range` | A range of bytes, or several joined in order, as one file: for example, a deleted file found in unused space |
| `cdexp_export_results` | All rows of a finished analysis, as CSV |
| `cdexp_export_find` | The list of everything that a file search matches, as CSV: names, sizes and times, never contents |
| `cdexp_carve` | Files that PhotoRec recovers by their content. Off unless `CDEXP_MCP_CARVE` is `1` |

## Where it goes

- Each export gets a new folder inside yours. An export never writes into a folder that exists, and never replaces a file.
- The agent may name the folder. Names that lead outside your folder are refused.
- An export stops before your disk is full.
- The files and folders are private to your account. On Windows, SYSTEM and Administrators have access too.

## The log

Each export folder holds `cdexp-mcp-provenance.jsonl`. `cdexp_export` and `cdexp_carve` also leave `cdexp`'s own list, `cdexp-manifest.csv`. A second log, in `.cdexp-mcp` inside your export folder, records every export.

The log is text, with one JSON record on each line:

| Record | What it says |
|---|---|
| `export_request` | Only in the second log: what was asked, written before `cdexp` starts. If nothing follows it, the export was interrupted as it began |
| `export` | The time, the agent's stated purpose, the disk and volume, the versions of both programs, and the computer and account |
| `file` | For each file: where it came from, its size, its MD5, SHA-1 and SHA-256, and, for a file of the disk's file system, all the times and attributes recorded for it |
| `end` | How the export ended, and what could not be copied |

The server reads each written file again and compares it. `verified: true` means that the size and all three hashes are the same. A log with no `end` record belongs to an export that was interrupted.

## CSV files

In an export of results, a text that a spreadsheet would run as a formula has one `'` in front. Take off the first `'` for the exact value.

A search with more than 200,000 matches is not exported: ask for a narrower one, and save the parts.
