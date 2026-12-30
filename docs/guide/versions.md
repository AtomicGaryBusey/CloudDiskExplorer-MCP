# Which cdexp it needs

Use each named build of this server with the `cdexp` build that its entry in [stable-builds.md](../stable-builds.md) names. The two were tested together.

`cdexp` 0.1.0 is too old for this server.

With another `cdexp`, the server asks it which features it has. A tool or an option that needs a newer `cdexp` is refused, and the message says which one it needs. The server does not leave the option out and answer as if you had not given it.

To see what is running, ask the agent for `cdexp_server_info`. It gives the version and commit of `cdexp`, and the commit and tag of this server.
