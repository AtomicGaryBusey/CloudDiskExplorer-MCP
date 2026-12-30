# Tools

Write your task for the agent in your own words. The agent selects the tools. This page shows which tools there are.

Usually, an agent uses the tools in this sequence:

1. It shows the saved disks and their volumes.
2. It makes the index of a volume.
3. It does an initial examination of the volume.
4. It reads the time zone of the system.
5. It examines the important results fully.

## Disks and volumes

| Tool | Function |
|---|---|
| `cdexp_list_disks` | Shows your saved disks |
| `cdexp_disk_info` | Shows the type of a disk image and its volumes. It tells you if the system did not close a volume correctly |
| `cdexp_volume_info` | Shows the serial numbers and labels of a volume, and the time when a system formatted it |
| `cdexp_index_volume` | Makes the index of a volume. The index is necessary for most of the other tools |
| `cdexp_open_inner`, `cdexp_close_inner` | Opens or closes a disk image that is a file on a saved disk |
| `cdexp_open_secret_disk`, `cdexp_unlock` | Opens a disk or unlocks a volume with a secret, if you approve it. Refer to [Secrets](secrets.md) |

## Files

| Tool | Function |
|---|---|
| `cdexp_ls` | Shows the files in a folder. It can include deleted files |
| `cdexp_find` | Finds files by their name, folder, type or unusual properties |
| `cdexp_stat` | Shows all metadata of one file |
| `cdexp_read_file`, `cdexp_read_files` | Reads a part of one file, or the start of many files |
| `cdexp_search_file`, `cdexp_search_files` | Searches for text in one file, or in many files |
| `cdexp_file_types` | Finds the type of a file from its contents. It shows if the extension of the name does not agree |
| `cdexp_hash_files` | Calculates the MD5, SHA-1 and SHA-256 hashes of full files |

## Bytes

| Tool | Function |
|---|---|
| `cdexp_read_bytes` | Reads bytes from a position on a disk or a volume |
| `cdexp_search_bytes` | Searches all the bytes for text, which includes the bytes that are not in a file |
| `cdexp_owner` | Shows which file contains the byte at a position |
| `cdexp_hash_range`, `cdexp_hash_ranges` | Calculates the hashes of one or more groups of bytes |

## The system on the disk

| Tool | Function |
|---|---|
| `cdexp_system` | Shows the version of the system, the installation date, the last person who used it, and its programs |
| `cdexp_accounts` | Shows the accounts and groups. It does not show password hashes |
| `cdexp_network` | Shows the name of the computer, its network adapters and the networks that it used |
| `cdexp_usb` | Shows the USB storage devices that Windows recorded |
| `cdexp_registry` | Reads a key of the Windows registry |
| `cdexp_timezone` | Finds the time zone of the system |
| `cdexp_zone` | Shows the time zone that you set in `cdexp` for the disk. An agent cannot set it |

## Analyses

| Tool | Function |
|---|---|
| `cdexp_triage` | Does an initial examination of a volume, and shows which analyses are applicable |
| `cdexp_run_analysis` | Starts an analysis. There are analyses for event logs, web browsers, e-mail, deleted files and many other types of data. One analysis compares two disks |
| `cdexp_analysis_help` | Tells the agent how to use an analysis and its options |
| `cdexp_job_status`, `cdexp_list_jobs` | Shows the analyses that are in progress, and those that are completed |
| `cdexp_job_results`, `cdexp_job_result_text` | Reads the results of an analysis |
| `cdexp_match_hashes` | Finds the same file in the results of different analyses |
| `cdexp_flagged` | Shows the important results, and the results that the agent did not read. Tell the agent to use it before it writes a report |
| `cdexp_cancel_job`, `cdexp_clear_jobs` | Stops an analysis, or removes the completed analyses from the list |

An analysis can continue for some minutes or for many hours. If an analysis is very large, the server first gives the agent an estimate of the time. The analysis starts only if the agent accepts the estimate.

## Encoded data

| Tool | Function |
|---|---|
| `cdexp_decode_text` | Decodes text, for example text in the Base64 encoding |
| `cdexp_decode_time` | Changes a recorded time value into a date and a time |

## Export and cases

An agent can use `cdexp_case_notes`, unless you set `CDEXP_MCP_HIDE_SOURCES`. To let it use the other tools of this table, change the applicable [settings](settings.md).

| Tool | Function |
|---|---|
| `cdexp_export`, `cdexp_export_range`, `cdexp_export_results`, `cdexp_export_find` | Exports files, bytes, results or a list of files. Refer to [Export and provenance](export.md) |
| `cdexp_carve` | Recovers files from their contents with the program PhotoRec, and writes them in the export folder |
| `cdexp_case_notes` | Reads the notes and bookmarks of the open case |
| `cdexp_case_note`, `cdexp_bookmark` | Adds a note or a bookmark to the open case. The case shows that an agent wrote it |

## The server

| Tool | Function |
|---|---|
| `cdexp_server_info` | Shows the versions of `cdexp` and the server |
