# Export and provenance

An agent can export files only if you set an export folder. To do this, use the setting `CDEXP_MCP_EXPORT_ROOT`. Refer to [Settings](settings.md).

The export folder must be there before you set it. The server does not use a folder that other accounts can change. If a cloud service makes copies of the folder, the server tells you.

**CAUTION: Do not open exported programs or documents on a computer that you use for other work. They are evidence, and they can contain software that causes damage.**

## What an agent can export

| Tool | What it writes |
|---|---|
| `cdexp_export` | Files and folders. If an NTFS (Windows file system) file has alternate data streams, each stream becomes a file with the name `NAME[STREAM]` |
| `cdexp_export_range` | A group of bytes as one file. For example, this can be a deleted file in the unused space |
| `cdexp_export_results` | All rows of a completed analysis, as a file of comma-separated values (CSV) |
| `cdexp_export_find` | The list of all files that agree with a search, as CSV. The list gives names, dimensions in bytes and times. It does not give the contents |
| `cdexp_carve` | Files that the program PhotoRec recovers from their contents. The setting `CDEXP_MCP_CARVE` must be `1` |

## Where the files go

- Each export makes a new folder in the export folder. It does not write in a folder that was there before, and it does not replace a file.
- The agent can give the new folder a name. The server accepts only a name that stays in the export folder.
- An export stops before your disk is full.
- Only your account can read the files. On Windows, the accounts SYSTEM and Administrators can also read them.

## The provenance log

Each new folder contains the log `cdexp-mcp-provenance.jsonl`. The tools `cdexp_export` and `cdexp_carve` also write the list `cdexp-manifest.csv`. A second log in the folder `.cdexp-mcp` of the export folder records all exports.

A log is a text file. Each line is one record in the JSON (JavaScript Object Notation) format:

| Record | Contents |
|---|---|
| `export_request`, `carve_request` | The request of the agent. The server writes it only in the second log, before `cdexp` starts an export of files. If no other record comes after it, the export stopped at its start |
| `export`, `carve` | The time, the purpose that the agent gave, the disk, the volume, the versions of the programs, the computer and the account |
| `file`, `carved_file` | The source of the file, its dimension in bytes, and its MD5, SHA-1 and SHA-256 hashes. For a file of the file system, the record also gives its times and attributes |
| `not_exported` | A file that is missing from the export, and the cause |
| `end` | The result of the export |

After an export, the server reads each file again and calculates its hashes again. The text `verified: true` shows that the dimension and the three hashes agree. If a log has no `end` record, the export did not complete.

## CSV files

A spreadsheet can use some text as a formula. To prevent this, the export puts the character `'` before such text. To get the initial value, remove the first `'`.

The server does not export the list of a search that finds more than 200,000 files. Tell the agent to divide the search into smaller searches.
