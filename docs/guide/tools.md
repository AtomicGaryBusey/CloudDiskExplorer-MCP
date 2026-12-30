# Tools

You talk to the agent in your own words. It chooses the tools. This page shows what is there, so that you know what you can ask for.

A usual order is: list the disks, look at the volumes, build a volume's index, take a first look at it, read the system's time zone, and then follow what was found.

## Disks and volumes

| Tool | What it does |
|---|---|
| `cdexp_list_disks` | Lists your saved disks |
| `cdexp_disk_info` | Shows a disk's image type and its volumes, and warns where a volume was not closed cleanly |
| `cdexp_volume_info` | Shows what a volume records about itself: serial numbers, labels, and when and by what it was formatted |
| `cdexp_index_volume` | Builds the index of a volume's files. Most other tools need it |
| `cdexp_open_inner`, `cdexp_close_inner` | Opens, and closes, a disk image that is stored as a file on a saved disk |
| `cdexp_open_secret_disk`, `cdexp_unlock` | Opens a disk, or unlocks a volume, with a secret that you approve. See [Secrets](secrets.md) |

## Files

| Tool | What it does |
|---|---|
| `cdexp_ls` | Lists a folder, with deleted entries if asked |
| `cdexp_find` | Finds files by name, folder, size, time, kind or unusual properties |
| `cdexp_stat` | Shows everything the file system records about one file |
| `cdexp_read_file`, `cdexp_read_files` | Reads a part of one file, or the start of many |
| `cdexp_search_file`, `cdexp_search_files` | Searches for text in one file, or in many |
| `cdexp_file_types` | Tells what files really are, and whether the name's extension agrees |
| `cdexp_hash_files` | Gives the MD5, SHA-1 and SHA-256 of whole files |

## Raw bytes

| Tool | What it does |
|---|---|
| `cdexp_read_bytes` | Reads bytes at any place of a disk or a volume |
| `cdexp_search_bytes` | Searches the raw bytes for text, also outside files |
| `cdexp_owner` | Tells which file holds the bytes at a place |
| `cdexp_hash_range`, `cdexp_hash_ranges` | Hashes one range of bytes, or many |

## The system on the disk

| Tool | What it does |
|---|---|
| `cdexp_system` | Shows the installed system: its version, install date, last logon and programs |
| `cdexp_accounts` | Shows the accounts and groups. It never reads the password hashes of Windows accounts |
| `cdexp_network` | Shows the computer's name, network adapters and remembered networks |
| `cdexp_usb` | Shows the USB storage devices that Windows recorded |
| `cdexp_registry` | Reads a key of a Windows registry file |
| `cdexp_timezone` | Finds the time zone that the system was set to |
| `cdexp_zone` | Shows the time zone that you set in `cdexp` for the disk. Agents cannot set it |

## Analyses

| Tool | What it does |
|---|---|
| `cdexp_triage` | Takes a first look at a volume, and says which analyses to run next |
| `cdexp_run_analysis` | Starts an analysis: event logs, browser history, mail, journals, deleted files, a comparison of two disks, and many more |
| `cdexp_analysis_help` | Describes one analysis and its options |
| `cdexp_job_status`, `cdexp_list_jobs` | Follows the work that runs in the background |
| `cdexp_job_results`, `cdexp_job_result_text` | Reads an analysis's results |
| `cdexp_match_hashes` | Finds the same file in the results of several analyses |
| `cdexp_flagged` | Lists what the analyses flagged, and the results that nobody has read yet. Ask for it before a report is written |
| `cdexp_cancel_job`, `cdexp_clear_jobs` | Stops an analysis, or forgets finished ones |

An analysis can take minutes or hours. A very large one is refused at first with an estimate of its time, and the agent must confirm it.

## Decoding

| Tool | What it does |
|---|---|
| `cdexp_decode_text` | Decodes text such as Base64 or URL encoding |
| `cdexp_decode_time` | Turns a raw time value into a date and time |

## Writing

These are off until you turn them on in [Settings](settings.md), except `cdexp_case_notes`.

| Tool | What it does |
|---|---|
| `cdexp_export`, `cdexp_export_range`, `cdexp_export_results`, `cdexp_export_find` | Copies files, bytes, results or a list of files into your export folder. See [Export and provenance](export.md) |
| `cdexp_carve` | Recovers files by their content with PhotoRec, into your export folder |
| `cdexp_case_notes` | Reads the notes and bookmarks of the open case |
| `cdexp_case_note`, `cdexp_bookmark` | Adds a note or a bookmark to the open case, marked as an agent's |

## About the server

| Tool | What it does |
|---|---|
| `cdexp_server_info` | Shows the versions of `cdexp` and of this server |
