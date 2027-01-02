# Secrets

An agent can open a disk that has a secret address, and it can unlock an encrypted volume. You keep the secret in 1Password, a password manager. The agent gives only the reference of the secret. You approve each use, and the server does not show the secret to the agent.

This function has these limits:

- A person must be at the computer. On Windows, the computer must have Windows 11 and Windows Hello. On Linux, it must have a desktop and polkit.
- In release 0.1.1 of the server, this function operates only on macOS and only with 1Password. Windows, Linux and KeePass need a newer version.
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

On Linux, an administrator must also install a file:

1. Use the account that runs the server. Run `.venv/bin/clouddiskexplorer-mcp polkit-policy`.
2. Put the text that the command shows in this file: `/usr/share/polkit-1/actions/io.github.atomicgarybusey.clouddiskexplorer-mcp.use-secret.policy`.

If the account has no password, the server does not use secrets.

### KeePass instead of 1Password

You can keep the secrets in a KeePass database. Install KeePassXC, an open source password manager, and do these steps:

1. In KeePassXC, make a new database. Put only secrets for this function in it.
2. Give the database a key file and no password.
3. Make sure that only your account can read the key file. A program that can read the database and the key file can read all the secrets. On macOS and Linux, the server does not use a key file that other accounts can read. On Windows, the server does not examine this.
4. Add an entry for each secret. For example, `cdexp-disk1`.
5. Set `CDEXP_MCP_KEEPASS_DB` and `CDEXP_MCP_KEEPASS_KEY`. Refer to [Settings](settings.md).
6. Set `CDEXP_MCP_SECRET_PREFIX` to the first part of the references. For example, `keepass://cdexp-`.

The reference of the password in that entry is `keepass://cdexp-disk1/password`.

## Store a secret in 1Password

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
3. Read the dialog. If you agree with it, approve the use:
   - On macOS, click **Approve**.
   - On Windows, use Windows Hello: your PIN, your fingerprint or your face. If Windows uses your face, click **OK**.
   - On Linux, type the password of your account.
4. If you do not agree, click **Deny** or **Cancel**.
5. After you approve, the server reads the secret and gives it to `cdexp`.

The dialog protects you from the agent. It does not protect you from a harmful program that runs with your account. Such a program can show a false dialog, and it can possibly read the secrets itself.

If you do not approve in two minutes, the server does not use the secret. On Windows, the prompt then stays on the screen. Click **Cancel** to close it. Until you close it, the server does not show a new one. After you refuse, the server does not show a new dialog for 30 seconds.

On Linux, if the screen was locked, you can find a prompt when you unlock it. It can be from a request that stopped while the screen was locked. Click **Cancel**. The agent can then make a new request.

`cdexp` keeps the secret only in memory. When `cdexp` stops, you must approve the use again.

Versions 0.1.0 and 0.1.1 of `cdexp` write a part of the address of such a disk to files: the host and the path. They do not write the query, which contains the signature of an Azure or AWS link. But there is one exception: an image in such a disk. If you export files from that image with version 0.1.0, or use `cdexp_carve` on it with version 0.1.1, the file `cdexp-manifest.csv` contains the signature. Later versions do not do this.

If a reference does not have the first part that you set, the server does not accept it. It does not show a dialog.
