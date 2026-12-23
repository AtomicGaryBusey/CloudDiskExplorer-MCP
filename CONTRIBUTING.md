# Contributing to CloudDiskExplorer-MCP

Thank you for helping. This server gives AI agents access to forensic evidence. Two things matter more than anything
else here: an agent must not be misled by a result, and nothing in the evidence may give an agent, or whoever wrote
the evidence, more access than the examiner allowed.

Everyone taking part follows the [code of conduct](CODE_OF_CONDUCT.md). What a
person has to read or answer also follows [ACCESSIBILITY.md](ACCESSIBILITY.md#for-contributors).

- [Which repository](#which-repository)
- [Development setup](#development-setup)
- [Project layout](#project-layout)
- [Tests](#tests)
- [Code style](#code-style)
- [Rules for tools](#rules-for-tools)
- [Commits and pull requests](#commits-and-pull-requests)
- [Reporting bugs](#reporting-bugs)
- [License](#license)

## Which repository

The server reads no disk itself. It drives [Cloud Disk Explorer](https://github.com/AtomicGaryBusey/CloudDiskExplorer)
(`cdexp`) through its local HTTP API. If `cdexp` gives the same wrong result on the command line or in its GUI, the
change belongs in that repository. This one holds the tools, what they accept and return, their limits, export and
provenance, secrets and the process handling.

## Development setup

You need Python 3.13, [uv](https://docs.astral.sh/uv/), git, and a source checkout of Cloud Disk Explorer: the tests
use its test images and helpers, which an installed package does not have.

```sh
git clone https://github.com/AtomicGaryBusey/CloudDiskExplorer.git
cd CloudDiskExplorer
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -e '.[dev]'
cd ..

git clone https://github.com/AtomicGaryBusey/CloudDiskExplorer-MCP.git
cd CloudDiskExplorer-MCP
uv sync
```

Tell the tests where that checkout is, by its full path, and run them:

```sh
export CDEXP_TEST_CDEXP_SRC=/path/to/CloudDiskExplorer
uv run pytest -q
```

On Windows, in PowerShell, install into `.venv\Scripts\python.exe` in place of `.venv/bin/python`, and name the
command as well:

```powershell
$env:CDEXP_TEST_CDEXP_SRC = 'C:\path\to\CloudDiskExplorer'
$env:CDEXP_MCP_CDEXP = 'C:\path\to\CloudDiskExplorer\.venv\Scripts\cdexp.exe'
uv run pytest -q
```

To try your change with an agent, register your checkout as the README's [Setup](README.md#setup) shows, and restart
the client: a running server keeps the code it started with.

## Project layout

| Path | Contents |
|---|---|
| `src/clouddiskexplorer_mcp/server.py` | The tools: their descriptions, arguments and results |
| `src/clouddiskexplorer_mcp/client.py`, `process.py` | cdexp's HTTP API, and the `cdexp gui` process behind it |
| `src/clouddiskexplorer_mcp/export.py`, `privateroot.py`, `winfs.py` | Export folders, the provenance log, and the checks that a folder is private |
| `src/clouddiskexplorer_mcp/vault.py` | Secrets from 1Password, each use approved by a person |
| `src/clouddiskexplorer_mcp/textutil.py`, `timeconv.py`, `filetypes.py` | Text, times and file signatures |
| `tests/` | pytest tests, run against a real `cdexp gui` |
| `evals/` | Whole examinations done by an agent, to find what misleads it. They use a model subscription; you do not need them for a pull request |
| `docs/` | Deployment, and the record of named stable builds |
| `CLAUDE.md` | The maintainers' setup, standing decisions and rules |
| `docs/history.md` | The maintainers' working record: reviews, evaluation rounds, design notes and measurements, with the reasons for many decisions |

## Tests

Every change needs tests, and the whole suite must pass.

- The tests start a real `cdexp gui` on Cloud Disk Explorer's own test images, with its configuration and cache in a
  temporary folder. Your saved disks are not touched.
- A bug fix comes with a test that fails without the fix. Check that it does: undo the fix, and watch it fail.
- A new limit or refusal is tested on both sides of the line.
- Anything that shows text from evidence is tested with hostile text: control and direction-changing characters, and
  text written as instructions to an agent.
- Use synthetic data, or Cloud Disk Explorer's fixtures. Never commit evidence, real SAS URLs, keys or tokens, or
  anything that names a real case or person.
- Say in the pull request which system you ran them on. Paths, permissions and processes differ between Windows,
  macOS and Linux, and there is no automatic test run on GitHub yet.

## Code style

There is no formatter or linter configured. Match the code around you: type hints on public functions, lines up to
about 120 characters, small direct functions, and comments that say why. Prefer the standard library; a new
dependency needs a good reason, given in the pull request.

Do not import `cdexp` or copy its code. The server runs it as a separate program and uses only its documented
[HTTP API](https://github.com/AtomicGaryBusey/CloudDiskExplorer/blob/main/docs/reference/gui-api.md). The licenses
differ too: `cdexp` is AGPL-3.0-or-later, this server is MIT.

## Rules for tools

Read [SECURITY.md](SECURITY.md) first; its invariants are requirements.

- **Read-only, unless a person allowed more.** A tool that writes files or case records, or uses a secret, needs a
  gate that a person sets outside the agent's reach, off by default. An argument is never such a gate. A few tools
  change only cdexp's own working state (its index cache, jobs and in-memory disks) and have no such gate. The table
  at the top of the README lists every tool that is not read-only, with its gate or limit: add yours there.
- **Disks by saved name.** No tool takes a URL or a path on the examiner's computer for a disk.
- **Evidence is data.** File names, contents and rows can hold text written to steer an agent. Return it as
  evidence, never as part of the server's own advice.
- **Say what is missing.** A result cut by a limit, a file not read or a page that is not the last says so, and says
  how to go on. An empty answer must not look like "there is none" when it means "not looked at".
- **Bound everything**: time, memory, bytes read and the size of a result.
- **No secret in a result, log, error or command line**: not the GUI's token, a download ticket or a source URL.
- **Do not guess.** A time with no known zone is not UTC, and a value cdexp marks as uncertain stays marked.
- **Keep callers working.** Renaming a tool, an argument or a field, or changing its meaning, goes in the README's
  "Changes that break older callers".

A tool's description is what an agent reads when it chooses, so treat it as code: short, exact, and checked against
what the tool does. Update the README with it.

## Commits and pull requests

- One logical change to a commit. The first line says what changed; the body says why, with numbers you measured.
- For a large change, open an issue first, so nobody builds the wrong thing.
- In the pull request, say what an agent or examiner sees differently, which `cdexp` version you tested with, and
  whether a newer one is needed.
- You may use AI tools. You are responsible for the result: read it, run it, and be able to explain it.

## Reporting bugs

**Never report a security vulnerability in a public issue.** Report it privately: see
[SECURITY.md](SECURITY.md#reporting-a-vulnerability).

For anything else, [open an issue](https://github.com/AtomicGaryBusey/CloudDiskExplorer-MCP/issues/new/choose) and
choose a form. Give the tool call and its result rather than the agent's description of it, and what
`cdexp_server_info` returns. Remove evidence names, URLs, tokens and case details first, and never attach evidence.

## License

This server is licensed under the [MIT License](LICENSE). By contributing, you agree that your contributions are
licensed under the same terms.
