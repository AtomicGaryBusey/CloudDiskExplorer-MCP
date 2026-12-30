# Secrets

An agent can open a disk whose address is secret, or unlock an encrypted volume, with a secret that is kept in 1Password. The agent gives only the secret's reference. You approve each use, and the agent never sees the secret.

**This works on macOS only, with someone logged in at the Mac. It is off until you set it up, and it was tested with one setup only (below).** You do not need it for most work: a disk that you add with `cdexp add`, and a volume that you unlock in `cdexp` yourself, are open to agents by name.

## What you need

- A 1Password vault for these secrets, and nothing else in it that an agent should not ask for.
- A command that reads that vault without asking: the server runs it as `COMMAND read --no-newline REFERENCE`, and `COMMAND item create` to store a secret. These are the commands of 1Password's own program, `op`. The setup that was tested is a small script around `op` that signs in with a 1Password service account limited to one vault. `op` alone, signed in through the 1Password app, was not tested.
- Two settings: `CDEXP_MCP_OP`, the full path of that command, and `CDEXP_MCP_SECRET_PREFIX`, how every usable reference must begin, for example `op://VAULT/cdexp-`.

## Store a secret

In a terminal, in the server's folder. The command asks for the value twice and does not show it:

```sh
CDEXP_MCP_OP=/full/path/COMMAND .venv/bin/clouddiskexplorer-mcp store-secret --vault VAULT cdexp-disk1
```

For a key file, add `--file disk1.BEK`. The command prints the reference to give the agent, for example `op://VAULT/cdexp-disk1/password`.

## When an agent uses it

1. The agent gives the reference and says what it is for.
2. A dialog on the Mac shows the operation, the reference and the purpose. **Deny** is the default. No answer within two minutes is a Deny, and after a Deny no new dialog comes for 30 seconds.
3. After **Approve**, the server reads the secret and gives it to `cdexp`, which keeps it in memory only.

The disk or the unlock is gone when `cdexp` stops, and needs a new approval after that. A reference that does not begin as you set is refused before any dialog.
