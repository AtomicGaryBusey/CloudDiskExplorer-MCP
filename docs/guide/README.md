# Cloud Disk Explorer for AI agents

With this server, an artificial intelligence (AI) agent can examine disks with [Cloud Disk Explorer](https://github.com/AtomicGaryBusey/CloudDiskExplorer) (`cdexp`). The server uses the Model Context Protocol (MCP). It is a program on your computer, and it operates together with `cdexp`:

1. The agent sends a request to the server.
2. The server sends the request to `cdexp`.
3. `cdexp` reads the disk.

Before an agent can use a disk, you must add the disk to `cdexp`. The agent uses the name that you gave to the disk. The server does not show the agent the key or the access token of a cloud snapshot.

## What an agent can do

An agent can do these tasks:

- Show your saved disks and their volumes, and make the index of a volume.
- Find, read, search and hash files. This includes deleted files and the unused space after the end of a file.
- Read the Windows registry, the accounts, the network settings and the time zone.
- Find which USB storage devices Windows recorded.
- Run the analyses of `cdexp`. For example, an analysis can read event logs or the history of a web browser, or recover deleted files.
- Search all the bytes of a disk or a volume, which includes the bytes that are not in a file.
- Open a disk image that is a file on one of your disks.
- Export files, if you set an export folder. Refer to [Export and provenance](export.md).

## What an agent cannot do

- An agent cannot change the evidence. The server and `cdexp` only read it.
- An agent cannot add or remove your saved disks.
- An agent cannot make or delete data in your cloud accounts. But `cdexp` reads the disks that you saved from there.
- An agent can write files only in the export folder. If you do not set an export folder, the agent cannot export.
- An agent cannot write in the record of a case. If you change a setting, it can add notes and bookmarks.

If the agent waits for the answer of a tool for more than one minute, macOS and Windows do not go to sleep automatically during that time. A long analysis can continue after the tool gives its answer. `cdexp` 0.1.2 and later versions also prevent automatic sleep during an analysis of more than one minute. With `cdexp` 0.1.1, the computer can go to sleep during the analysis, and the analysis stops until you use the computer again. You can still put the computer to sleep. To change this, refer to [Settings](settings.md).

`cdexp` writes its own files while an agent works. It keeps indexes and copies of the data that it read in its cache. It also keeps the results of the analyses. When `cdexp` stops correctly, it deletes these results.

## Before you use a result

An agent can make an error, or not find an important fact. Examine each important result again in `cdexp`.

File names and file contents come from the disk that you examine. A person can write them to give you, or the agent, incorrect information.

## A known problem

In one test run on one Windows ARM64 laptop, the server did not get a connection to `cdexp gui` in some calls. The cause is unknown. We did not get the same result again.

If there is no connection in 10 seconds, the server tries one more time. It writes each occurrence in its log. The program that starts the server keeps this log. If you get the error "no connection to the cdexp gui server", send us the log with your report.

## Pages

- [Set-up](setup.md)
- [Settings](settings.md)
- [Tools](tools.md)
- [Export and provenance](export.md)
- [Secrets](secrets.md)
- [Security model](security.md)
- [Applicable versions of cdexp](versions.md)
