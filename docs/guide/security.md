# Security model

## What the server protects

- **The addresses and keys of your disks.** Agents use the names of the saved disks. The server does not accept a web address or a path on your computer as a disk. `cdexp` removes access tokens from its error messages.
- **The evidence.** The server and `cdexp` only read it.
- **The files on your computer.** The tools of the server can write files only in the export folder.
- **The record of a case.** Agents can write in it only if you change a setting. Each line shows that an agent wrote it.
- **The connection to `cdexp`.** The server starts its own `cdexp`, and only your computer can connect to it. A random token protects the connection. The token is not in the results, the error messages or the logs.

## Data from the disk

An attacker can write the file names, the file contents and the other data on a disk. Such data can look like instructions for the agent.

The server identifies this data as untrusted. If a name contains characters that hide text or change its sequence, the server also shows the codes of these characters. This decreases the risk, but it does not remove it. Before you use the report of an agent, examine what the agent did.

## What the server does not protect

- An agent can read all data on all the disks that you saved in `cdexp`. The client sends the data that the agent reads to your artificial intelligence (AI) service. Make sure that the rules of your case let you do this.
- The setting `CDEXP_MCP_HIDE_SOURCES` hides only the source of a disk. It does not hide names in the data of the disk.
- These limits apply only to the tools of this server. If you let an agent run commands on your computer, the agent can do more.
- Other programs that use your account can do all that you can do.

## Report a security problem

Do not write about the problem in public. Use the procedure in the [security policy](../../SECURITY.md).
