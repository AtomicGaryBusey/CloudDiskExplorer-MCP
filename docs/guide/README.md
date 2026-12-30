# Cloud Disk Explorer for AI agents

The MCP server lets an AI agent examine disks with [Cloud Disk Explorer](https://github.com/AtomicGaryBusey/CloudDiskExplorer) (`cdexp`). It is a separate program that runs on your own computer, beside `cdexp`. The agent asks the server; the server asks `cdexp`; `cdexp` reads the disk.

The agent works on disks that you added to `cdexp` first. It uses their saved names, and never sees the address or the key of a cloud snapshot.

## What an agent can do

- List your saved disks and their volumes, and build a volume's index of files.
- List, search, read and hash files: deleted ones, and the unused space behind a file's end, too.
- Read the Windows registry, accounts, network settings and connected USB devices, and the system's time zone.
- Run `cdexp`'s analyses, for example event logs, browser history, a file system's journal, or recovery of deleted files.
- Search the raw bytes of a disk or a volume, also outside its files.
- Open a disk image that is stored as a file on one of your disks.
- Copy files out, with a log of where each came from, if you give it a folder for that. See [Export and provenance](export.md).

## What an agent cannot do

- Change the evidence. The server and `cdexp` only read it.
- Add or remove your saved disks, or call Azure, AWS or Google Cloud to list, create or delete anything. (`cdexp` does read a disk that you saved from there.)
- Write files outside the export folder. With no export folder, it cannot export at all.
- Write in an open case's examination record, unless you allow it.

`cdexp` keeps files of its own while an agent works: indexes and copies of what it read, in its cache folder, and the results of analyses, which it removes when it ends normally.

## Before you rely on an answer

An agent can read a result wrongly, or miss one. Treat its report as a colleague's draft: check each finding that matters in `cdexp` itself. File names and contents come from the disk under examination, and can be written to mislead a reader, human or not.

## Pages

- [Set up](setup.md)
- [Settings](settings.md)
- [Tools](tools.md)
- [Export and provenance](export.md)
- [Secrets](secrets.md)
- [Security model](security.md)
- [Which cdexp it needs](versions.md)
