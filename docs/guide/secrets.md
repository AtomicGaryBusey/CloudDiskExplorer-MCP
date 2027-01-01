# Secrets

An agent can open a disk that has a secret address, and it can unlock an encrypted volume. You keep the secret in 1Password, a password manager. The agent gives only the reference of the secret. You approve each use, and the server does not show the secret to the agent.

This function has these limits:

- It operates only on macOS, and a person must be at the computer.
- It does not operate until you set it up.
- We did tests only with the configuration that this page shows.

Usually, this function is not necessary. If you add a disk or unlock a volume in `cdexp`, agents can use it without the secret.

## Before you start

Prepare these items:

- A 1Password vault. Put only secrets for this function in it.
- A command that can read this vault.
- The setting `CDEXP_MCP_OP`: the full path of the command.
- The setting `CDEXP_MCP_SECRET_PREFIX`: the first part that each reference must have. For example, `op://VAULT/cdexp-`.

The server runs `COMMAND read --no-newline REFERENCE` to read a secret, and `COMMAND item create` to store one. The program `op` of 1Password has these functions.

In our tests, the command was a small script that starts `op`. The script used a 1Password service account that can read one vault only. We did no tests of `op` with the 1Password app.

## Store a secret

1. Open a terminal in the folder of the server.
2. Run this command:

   ```sh
   CDEXP_MCP_OP=/full/path/COMMAND .venv/bin/clouddiskexplorer-mcp store-secret --vault VAULT cdexp-disk1
   ```

3. Type the secret two times. The terminal does not show it.
4. Give the reference that the command shows to the agent. For example, `op://VAULT/cdexp-disk1/password`.

If the secret is a key file, add `--file` and the name of the file to the command.

## Approve the use of a secret

1. The agent gives the reference and the purpose.
2. A dialog on the computer shows the operation, the reference and the purpose.
3. Read the dialog. If you agree with it, click **Approve**. If you do not agree, click **Deny**.
4. After you click **Approve**, the server reads the secret and gives it to `cdexp`.

If you do not click in two minutes, the server does not use the secret. After **Deny**, the server does not show a new dialog for 30 seconds.

`cdexp` keeps the secret only in memory. When `cdexp` stops, you must approve the use again.

Versions 0.1.0 and 0.1.1 of `cdexp` write a part of the address of such a disk to files: the host and the path. They do not write the query, which contains the signature of an Azure or AWS link. But there is one exception: an image in such a disk. If you export files from that image with version 0.1.0, or use `cdexp_carve` on it with version 0.1.1, the file `cdexp-manifest.csv` contains the signature. Later versions do not do this.

If a reference does not have the first part that you set, the server does not accept it. It does not show a dialog.
