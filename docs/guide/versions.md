# Applicable versions of cdexp

Use each version of this server with the version of `cdexp` that passed our tests with it. The [record of named pairs](../stable-builds.md) shows them.

Do not use version 0.1.0 of `cdexp`. This server cannot operate with it.

If you use a different version, the server reads from `cdexp` which functions it has. If a tool or an option is not available, the server gives an error message. The message tells you which version is necessary.

To see which versions you use, tell the agent to use `cdexp_server_info`. It shows the version and the commit of `cdexp`, and the commit and the tag of the server.
