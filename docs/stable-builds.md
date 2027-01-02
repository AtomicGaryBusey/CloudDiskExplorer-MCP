# Named stable builds of the MCP server

A named stable build is the only build of this server that is deployed on another machine (a platform session's
`uv run --directory` registration) or handed to an evaluation. Commits in between are tested (each passes the full
suite on the Mac before it is pushed), but nothing deployed depends on them. This is the owner's decision of
2026-12-04, made when cdexp began naming its own stable builds (its `docs/stable-builds.md`), so that a deployed pair
of cdexp and this server is a known pair.

## Tiers

The same as cdexp's:

| Tier | Platforms | What it does |
|---|---|---|
| 1 | macOS (this session's Mac), Windows 11 x64 | Both must pass before a build is named |
| 2 | Windows 11 ARM64, Linux ARM64, Linux x64 (from 2026-12-30) | Run each named build and report; a failure there blocks the next name, not this one |

**Pairs that must not be made (2026-12-23):** a server without commit "Damaged and incomplete images are told as such" with a cdexp
that has 54913c5c, in blind examinations (`CDEXP_MCP_HIDE_SOURCES`): that cdexp names an incomplete split set's part files in the image
line, and only that commit hides them.

## The steps

1. **Every commit.** Its tests, a mutation check where source changes, and the full suite on the Mac, before it is
   pushed (CLAUDE.md).
2. **A candidate.** This session picks a commit and asks the Windows x64 session for a whole run at it (the full
   suite, as in docs/history.md's "Overnight item h"), stating the Mac's own counts and time at that commit and the cdexp
   commit or stable tag it was tested against.
3. **The verdict.** A tier-1 run passes with 0 failed and 0 errors, each skip having its known reason (Windows: the
   symbolic-link tests without Developer Mode, the POSIX-only stand-ins, the POSIX shell harness), and with a passed
   count near the Mac's. Without cdexp or its fixtures (`CDEXP_MCP_CDEXP`, `CDEXP_FIXTURES`, or the pin's
   `CDEXP_TEST_CDEXP_SRC`) conftest skips every test, so such a run looks green and tests nothing: it is no pass. The
   report names the cdexp commit the run used.
   **The cdexp a run uses is a test checkout, never a deployed cdexp-stable** (RTX, 2026-12-04): conftest's fixture
   scripts run cdexp's own test helpers (hivewriter and several of its `tests/test_*.py` modules, which import pytest)
   with cdexp's Python, and cdexp-stable's venv is built from `requirements.lock` alone, so those fixtures fail in
   setup. Use a checkout of cdexp at the paired tag (or commit) with its test requirements installed
   (`requirements-test.lock`), or `tests/pin-cdexp.sh` on POSIX, and set `CDEXP_MCP_CDEXP` and `CDEXP_FIXTURES` from it.
   **On Windows, pass `--basetemp` outside the user's profile folders** (x64 and RTX, 2026-12-10): pytest's default
   basetemp is under `AppData\Local\Temp`, and where an ancestor folder (there, `AppData`) carries an access entry
   letting another principal change it, the export root check correctly refuses every export made under it, and
   about 53 export tests fail together (all naming that folder). Use a folder whose list grants only SYSTEM,
   Administrators and this account, for example a fresh child of a private runs folder.
   **On Linux, a `--basetemp` whose parent already exists must not be group-writable** (ZGX, 2026-12-10: under Ubuntu's
   umask 0002, 61 export tests refused it): conftest's umask 022 applies only to what the run makes. Make it 0700.
   **On any machine where other pytest runs share the user, pass a `--basetemp` of the run's own** (the Mac,
   2026-12-12: twice, 17 and 91 failures, every one a saved test disk gone mid-run; each rerun with its own basetemp
   passed). pytest's default basetemp is one of `pytest-of-USER/pytest-N`, and each run keeps only the three newest,
   so another session's pytest runs can delete a running suite's folder and its cdexp config. An absent folder in a
   private scratch directory does it.
4. **The name.** When both tier-1 platforms pass, this session names the build `mcp-stable-YYYYMMDD` (a letter after
   it for a second one the same day): it adds the record below, tags the commit with a tag of that name **signed with
   the cdexp release key** (owner decision, 2026-12-04), and pushes both to `origin` (Hobby Forgejo and GitHub).
   Signing, as cdexp's `tools/release.py` does it, with nothing written to disk or to git config: start a throwaway
   ssh-agent; pipe `op-agents read "op://VAULT/RELEASE-KEY-ITEM/private key?ssh-format=openssh"` into
   `ssh-add -q -` with that agent's `SSH_AUTH_SOCK`; check with `ssh-add -L` that it holds the key
   `release/release-key.pub` names; `git -c gpg.format=ssh -c user.signingkey=release/release-key.pub tag -s TAG
   COMMIT -m MESSAGE`; kill the agent. Then check it: `git -c gpg.format=ssh -c
   gpg.ssh.allowedSignersFile=release/allowed_signers tag -v TAG` prints `Good "git" signature for cdexp-release`.
5. **Tier 2.** RTX (Windows 11 ARM64) and the ZGX session (Linux ARM64, and Linux x64 on an Azure VM) run the named build and report; their results are
   added to its record.
6. **Using it.** A platform session deploys the newest `mcp-stable-*` tag, with the cdexp build its record names (a
   cdexp `stable-*` tag where there is one), as [deployment.md](deployment.md) says; an evaluation round pins both.
7. **The guide.** docs/guide on main is published for readers who install the newest named build. A text on something no
   named build has yet says "only versions after TAG"; when a build that has it is named, take those words out.

## The record of each named build

Newest first. Each record is written when the build is named; tier 2's results are added when they come.

<!-- Template:
### mcp-stable-YYYYMMDD: COMMIT (date named)

cdexp: the commit or stable tag it was tested against.

| Platform | Tier | Suite | Time |
|---|---|---|---|
| macOS | 1 | N passed, 0 failed, N skipped | N min |
| Windows 11 x64 | 1 | | |
| Windows 11 ARM64 | 2 | (pending) | |
| Linux ARM64 | 2 | (pending) | |
| Linux x64 | 2 | (pending) | |

Not verified: what no run covered.
-->

### mcp-stable-20270102b: 11a0e8b4 (named 2027-01-02, 06:06 PST, tag object 4629626c3dd67d22b2d9cbd7b6d00b9ff5a33a1e)

cdexp: `stable-20270102b` (1e7c91a4, tag object 991471903fdff045c87c172afaeb62dc0472a61c).

New since 20270102:

- **`cdexp_accounts` gives every account of a busy Linux disk.** Log lines and names that only the logs have are cut first, and the answer says so. In each pair before, back to cdexp 60f660bc, such an answer could be "too large for a page" with no account.
- **`cdexp_disk_info`, `cdexp_timezone` and `cdexp_list_disks` fit a page.** A disk with thousands of partitions gave 1.5 MB. Long lists come in pages (`offset`, `next_offset`).
- **`ai-settings` leads with files of instructions that hold hidden text**, apart from checks that are off. It names places that look like a command and are in no row.
- **Browser history names the AI service of an address**, and triage points to it.
- The README says that secrets work on Windows 11 and on a Linux desktop too.
- **Text in older encodings:** where the server shows it as cp1252, it says that this is a guess. So does UTF-16 that has no mark and is read by its characters alone. (Its order is still not told: such text in big-endian order can come with wrong letters, as in each pair before, and now with that note.) A byte search for letters outside ASCII says which of their forms it did not look for.

Known limit (cdexp 1e7c91a4, and the pairs 20270101c and 20270102 too; not the public cdexp 0.1.2): where a path has a letter outside ASCII and no live entry has exactly that path, cdexp can answer with an internal error ("'SharedIndex' object has no attribute '_folded_at'") and not with "not found" or another spelling. This server passes it on as an error: it says nothing of whether the file is there. Use the exact spelling that cdexp_ls or cdexp_find gives.

| Machine | Tier | MCP suite | Time |
| --- | --- | --- | --- |
| macOS | 1 | 13,724 passed, 0 failed, 92 skipped | 6 min (six parts at once) |
| Windows 11 x64 | 1 | 13,683 passed, 0 failed, 133 skipped; `tests/test_keepass.py` with the real KeePassXC 2.8.0: 31 passed, 0 failed, 3 skipped | 29 min |
| Windows 11 ARM64 (RTX) | 2 | running when named | |
| Linux ARM64 (ZGX) | 2 | 13,714 passed, 0 failed, 102 skipped | 22 min |
| Linux x64 (a cloud machine, from ZGX) | | running when named | |

With the public cdexp 0.1.2 (8e817651), on macOS: 13,668 passed, 0 failed, 148 skipped.

Windows Hello was tried live on Windows x64 (approved with the PIN, and a cancel), with the pair before this one.

cdexp's own whole runs of 1e7c91a4, as its session and the machines reported them: macOS, every part passed (of the 998 checks of its window, the first 2 failed once, and a repeat of all 1,024 passed); Linux ARM64 12,416 passed, 0 failed; Windows x64 12,394 passed, 0 failed; Windows ARM64 12,399 passed, 0 failed.

The outside engineering review verified 11a0e8b4: no answer is worse than that of 20270102. It had refused two commits before it for the order of UTF-16's bytes.

Rollback: 20270102.

Deployed: this Mac, 2027-01-02 06:06 PST (cdexp_server_info: both commits, the tag, not dirty; cdexp doctor 23 ok, 2 missing).

### mcp-stable-20270102: 267705be (named 2027-01-01, 22:38 PST, tag object 255e752db1e359587015354ef181bc5153c638e8)

cdexp: `stable-20270102` (33d03d04, tag object 274f0b81d8976f1ca6b87d4a689b67a4485a88b7).

New since 20270101c:

- **Approval of secrets on Windows 11 (Windows Hello) and on a Linux desktop (polkit), and secrets from KeePass.** The owner has seen each prompt. A Linux administrator first installs the policy file (`polkit-policy`).
- **`launched` no longer names an installed program as not installed** because only a jump list shows it: such programs are compared by name, and those with no match are in `ran_not_compared`.
- **Two wrong facts of `persistence` on Windows are corrected:** drivers whose start the computer's hardware changes, and the time of a WMI subscription, which is empty now.
- **Kind `ai-agents`:** the AI agents and AI apps that a volume has or had, and for which account. It reads Windows' lists of installed programs too, and the hives that were not read lead the result. It names the apps that it does not know.
- **Kind `ai-settings`:** what the settings of those agents start, allow and trust. How many turn a check off, and how many files were not read, lead the result.
- **`collect`** (a dry run: names only) has the targets `ai-agents` and `ai-agents-keys`.
- The help of `persistence` says that a Windows in a folder is read too.

| Machine | Tier | MCP suite | Time |
| --- | --- | --- | --- |
| macOS | 1 | 13,599 passed, 0 failed, 92 skipped | 8 min (four parts at once) |
| Windows 11 x64 | 1 | 13,558 passed, 0 failed, 133 skipped | 29:02; no sign of an approval prompt |
| Windows 11 ARM64 (RTX) | 2 | 13,587 passed, 0 failed, 104 skipped | 27:41; peak memory 1.5 GiB; no approval prompt appeared |
| Linux ARM64 (ZGX) | 2 | 13,589 passed, 0 failed, 102 skipped | 21:39; peak memory 8.6 GiB with file cache (12.6 GiB for 20270101c), 1.2 GiB without |
| Linux x64 (a cloud machine, from ZGX) | | 13,588 passed, 0 failed, 103 skipped (2027-01-02, after the name) | 23:42 |

cdexp's own whole runs of 33d03d04, as its session reported them: macOS 11,833 passed, 0 failed (all four Pythons); Linux ARM64 11,869 passed, 0 failed; Windows x64 11,847 passed, 0 failed; Windows ARM64 11,852 passed, 0 failed; Linux x64 11,866 passed, 0 failed (from ZGX, after the name).

Known in it:

- cdexp's own known faults are in its record.
- On Windows, the strip above the approval prompt keeps its first title after the time limit; its text is right.
- KeePass was tried live on macOS only. On Windows, the server does not check whether other accounts can read the key file.
- `cdexp_accounts` on a Linux disk whose logs name very many accounts gives "too large for a page" and no account (20270101c has it too). /etc/passwd can be read with cdexp_read_file. Corrected after the name.
- `ai-settings`: its note of commands that no row gives can miss one in three rare forms (cdexp; corrected after the name).
- The README of this build still says in three places that secrets need a Mac. They work on Windows 11 and on a Linux desktop too.
- `ext-deleted` does not say why a deleted file's modified time is empty: it is not known, as Linux sets it to the deletion's.
- `ai-agents` and `ai-settings` were tried on real disks that are older than such apps (no false row), and on made-up ones for a hit.

Rollback: 20270101c.

Deployed: this Mac, 2027-01-01 22:38 PST (cdexp_server_info: both commits, the tag, not dirty; cdexp doctor 23 ok, 2 missing). Windows 11 ARM64 (RTX), 2027-01-01 22:39 PST: tags verified, cdexp_server_info as here, a file hash and an index as before, cdexp doctor 21 ok, 2 missing. Linux ARM64 (ZGX), 2027-01-01 22:39 PST: tags verified, cdexp_server_info as here, cdexp doctor 25 ok, a test export of 2 files right. Windows 11 x64, 2027-01-01 22:40 PST: tags verified, cdexp_server_info as here, cdexp doctor 23 ok, 2 missing, a test export right, 16 of 16 files of the compressed NTFS fixture as before.

### mcp-stable-20270101c: d65a654 (named 2027-01-01, 15:21 PST, tag object 574e165441b2a93882e09fd789022c843ef89d2b)

cdexp: `stable-20270101c` (4cd64861, tag object 6a285b8f9672c011bc00c1d106bc33fc2b69ee4d).

New since 20270101b:

- **Kind `persistence` reads Windows:** Run keys, services and drivers, Winlogon, Startup folders, WMI subscriptions, accounts' COM classes, open commands and Group Policy scripts. `cdexp_system` offers it. What of them could not be read leads the result (`persistence_not_whole`).
- **A time filter says what it left out:** `left_out_no_time` counts the records whose time is not known; with an older cdexp a note says that they are not counted.
- **A file that is given encrypted says so** (`encrypted`, EFS and fscrypt) when it is read, hashed, searched or typed; `cdexp_find` finds such files.
- **Other places of a volume are named:** a second system in a folder, files of a kind in `Windows.old` or a copy, and the browsers of Android and iOS.
- **Microsoft Store apps** of each account are in `cdexp_system`, and `launched` names the package of one that ran.
- **NTFS files that were deleted together with their folder keep their path** (cdexp 21f81ead). A path in an earlier report can differ; the ref does not. cdexp makes an index that has deleted files again, once.
- It names itself 0.1.1: the public release 0.1.1 is 20270101b with that number, and does not have the changes above.

| Machine | Tier | MCP suite | Time |
| --- | --- | --- | --- |
| macOS | 1 | 13,375 passed, 0 failed, 91 skipped (four parts at once) | 8:12, the longest part |
| Windows 11 x64 | 1 | 13,337 passed, 0 failed, 129 skipped (an Azure machine, build 26200.10251, standard user) | 28:56 |
| Windows 11 ARM64 (RTX) | 2 | 13,366 passed, 0 failed, 100 skipped; at most 1,751 local ports in TIME_WAIT | 27:38 |
| Linux ARM64 (ZGX) | 2 | 13,366 passed, 0 failed, 100 skipped | 21:43 |
| Linux x64 (a cloud machine, from ZGX) | | 13,365 passed, 0 failed, 101 skipped (after the name) | 23:35 |

cdexp's own whole runs of 4cd64861, as its session reported them: macOS 11,400 passed, 0 failed; Linux ARM64 11,436 passed, 0 failed; Windows 11 ARM64 11,419 passed, 0 failed; Windows 11 x64 11,414 passed, 0 failed, 174 skipped; after the name, Linux x64 11,433 passed, 0 failed.

Known in it:

- `persistence` on Windows lists some drivers as started at boot that are not: a driver's own start for the computer's hardware (`StartOverride`) is not read. And `key_written` of a WMI subscription is not when it was made: do not report it (cdexp; both corrected after the name).
- `launched` puts a program that only a jump list names in `ran_not_installed` without comparing it with the installed programs, so an installed one can be named there (cdexp; found 2027-01-01 on a real Windows 7 image). Compare each name with the programs of `cdexp_system` before a report says that it was not installed.
- cdexp's own known faults are in its record.
- `persistence` does not read Office add-ins, browser extensions, Winsock providers, credential providers and the Explorer's own extensions; its summary says so.
- One test, test_270101_encrypted_said, needs about 4.5 GB of memory: it unpacks a 2 GiB image whole. No fault of the server; corrected on main after the name.
- Secrets need macOS: the approval prompts for Windows and Linux, and KeePass, are not in it.

Rollback: 20270101b.

Deployed: this Mac, 2027-01-01 15:22 (cdexp_server_info: both commits, the tag, not dirty; cdexp doctor 23 ok, 2 missing). Windows 11 ARM64 (RTX), 2027-01-01 15:22 PST: tags verified, cdexp doctor 21 ok, 2 missing. Linux ARM64 (ZGX), 2027-01-01 15:22 PST: tags verified, cdexp doctor 25 ok, a test export of 2 files right. Windows 11 x64, 2027-01-01 15:24 PST: tags verified, cdexp doctor 23 ok, 2 missing, a test export right, 16 of 16 files of the compressed NTFS fixture as before.

### mcp-stable-20270101b: 6bff932 (named 2027-01-01, 08:56 PST, tag object a9367651f7eb0e44af7411996da5e52d207a9e19)

cdexp: `stable-20270101b` (8e817651, tag object cd8068f2c61222cde7e74a4aa17e7329e9d2f4af), which is cdexp's release 0.1.2 (`v0.1.2`).

New since 20270101:

- **Windows programs installed for one account alone** are in `cdexp_system` and `launched`, with the accounts whose lists could not be read. cdexp_flagged says where a program that ran is installed for one account alone, and where "not installed" is not sure.
- **What an analysis leaves out on Windows is said:** a `persistence` job of 0 rows is no absence there, nor for a system in a folder; the help of `evtx`, `tasks`, `ps-history` and `crypto-inventory` says what an older cdexp misses.
- **Right ends of files** on EROFS volumes made with both `ztailpacking` and `fragments` (cdexp f79d186e). Index such a volume again.
- A hashset job whose two notes differ on how many files it did not hash gives the larger count.
- Seven test files no longer fail from a short pause of the computer.

| Machine | Tier | MCP suite | Time |
| --- | --- | --- | --- |
| macOS | 1 | 13,199 passed, 0 failed, 90 skipped (four parts at once) | 7:21, the longest part |
| Windows 11 x64 | 1 | 13,161 passed, 0 failed, 128 skipped (an Azure machine, build 26200.10251, standard user) | 28:57 |
| Windows 11 ARM64 (RTX) | 2 | 13,190 passed, 0 failed, 99 skipped (ended 09:14, after the build was named); at most 1,617 local ports in TIME_WAIT | 27:21 |
| Linux ARM64 (ZGX) | 2 | 13,190 passed, 0 failed, 99 skipped | 21:20 |
| Linux x64 (a cloud machine, from ZGX) | | 13,189 passed, 0 failed, 100 skipped (after the build was named) | 24:12 |

cdexp's own whole runs of 8e817651, as its session reported them: macOS 11,081 passed, 0 failed; Windows 11 x64 11,095 passed, 0 failed, 174 skipped; Linux ARM64 11,117 passed, 0 failed. Windows 11 ARM64 11,100 passed, 0 failed, 161 skipped. Linux x64 11,114 passed, 0 failed.

Known in it:

- `launched` puts a program that only a jump list names in `ran_not_installed` without comparing it with the installed programs, so an installed one can be named there (cdexp; found 2027-01-01 on a real Windows 7 image). Compare each name with the programs of `cdexp_system` before a report says that it was not installed.
- cdexp's own known faults are in its record.
- Most kinds leave a Windows.old out, with no word from cdexp.
- Secrets need macOS: the approval prompts for Windows and Linux, and KeePass, are not in it.

Public release 0.1.1 (`v0.1.1`, 2027-01-01, the owner's decision): this build and one commit with the version number, b38a08bc514d0445c528d963b8118217227f9657. That commit's whole suite on macOS with cdexp 0.1.2: 13,199 passed, 0 failed, 90 skipped; not run on the other systems.

Rollback: 20270101.

Deployed: this Mac, 2027-01-01 08:56 (cdexp_server_info: both commits, the tag, not dirty; cdexp doctor 23 ok, 2 missing). Linux ARM64 (ZGX), 2027-01-01 08:57 PST: tags verified, cdexp doctor 25 ok, a test export of 2 files right. Windows 11 x64, 2027-01-01: tags verified, cdexp doctor 23 ok, a test export right, 16 of 16 files of the compressed NTFS fixture as before. Windows 11 ARM64, 2027-01-01 09:15 PST: both tags verified, cdexp doctor 21 ok, 2 missing, 0 warnings, 3 not for this platform; an index, one hash and check-volume as before.

### mcp-stable-20270101: f843002 (named 2027-01-01, 04:58 PST, tag object 7993a087ceeb528742abd6afe992f5f608264626)

cdexp: `stable-20270101` (a45bdc3a, tag object 134934a862a9cd1f6648975731b4dd1ca05d084b).

New since 20261231b:

- **The link of a disk opened from a secret is no longer in files.** Earlier builds wrote its host and path (not its signature) to cdexp's cache, the export logs and the manifest; a carve from an image inside such a disk wrote the whole link, with its signature, to the manifest. Files written before stay as they are. The README's "cdexp versions" has the details.
- **Kind `linuxaudit`:** the events of the Linux audit log: sign-ins, commands, account changes and refusals. A `logins` job on a volume with such a log points at it, and cdexp_flagged says where the log is not whole.
- **Registry hives:** older changes in a hive's logs no longer put old contents back. A reading says where the logs hold newer changes than it shows, or older ones, and `without_logs` reads the hive alone.
- **No file is called free of known-bad marks where cdexp could not read its marks.** The marks outlast a restart of cdexp.
- **Connections to cdexp are kept,** each for one cdexp address only. On Windows ARM64 a whole test run had at most 1,584 ports in TIME_WAIT (sampled once a minute, 28 samples), 3,941 with 20261231b and 14,952 before that.

| Machine | Tier | MCP suite | Time |
| --- | --- | --- | --- |
| macOS | 1 | 13,101 passed, 0 failed, 90 skipped (four parts at once) | 8:27, the longest part |
| Windows 11 x64 | 1 | 13,063 passed, 0 failed, 128 skipped (an Azure machine, build 26200.10251, standard user) | 28:21 |
| Windows 11 ARM64 (RTX) | 2 | 13,092 passed, 0 failed, 99 skipped | 27:39 |
| Linux ARM64 (ZGX) | 2 | 13,092 passed, 0 failed, 99 skipped | 21:54 |
| Linux x64 (a cloud machine, from ZGX) | | 13,091 passed, 0 failed, 100 skipped, with cdexp dd536e8e; not run with a45bdc3a | 29:26 |

cdexp's own whole runs of a45bdc3a, as its session reported them: macOS 11,020 passed, 0 failed (its 32 RAR tests apart); Linux ARM64 11,056 passed, 0 failed, 152 skipped; Linux x64 11,053 passed, 0 failed, 155 skipped; Windows 11 x64 11,035 passed, 0 failed, 173 skipped (150.1 minutes). Windows 11 ARM64: running.

Known in it:

- cdexp's own known faults are in its record.
- Kind `linuxaudit`: a damaged or made-up line in an audit log can show some typed text in `comm`. cdexp's session says that no record a Linux kernel writes does so. Fixed in cdexp 221568d5, after this build.
- Windows programs installed for one account alone are not in `system`'s programs, and can be named in `launched`'s ran_not_installed, with no word about it. A later cdexp reads them (feature system-user-programs), and this server says so from the next build on.
- Windows, each with no word from cdexp a45bdc3a: kind `persistence` reads nothing of it and answers 0 rows; `tasks` can set the registry of a Windows.old against today's task files; `ps-history` reads users' profiles only; `crypto-inventory` looks for SSH keys in Linux's places; a forwarded event in `evtx` has no time, so a time filter misses it; most kinds leave a Windows.old out. cdexp fixes the first five in its next version.
- Also in cdexp a45bdc3a with no word of it, each fixed in ed242bb2 (its session's commits say so; not tried again here): on an EROFS volume made with both `ztailpacking` and `fragments`, the ends of some files can be wrong bytes, so their hashes and exports too; `evtx` can leave out older records in a chunk's free space (78 more were found in the logs of one Windows 10 image); `journal` passes by records after zeros inside a page.
- Secrets need macOS: the approval prompts for Windows and Linux, and KeePass, are not in it.

Rollback: 20261231b, which writes a secret disk's link to files.

Deployed: this Mac, 2027-01-01 04:59 (cdexp_server_info: both commits, the tag, not dirty). Linux ARM64 (ZGX), 2027-01-01 about 05:01 PST: tags verified, cdexp doctor 25 ok, a test export of 2 files right. Windows 11 x64, 2027-01-01: tags verified, a test export right, 16 of 16 files of the compressed NTFS fixture as before. Windows 11 ARM64 (RTX), 2027-01-01 06:32 PST: tags verified, the index and a file hash as before, cdexp doctor 21 ok.

### mcp-stable-20261231b: 6a7b484 (named 2026-12-31, 20:57 PST, tag object 2b456561aae04293bfa125aa9416069649e3f88c)

cdexp: `stable-20261231b` (0e294f17, tag object 72c85239260524eed9d425d4aa1d831671734fa2).

New since 20261231:

- **`mail` gives every text part of a message** (cdexp's correction of a fault in 20261231, 20261230e and release 0.1.0 with cdexp 0.1.1), and it reads Maildir, .eml, .emlx and Eudora's mailboxes. Results that hold such files point at it, and rows whose text was not in the call are counted.
- **`cdexp_registry` includes a running Windows 11's newest changes** where the hive's logs are shown to be newer than the hive, and says so.
- **`cdexp_carve` says first what it takes:** it refuses before a folder is made where the carve could not run, gives the size of the copy that comes first, and wants a confirmation for a copy over 4 GiB of a disk that is not known to be local.
- **Far fewer connections to cdexp:** what it offers is asked once in a process. On Windows ARM64 a whole test run had at most 3,941 ports in TIME_WAIT (sampled once a minute), 14,952 before. Connections are kept as well once cdexp offers it; the cdexp of this pair does not.

| Machine | Tier | MCP suite | Time |
| --- | --- | --- | --- |
| macOS | 1 | 13,016 passed, 0 failed, 91 skipped (four parts at once) | 7:23, the longest part |
| Windows 11 x64 | 1 | 12,978 passed, 0 failed, 129 skipped | 29:07 |
| Windows 11 ARM64 (RTX) | 2 | 13,007 passed, 0 failed, 100 skipped | 29:04 |
| Linux ARM64 (ZGX) | 2 | 13,006 passed, 0 failed, 101 skipped | 21:37 |
| Linux x64 (a cloud machine, from ZGX) | | 13,006 passed, 0 failed, 101 skipped | 28:47 |

cdexp's own whole runs of 0e294f17: passed on macOS, Linux ARM64, Windows 11 ARM64, Windows 11 x64 and Linux x64 (that one ended after the build was named).

Known in it:

- cdexp's own known faults are in its record. Among those that can change what an examiner sees: registry log entries older than the hive, but following its sequence number, are applied and put older contents back; and its server forgets at a restart which files matched a known-bad set.
- One of each machine's skips should have run: a test that reads cdexp's API page for the kinds that take a pattern skipped itself when that page was rewritten. Corrected after this build; the lists agree.
- Carving's check was run on a local image only, not on a cloud disk.
- Secrets need macOS: the approval prompts for Windows and Linux, and KeePass, are not in it.

Rollback: 20261231, whose `mail` gives only the first text part of a message.

Deployed 2026-12-31: this Mac, Windows 11 x64, Windows 11 ARM64 (RTX), Linux ARM64 (ZGX).

### mcp-stable-20261231: c228839 (named 2026-12-31, 15:12 PST, tag object 68a78ab94cdf4e2a0e1b5f7cc4e2e5db342fa863)

cdexp: `stable-20261231` (5c343d33, tag object 8dce95bd9a51bf45643411f2c8c21409c753ebf9).

New since 20261230e:

- **Kind `containers`:** the containers, pods, images and volumes that Docker, Podman and containerd recorded on a Linux volume. Its help says what a row does not prove.
- **A grep or yara job says first which files it did not search** (`files_left_out`), and cdexp_flagged names those that could not be read or took too long.
- cdexp_server_info says why it has no commit of this server (`commit_note`), where git gives none.
- From cdexp, each of which can change results: mbox files with no Thunderbird index are read by `mail` (they were left out with no word); one table made to be strange no longer hides the other tables of a SQLite database; what macOS keeps in `._` files is read into the attributes of the file they belong to; three differences from macOS on HFS+ and APFS are corrected.

| Machine | Tier | MCP suite | Time |
| --- | --- | --- | --- |
| macOS | 1 | 12,914 passed, 0 failed, 90 skipped (four parts at once) | time not kept here |
| Windows 11 x64 | 1 | 12,876 passed, 0 failed, 128 skipped | 29:34 |
| Windows 11 ARM64 (RTX) | 2 | 12,905 passed, 0 failed, 99 skipped | 31:46 |
| Linux ARM64 (ZGX) | 2 | 12,904 passed, 0 failed, 100 skipped | 22:41 |

Not run on Linux x64: that machine was off.

cdexp's own whole runs, from its record: passed on macOS, Windows x64 and Windows ARM64; on Linux ARM64 1 of 10,560 failed, a race in the test itself, since corrected; none on Linux x64.

Known in it:

- **Of a message in an mbox, a .dbx or a Thunderbird folder with several text parts, `mail` gives only the first, and does not say so.** `mime_parts` names them all: where it lists more than one text part, read the message in its file. 20261230e and release 0.1.0 with cdexp 0.1.1 have this too. A fix is being made in cdexp.
- `mail` does not read Maildir, .eml, .emlx or Eudora's mailboxes; `clients_not_read` counts them.
- The server still opens a connection for each request. On Windows ARM64 a whole test run had 14,952 of about 15,124 usable ports in TIME_WAIT at its highest. No connection failed in it.
- Under an account that does not own the checkout (Windows' SYSTEM account was tried), git refuses to answer, so commit, tag and dirty are null, with `commit_note`. That is git's own protection, and nothing is worked around.

Rollback: 20261230e, without its fixes above.

Deployed: this Mac, Windows 11 ARM64 (RTX), Windows 11 x64 and Linux ARM64 (ZGX), 2026-12-31.

### mcp-stable-20261230e: a97ff36 (named 2026-12-30, 22:52 PST, tag object 327428f5819749dd01717a8038ee3041c83e8f0a)

cdexp: `stable-20261230e` (c7bcbe9c, tag object b994a6fb75a8331c2b3e3e07c1924f7bd07c0a7e): the commit for cdexp 0.1.1, in place of 20261230d, which was withdrawn before a release.

New since 20261230d:

- **On EROFS too, a file that overlayfs marks as metadata only is refused (cdexp a6e7adb2);** it read as zeros. So is a file with no block whose attributes are damaged, on each file system: whether its contents are elsewhere is not known.
- **A folder that macOS keeps for iCloud or another cloud service, and has not fetched, is said to be that:** `not_here_dirs` of an index job, `dataless` in cdexp_ls, and notes that its files are not on this disk. It was listed as empty or in part, with no word.
- **`event_records_lost` no longer counts event logs that were only cleared once (cdexp d8639b4f).** Builds with cdexp de0861cd to d245bfc0 say of such a healthy log that thousands of its records are lost: do not use that flag's counts from them.
- **Two silent faults with compressed EROFS images are corrected.** In images made with `mkfs.erofs -E fragments` or `all-fragments`, the end of a file could be wrong (cdexp f7f5b0f7). A file whose map header contradicts itself is now refused, as Linux refuses it; it gave bytes, mostly zeros (cdexp 51842676; `mkfs.erofs` 1.7.1 writes such files with blocks of 1 KiB). Each older build has both, with no error or note and the right size: read, hash or export the files of such images again.
- A connection to `cdexp gui` that times out is tried once more, the error says what is known, and each such timeout is logged.
- A hashset job says first how many files it did not hash (`not_hashed`), and cdexp_flagged names it.
- cdexp_system: `product_name_note` where the registry says "Windows 10" and the build is Windows 11's.
- A Mac's files: their flags (`mac_flags`; cdexp_find `with_` `mac-hidden` and `mac-dataless`), whose a file is, what macOS keeps in `._` files (`xattrs` in cdexp_stat, rows of `quarantine`, and cdexp_triage's offer of it), and the escaped form of where a link leads.
- cdexp_export says first which copies match a known-bad hash set, and how much of the volume was compared with one.

| Machine | Tier | MCP suite | Time |
| --- | --- | --- | --- |
| macOS | 1 | 12,862 passed, 0 failed, 105 skipped (one process) | 24:45 |
| Windows 11 x64 | 1 | 12,824 passed, 0 failed, 143 skipped | 29:40 |
| Windows 11 ARM64 (RTX) | 2 | 12,853 passed, 0 failed, 114 skipped | time not reported |
| Linux ARM64 (ZGX) | 2 | 12,852 passed, 0 failed, 115 skipped | 22:14 |
| Linux x64 (an Azure VM) | 2 | 12,852 passed, 0 failed, 115 skipped | 24:29 |

cdexp's own whole runs (tools/ci.py), reported by its sessions: c7bcbe9c passed on all five systems (macOS 10,259 passed, Linux ARM64 10,304, 0 failed).

By Linux ARM64 through the server with bc6eb266: the once-wrong EROFS file hashes and exports to Linux's own SHA-256.

Compared with Windows itself (the Windows x64 session, a test Windows 11 with made-up accounts, 2026-12-30): 44 of 45 account and system facts the same (the other is the product name, above); 23,413 event records in four logs, none missing or extra. Through server 36adfd46 with cdexp 0b64dd8f, whose event log code is this pair's, the four logs raise no flag, and copies with a record, a chunk or the end destroyed each raise the right one. On the real SOFTWARE and SYSTEM hives of a Windows 11 (build 26200), cdexp_system gave the product name note.

Known in it:

- In one whole run of an earlier commit (169efe3e) on the Windows ARM64 laptop, calls could not connect to `cdexp gui` within 10 s, in two groups. **The cause is not known** and the failure was not seen again. A later whole run there had 14,954 ports in TIME_WAIT of about 15,124 usable (the server opens a connection for each request); a direct check there then showed that a connection made with the ports full fails at once with another error (`ConnectError`), so that does not explain the timeouts. While the ports were full, no program on the laptop could connect.
- A file that is refused for its damaged attributes says so when it is read, hashed, searched or exported; cdexp_stat and lists do not say it.
- An xfs-deleted hash can still be of another file's data where the log no longer holds the file's list of extents; every such row on the volumes made to show it is marked.
- A file that got blocks and lost them within one journal transaction leaves no trace on an ext volume, so "recoverable" is still no proof.
- A file or folder that iCloud itself has emptied was not at hand: the tests set the mark by hand.

Rollback: 20261230d, without its `event_records_lost` counts.

Deployed: this Mac, 2026-12-30.

### mcp-stable-20261230d: bd0a26c (named 2026-12-30, 09:45 PST, tag object c0c917f0c149c43c6e06be143c8f9009ac3e0cfa)

cdexp: `stable-20261230d` (d245bfc0, tag object c23206277518978522376233e22f0b8580cdd151): the commit for cdexp 0.1.1. Under cdexp/ it is 20261230c's 23f72dce with three wrong answers corrected.

New since 20261230c:

- **A file whose contents are not on the disk is refused, and not read as zeros or as empty (cdexp f63f9ac7):** an APFS file that only a cloud service such as iCloud has, and on ext, XFS, Btrfs and F2FS a file that overlayfs marks as metadata only. On HFS+, a file with a compression header that is not marked compressed now shows its resource fork. The notes of cdexp_hash_files, the two searches and cdexp_export on data of only zeros name both causes.
- cdexp_find `with_` `metacopy`: the files that overlayfs marks so.
- Korean, mostly hiragana, and short notes with a byte order mark in UTF-16 are read as text; they came as base64 or as garbage.
- A name with characters that show as nothing (U+3164 and others) gets its escaped form, `_display`.
- macOS and Windows do not go to idle sleep while a call works for more than a minute (`CDEXP_ALLOW_SLEEP=1` turns that off). A job that goes on after its call is not covered.
- A disk's file that macOS's privacy settings refuse is said to be that, with who can allow it.

| Machine | Tier | MCP suite | Time |
| --- | --- | --- | --- |
| macOS | 1 | 12,782 passed, 0 failed, 90 skipped (exit 0; one process, and the same counts in four parts) | 24:03 |
| Windows 11 x64 | 1 | 12,744 passed, 0 failed, 128 skipped (exit 0; an Azure VM, Windows 11 Enterprise 25H2, a non-admin account, Python 3.13.14). Not exercised there: 15 cases that make symbolic links, 14 that need sh on PATH | 28:54 |
| Windows 11 ARM64 (RTX, Python 3.13.18) | 2 | 12,773 passed, 0 failed, 99 skipped (exit 0). Not exercised there: a real cloud disk, the installed package | 31:03 |
| Linux ARM64 (ZGX) | 2 | 12,772 passed, 0 failed, 100 skipped (exit 0; the 3 skips more than in 20261230c's run are tests of macOS and Windows alone) | 21:32 |
| Linux x86_64 (an Azure VM, Ubuntu 24.04.5) | 2 | 12,772 passed, 0 failed, 100 skipped (exit 0; Python 3.13.14; the same skips as on Linux ARM64) | 26:29 |

cdexp's own whole runs (tools/ci.py), reported by its sessions (f63f9ac7 differs from d245bfc0 only in its CHANGELOG and one test with its tool): on this Mac (d245bfc0) 10,219 passed, 0 failed, the 32 RAR tests apart. Of f63f9ac7: on Windows 11 x64 10,247 passed, 0 failed, 156 skipped; on Windows 11 ARM64 10,251 passed, 0 failed, 144 skipped; on both Linux machines passed whole.

Known in it:

- An xfs-deleted hash can still be of another file's data where the log no longer holds the file's list of extents; every such row on the volumes made to show it is marked.
- A file that got blocks and lost them within one journal transaction leaves no trace on an ext volume, so "recoverable" is still no proof.
- On EROFS, a file that overlayfs marks as metadata only still reads as zeros. cdexp_hash_files says `data_is` only_zeros and names this cause: such a hash is not the file's.
- A dataless file made by iCloud itself was not at hand: cdexp's test sets the mark on a file with a hole.

Rollback: 20261230c.

Deployed: this Mac, 2026-12-30, 09:47 PST: both tags good against a trusted signers file kept outside the checkouts; the session's own server
stopped first; neither half's lock changed; mcp `uv sync --frozen`, cdexp `pip install --no-deps -e .` (pip check clean); both trees clean;
doctor exit 0 (23 ok, 2 missing, 0 warnings); server_info cdexp 0.1.1+gd245bfc0 and mcp_server mcp-stable-20261230d, bd0a26c, not dirty.
Windows 11 x64, 2026-12-30, 17:48 UTC (reported by its session): both tags good; server_info the same two commits, not dirty; one export with
the expected SHA-256.
Linux ARM64, 2026-12-30, about 10:05 PST (reported by its session): both tags good; doctor 25 ok, 0 missing; server_info the same two commits,
not dirty (read through a server that its check script started); an export with 2 of 2 files verified.

### mcp-stable-20261230c: 45304d0 (named 2026-12-30, 06:17 PST, tag object 1dfa563d1edca6709e97665b1322c898fd370617)

cdexp: `stable-20261230c` (23f72dce, tag object e1b1ad3453702807d1b079edb7ad6ec1790aa95a). It is the commit made for cdexp 0.1.1: under cdexp/ only the version differs from `stable-20261230b`.

New since 20261230b:

- **A started recovery job, and a finished search or read, are given though the disk stops answering just then.** The answer then says that where the volume starts is not known (`volume_disk_offset_unknown`). This ends the two faults listed in 20261230b's record; tests/test_1230_start_lost_real.py shows them with cdexp's own work, and fails on 16c1b39.
- What a damaged event log lost comes first in the evtx job's answer, and is flagged (`event_records_lost`): chunks with no whole record, records that the chunk's own header counts and that were not read, and log files that are cut short.
- `recovered` in cdexp_search_bytes and cdexp_owner takes a finished ext-deleted job.
- A user guide in docs/guide. (Newer texts of it are on main.)

| Machine | Tier | MCP suite | Time |
| --- | --- | --- | --- |
| macOS | 1 | 12,677 passed, 0 failed, 89 skipped (exit 0; one process, and the same counts in four parts) | 23:43 |
| Windows 11 x64 | 1 | 12,640 passed, 0 failed, 126 skipped (exit 0; an Azure VM, Windows 11 Enterprise 25H2, a non-admin account, Python 3.13.14; one process). Not exercised there: 15 cases that make symbolic links, 14 that need sh | 28:15 |
| Windows 11 ARM64 (RTX, Python 3.13.18) | 2 | 12,669 passed, 0 failed, 97 skipped (exit 0) | 30:50 |
| Linux ARM64 (ZGX) | 2 | 12,669 passed, 0 failed, 97 skipped (exit 0; the kernel's AppArmor limit skips the user-namespace test) | 21:32 |
| Linux x86_64 (an Azure VM, Ubuntu 24.04.5; new) | 2 | 12,669 passed, 0 failed, 97 skipped (exit 0; Python 3.13.14; the same 97 as on Linux ARM64). The same counts on Python 3.14.6, 23:53 | 24:01 |

cdexp's own whole runs (tools/ci.py) of 23f72dce, reported by its sessions: on this Mac 10,154 passed, 0 failed, the 32 RAR tests apart; on Linux ARM64 10,204 passed, 0 failed. On Linux x86_64 10,202 passed, 0 failed. On Windows 11 ARM64 10,193 passed, 0 failed. On Windows 11 x64 10,189 passed, 0 failed, 150 skipped.

Known in it:

- An xfs-deleted hash can still be of another file's data where the log no longer holds the file's list of extents; every such row on the volumes made to show it is marked.
- A file that got blocks and lost them within one journal transaction leaves no trace on an ext volume, so "recoverable" is still no proof.
- An APFS file whose contents are not on the disk (macOS marks it "dataless": iCloud or another cloud service has them) reads as zeros up to its size, or as no bytes, and is exported and hashed as that, with no word from cdexp. Found by its session on 2026-12-30 and corrected after this pair; by its code, every pair before it has it (old builds were not run for this). Such a hash is not the file's.
- On HFS+, a file that has a compression header but is not marked compressed is shown as empty, with no word of its resource fork. Corrected in cdexp after this pair.
- A file that overlayfs marks as metadata only (its contents are in another layer), on ext, XFS, Btrfs, F2FS or EROFS, reads as zeros or as empty, with no word of it. Found by the ZGX session, named by cdexp's; corrected in cdexp after this pair.

The last three are in cdexp's own record too. In them cdexp_hash_files, the two searches and cdexp_export say `data_is` only_zeros or empty, but not this cause: treat such a hash as no hash of the file.

Rollback: 20261230b.

Deployed: this Mac, 2026-12-30: both tags good against a trusted signers file kept outside the checkouts; the session's own server
stopped first; no package version changed in either lock; mcp `uv sync --frozen`, cdexp `pip install --no-deps -e .` (pip check clean); both
trees clean; doctor exit 0 (23 ok, 2 missing, 0 warnings); server_info cdexp 0.1.1+g23f72dce and mcp_server mcp-stable-20261230c, 45304d0, not dirty.
Windows 11 x64, 2026-12-30, 14:19 UTC (reported by its session): both tags good; doctor exit 0 (23 ok, 2 missing); server_info the same two
commits, not dirty; one export with the expected SHA-256; an NTFS fixture copied the same as with 20261230b (16 of 16 files).
Windows 11 ARM64, 2026-12-30, 06:25 PST (reported by its session, which had 20261230 before and keeps it for a rollback): both tags good;
server_info the same two commits, not dirty; an index of 1,443 names; one export with the known SHA-256.

### mcp-stable-20261230b: 16c1b39 (named 2026-12-30, 02:50 PST, tag object d96a8a7aaee4fe21641b929974cc45e066f81881)

cdexp: `stable-20261230b` (efc75048, tag object 643780eef9758532b4e7595d07ba4093d16ea2ef).

New since 20261230:

- **xfs-deleted gives no `blocks_sha256` where another deleted file names some of the blocks too (cdexp 72d22a68)**, and reiserfs-deleted no sha256 where the comparison ran out. The job counts these rows (`blocks_unsure_rows`) and a page marks them.
- **An xfs-deleted hash of extents that the log does not confirm is marked** (`extents_unlogged_rows`, `extents_unlogged_shown`): a match shows that those bytes are there, not that they were that deleted file's.
- A search match, or an owner, placed in an f2fs-deleted or reiserfs-deleted file says where that file's blocks were used again (`live_overlap`, `reused`).
- An XFS volume's @replayed view finishes the block map updates that the log had begun, as Linux does (cdexp aafc9148).
- On XFS, an entry is what its inode says it is, where the folder that names it says another kind (cdexp efc75048), as on ext since 20261229c. On a volume that was cut off, some folders had been listed as files without what is in them, and links without a target.

| Machine | Tier | MCP suite | Time |
| --- | --- | --- | --- |
| macOS | 1 | 12,587 passed, 0 failed, 88 skipped (exit 0; one process) | 23:57 |
| Windows 11 x64 | 1 | 12,550 passed, 0 failed, 125 skipped (exit 0; one process; the same skips as the pair before) | 27:23 |
| Windows 11 ARM64 (RTX) | 2 | 12,579 passed, 0 failed, 96 skipped (exit 0; one process, with another program busy on the machine) | 47:10 |
| Linux ARM64 (ZGX) | 2 | 12,579 passed, 0 failed, 96 skipped (exit 0; the same total as on the Mac) | 21:11 |

cdexp's own whole runs (tools/ci.py) of efc75048: on this Mac 10,147 passed, 0 failed, the RAR files apart, 32 passed, sweep 978 of 978, with every other part passed; on Linux ARM64 10,199 passed (reported by its session). On Windows x64 (Azure VM): 10,182 passed, 0 failed, 150 skipped, 132.7 min. Not run on Windows ARM64.

Known in it:

- An xfs-deleted hash can still be of another file's data where the log no longer holds the file's list of extents: 57 of 425 on volumes made to show it, every one in a row that is marked.
- A file that got blocks and lost them within one journal transaction leaves no trace on an ext volume, so "recoverable" is still no proof.
- Where the disk stops answering just after a deleted-file recovery job has started (fat-orphans, udf-history, f2fs-deleted, reiserfs-deleted, mft-search), cdexp_run_analysis can end in an error though the job runs: cdexp_list_jobs has it. Fixed after this pair (3976746); in the pairs since mcp-stable-20261204 too.
- Where the disk stops answering just as a cdexp_search_bytes or cdexp_read_bytes on a volume ends, the call can end in an error and its matches or bytes are lost: run it again. Nothing wrong is given. Fixed after this pair (8f15c56); in the pairs since mcp-stable-20261204 too.

Rollback: 20261230, which has the xfs-deleted fault that this pair corrects.

Deployed on this Mac on 2026-12-30, 02:51 PST (10:51 UTC): both tags verified, with the objects and commits given here; no lock changes; cdexp doctor exit 0; cdexp_server_info gave the pair with both dirty false, and cdexp_list_disks answered.

Deployed on Windows 11 x64 on 2026-12-30, 02:53:10 PST (10:53:10 UTC), as its session reports: both tags with the objects and commits given here; uv.lock unchanged; server_info gave the pair with both dirty false; doctor exit 0, 23 ok, 2 missing. An export through the server and 16 of 16 files of the compressed NTFS fixture had the right hashes.

Deployed on Linux ARM64 on 2026-12-30, 02:51 PST, in place of 20261230, as its session reports: both tags good, their objects and commits as given here; no lock changes; doctor 25 ok, 0 missing; server_info gave the pair with both clean. An export of two files was verified. The session's own tools went away after that first call (docs/deployment.md, step 5), so the other checks were made with a client of its own.

### mcp-stable-20261230: f851672 (named 2026-12-29, tag object 208595bcd0ec3c503659a91919d970a005156a02)

cdexp: `stable-20261230` (f9bb54f9, tag object 6caf64613e80f6482ee28cf412b40d06e07e2eb6).

New since 20261229c:

- **ext-deleted gives no hash where the blocks are not known to be the deleted file's (cdexp 259a1160, f9bb54f9).** Before, such a row could begin "recoverable" with a sha256 of another file's data: where only the journal's block bitmaps show that the blocks were given to another file since, and where another deleted inode names them too. The job counts the rows (`overwritten_rows`, `blocks_unsure_rows`), a page marks them, and cdexp_match_hashes leaves a match of such a hash out of its count.
- **Every answer read from a disk says `source_changed` where its source changed while it was examined** (cdexp 245a6e63): listings, searches, reads of files, hashes and exports too, not only jobs.

| Machine | Tier | MCP suite | Time |
| --- | --- | --- | --- |
| macOS | 1 | 12,573 passed, 0 failed, 88 skipped (exit 0; one process, and the same in 4 parts) | 23:16 |
| Windows 11 x64 | 1 | 12,536 passed, 0 failed, 125 skipped (exit 0; one process; the same skips as the pair before) | 28:08 |
| Windows 11 ARM64 (RTX) | 2 | 12,565 passed, 0 failed, 96 skipped (exit 0; one process; the same skips as the pair before) | 30:55 |
| Linux ARM64 (ZGX) | 2 | 12,565 passed, 0 failed, 96 skipped (exit 0; run after the pair was named) | 21:04 |

cdexp's own whole runs (tools/ci.py) of f9bb54f9: on this Mac 10,112 passed, 0 failed, with every other part passed, and the RAR files apart, 32 passed (reported by its session). On Windows x64 (Azure VM): 10,148 passed, 0 failed, 149 skipped (reported by that machine's session). On Windows ARM64: 10,152 passed, 0 failed, 137 skipped, sweep 968 of 968, after the pair was named (reported by that machine's session). On Linux ARM64: 10,165 passed, 0 failed, 132 skipped, sweep 968 of 968, also after (reported by that machine's session).

Known in it:

- **xfs-deleted can give a `blocks_sha256` with "free now" for blocks that another deleted file had later**, as in every pair before: see 20261229c for the measure and how to see such rows. cdexp 72d22a68 and ab899f0 here correct what the volume shows, for the pair after.
- A file that got blocks and lost them within one journal transaction leaves no trace on an ext volume, so "recoverable" is still no proof.

Deployed on this Mac on 2026-12-29, 21:04 PST: both tags good, lock files unchanged; this session's old server was stopped before the checkouts changed; server_info gave the pair with both dirty false; doctor exit 0 (23 ok, 2 missing, 0 warnings).

Deployed on Windows 11 x64 on 2026-12-29, 21:05:47 PST (2026-12-30, 05:05:47 UTC), as its session reports: both tags with the objects and commits given here; no lock changes; server_info gave the pair with both dirty false; doctor exit 0 (23 ok, 2 missing). An export through the new server gave the expected SHA-256, and 16 of 16 NTFS-compressed files their right hashes.

Deployed on Windows 11 ARM64 on 2026-12-29, 21:51:51 PST, as its session reports, after cdexp's run above passed there: both tags good, their objects and commits as given here; server_info gave the pair with both dirty false; doctor 21 ok, 2 missing, 0 warnings, 3 not on this platform. An index was rebuilt (1,443 names) and an export verified. ext-deleted was not tried on a real volume through the live server.

Deployed on Linux ARM64 on 2026-12-29, 22:15 PST, in place of 20261228b, as its session reports: both tags good, their objects and commits as given here; no lock changes; server_info gave the pair with both dirty false; doctor 25 ok, 0 missing, 0 warnings. An export of two files was verified. One test more is skipped there than with 20261228b: the session now runs in a terminal, where the system refuses user namespaces. The server did not start again after its process was stopped, with no call made right after (docs/deployment.md, step 5), so these checks were made with a client of its own.

Rollback: 20261229c, which has the faults of ext-deleted that this pair corrects.

### mcp-stable-20261229c: 07539cd (named 2026-12-29, tag object 4057d7f6400c95de586295e16131cd3ad8c2c799)

cdexp: `stable-20261229c` (ea84e00d, tag object 27a6fac021a14da12b042d119b76b90281d63c4d).

New since 20261229b:

- **A job on a local image that changed after it was opened reads the volume's index again (cdexp b9562348).** Before, it read an empty one and ended as done with 0 rows: the fault to act on of 20261229b, and by cdexp's session of every pair since 2026-10-12.
- **`source_changed` says that the disk's source changed while it was examined** (cdexp 4ba7956a). It leads the job, every page of its results, and the answer of an export or a carve; cdexp_flagged lists it, and the end record in the case's logs has it.
- On ext, an entry is what its inode says it is, where the folder that names it says another kind (cdexp 0b4e55c7).
- The replayed views take in ext4's fast commits (cdexp 9256c676) and XFS version 4, and none is made of an XFS volume that Linux refuses (cdexp e1ed4d18).

| Machine | Tier | MCP suite | Time |
| --- | --- | --- | --- |
| macOS | 1 | 12,537 passed, 0 failed, 88 skipped (exit 0; one process, and the same in 3 parts) | 23:08 |
| Windows 11 x64 | 1 | 12,500 passed, 0 failed, 125 skipped (exit 0; one process; the same skips as the pair before) | 27:36 |
| Windows 11 ARM64 (RTX) | 2 | 12,529 passed, 0 failed, 96 skipped (exit 0; one process; the same skips as the pair before) | 30:13 |
| Linux ARM64 (ZGX) | 2 | (not run: its session is offline) | |

cdexp's own whole runs (tools/ci.py) of ea84e00d: on this Mac 10,101 passed, 0 failed, with validation, sweep, docs, Pythons and installs passed (reported by its session). On Windows x64 (Azure VM): 10,137 passed, 0 failed, 149 skipped (reported by that machine's session). On Windows ARM64: 10,141 passed, 0 failed, 137 skipped, sweep 968 of 968, 2 h 24; it was still running when the pair was named (reported by that machine's session).

Known in it:

- cdexp_export_range, the hash tools, cdexp_export_find, a listing, a search and a read of a file say nothing of a source that changed: only jobs know (each says it in the pair after, with cdexp 245a6e63).
- On cdexp's side, not corrected: the contents that ext-deleted recovers can be another file's, with only the standing words that free blocks may have been overwritten.
- **Found after it was named (2026-12-29), and in every pair before it too: ext-deleted can give a sha256 with "recoverable" for blocks that another deleted inode names as well, where nothing tells which file had them last.** Until a later pair is installed, read each row's `recovery` to its end: where it says "of its blocks are named by another deleted inode too", report neither the content nor the hash as that file's, and look at earlier reports for such rows. Corrected in cdexp f9bb54f9 and here in f851672, both after this pair.
- **Also found after it was named: xfs-deleted can give a `blocks_sha256` with "free now" for blocks that had another file's data since.** cdexp's session measured it on 60 volumes made for it, with a small log that had been written round: 113 of 488 hashes were of other data (on 60 volumes whose log still held all of the work, none of 92). In the results, two rows whose `extents` overlap and that both say "free now" show some of it, and either of the two can be the wrong one (first written here as the one deleted earlier: `deleted` is the inode's last change, and its list of extents can be older). A row whose `note` says "the log does not hold its list of extents" is in doubt also with no such overlap. So treat a blocks_sha256 as what those blocks hold now, never by itself as the deleted file's. cdexp 72d22a68, for the pair after 20261230, finds many of them: 57 of 425 were still wrong with it, every one in a row with that note.

Deployed on this Mac on 2026-12-29, 16:59 PST: both tags good, lock files unchanged; this session's old server was stopped before the checkouts changed; server_info gave the pair with both dirty false; doctor exit 0 (23 ok, 2 missing, 0 warnings).

Deployed on Windows 11 x64 on 2026-12-29, 17:00:26 PST (2026-12-30, 01:00:26 UTC), as its session reports: both tags with the objects and commits given here; no lock changes; server_info gave the pair with both dirty false; doctor exit 0 (23 ok, 2 missing). An export through the new server gave the expected SHA-256, and 16 of 16 NTFS-compressed files their right hashes.

Deployed on Windows 11 ARM64 on 2026-12-29, 17:43:41 PST, as its session reports, after cdexp's run above passed there: both tags good, their objects and commits as given here; server_info gave the pair with both dirty false; doctor 21 ok, 2 missing, 0 warnings, 3 not on this platform. An index was rebuilt (1,443 names) and an export gave the expected SHA-256; a job's new source_reads was there, with changed false. The fix for a changed image was not tried through the live server; its tests passed there.

Rollback: 20261229b.

### mcp-stable-20261229b: d05eafe (named 2026-12-29, tag object 8938c22932a9a7123aea5b374aa773253bb0965b)

cdexp: `stable-20261229b` (a4fe3732, tag object bdf448d40be704964be6426fad94b73c34e4706c).

New since 20261229:

- **The known faults of the pair before are closed (cdexp).** On JFFS2, a file with a damaged node says so wherever it is read. On F2FS, a file whose inode was overwritten, a volume whose first superblock lost its feature bits, and names lost with a sector of their folder are each said. On FAT and exFAT, a file whose 8.3 entry was overwritten is said, and so are names that can be missing after a sector of zeros.
- Where a folder can have lost names, `names_lost_warning` (or `names_lost_unknown`) comes first in a listing, a search and an analysis of 0 rows.
- An ext or XFS volume that lost its superblock opens by a copy (cdexp), and says so. On ext, what a copy does not keep (how it was unmounted, what is free) is null.
- A Btrfs volume whose log tree was not replayed has a LABEL@replayed view (cdexp), as ext and XFS have. A ref is of one volume: from a volume to its view, go by path.
- diff no longer gives an unchanged file as modified because its number in cdexp's list moved (cdexp; Btrfs, UDF, ISO 9660, archives, SquashFS, cramfs, EROFS).
- Reading, searching or hashing a device or a pipe says that there was nothing to read (`kind_note`).
- Where cdexp says that a folder is damaged on the disk itself, no answer advises building the index again.

| Machine | Tier | MCP suite | Time |
| --- | --- | --- | --- |
| macOS | 1 | 12,508 passed, 0 failed, 88 skipped (exit 0; one process, and the same in 4 parts) | 22:39 |
| Windows 11 x64 | 1 | 12,471 passed, 0 failed, 0 errors, 125 skipped (exit 0; one process; the same skips as the pair before) | 27:36 |
| Windows 11 ARM64 (RTX) | 2 | 12,500 passed, 0 failed, 96 skipped (exit 0; one process; the same skips as the pair before) | 28:32 |
| Linux ARM64 (ZGX) | 2 | (not run: its session is offline) | |

cdexp's own whole runs (tools/ci.py): on this Mac 9,953 passed, 0 failed, and the 32 tests that need unrar apart; GUI sweep 968 of 968 (reported by its session). On Windows x64 (Azure VM): 9,989 passed, 0 failed, 149 skipped (reported by that machine's session). On Windows ARM64: 9,993 passed, 0 failed, 137 skipped (reported by that machine's session).

**Known in it, and the one to act on (cdexp's; found by its session on 2026-12-29 after the naming, and reproduced here): a job can say that nothing was found where there is something.** Where a local image file's size or time changes after its volume was indexed and opened, a job on that volume reads an empty index and ends as done with 0 rows.
On a test image a grep went from 161 rows to 0 and a timeline from 637 to 0, while cdexp_find still found all 322 entries. Nothing in the answer says why. The same was seen with 20261229 (900dd255); by its session, the code is from 2026-10-12, so every named build is expected to have it. Remote disks are not expected to, and were not tried.
**Corrected in 20261229c.** Until that is installed: do not trust 0 rows from a job on a local image that can have been written to since it was opened. cdexp_index_volume with rebuild: true makes the jobs right again (tried here); without rebuild it answers that the index is reused, and they stay empty. Better, examine a copy that nothing writes to.

Known in it, cdexp's (reported by its session, whose own record lists more). The first four are corrected after it:

- On ext2, ext3 and ext4, an entry's kind is what the folder that names it says. Where its inode says another, a link has no target and a folder no files (0b4e55c7).
- On ext4, changes that are in fast commits alone are left out of the replayed view, which says so; with nothing else pending there is no view (9256c676).
- An XFS version 4 volume has no replayed view. Of version 5, a view is made of some volumes that Linux refuses to mount (e1ed4d18).
- Nothing says that a local image changed while it was read (4ba7956a).
- Not corrected: the contents that ext-deleted recovers can be another file's, with only the standing words that free blocks may have been overwritten.

Deployed on this Mac on 2026-12-29, 12:51 PST: both tags good, lock files unchanged; this session's old server was stopped before the checkouts changed; server_info gave the pair with both dirty false; doctor exit 0 (23 ok, 2 missing, 0 warnings).

Deployed on Windows 11 x64 on 2026-12-29, 12:51:59 PST (20:51:59 UTC), as its session reports: both tags good, their objects and commits as given here; no lock changes; the old server stopped first; server_info gave the pair with both dirty false; doctor exit 0 (23 ok, 2 missing, 0 warnings). An export through the new server gave the expected SHA-256, and 16 of 16 NTFS-compressed files their right sizes and hashes.

Deployed on Windows 11 ARM64 on 2026-12-29, 14:45:09 PST, as its session reports, after cdexp's run above passed there: both tags good, their objects and commits as given here; server_info gave the pair with both dirty false; doctor 21 ok, 2 missing, 0 warnings, 3 not on this platform. An index was rebuilt (1,443 names) and an export gave the expected SHA-256. What is new for ext, XFS and damaged folders was not tried through the live server.

Rollback: 20261229.

### mcp-stable-20261229: 014d772 (named 2026-12-29, tag object 955eae83ed3e5262dbf5ea35da80e1593d9d3036)

cdexp: `stable-20261229` (900dd255, tag object aaa937f6e03e615de7ca21e0d5d90025adf03e86).

New since 20261228d:

- HFS+ (cdexp): where the volume's attributes file is damaged, files keep their size and contents, with an `entry_note`. Every named build before this one gives them as empty files, with an empty file's hash. **An HFS+ volume whose index named "unreadable extended attributes" should be examined again.**
- ext (cdexp): a file whose inode is lost says so, is refused when read, hashed or exported, and has no owner. `entry_note` comes with every field that it bears on.
- An export says what it did not copy: `not_exported` with the reason, `nothing_from`, and `left_out` by kind below folders. A device or a pipe is not hashed as an empty file (`kind_note`).
- check-times and burns (cdexp): a change journal not read whole, or one that starts after a file was made, no longer gives a firm finding.

| Machine | Tier | MCP suite | Time |
| --- | --- | --- | --- |
| macOS | 1 | 12,463 passed, 0 failed, 88 skipped (exit 0; one process) | 0:22:23 |
| Windows 11 x64 | 1 | 12,426 passed, 0 failed, 0 errors, 125 skipped (exit 0; one process; the same skips as the pair before) | 26:28 |
| Windows 11 ARM64 (RTX) | 2 | 12,455 passed, 0 failed, 96 skipped (exit 0; the same skips as the pair before) | 27:55 |
| Linux ARM64 (ZGX) | 2 | (not run: its session is offline) | |

cdexp's own whole runs (tools/ci.py, reported by its session): on this Mac 9,847 passed, 0 failed, and the 32 tests that need unrar apart; GUI sweep 968 of 968. On Windows x64 (Azure VM): 9,883 passed, 0 failed, 149 skipped (the same skips as for the pair before); 15 validation reports, all met or partly met; sweep 968 of 968; Pythons 3.11 to 3.14, 190 passed each; both installs passed.

Known in it, cdexp's: on JFFS2, where a node of a file is lost, the file can still be given with wrong contents or a wrong size, and no word of it. Its session found this by zeroing sectors one at a time and has not worked out every case yet; every build so far has it. Do not rely on a file's contents, size or hash from a JFFS2 image that is known to be damaged.

Also known, cdexp's (reported by its session): on F2FS, a file whose inode was overwritten with zeros is listed as kind "other" with 0 bytes and no note; and where the first superblock lost the sector with its feature bits, compressed files are given as they are stored, with no word; and names lost with a sector of their folder (zeros in its place) are missing from the listing, and nothing says so. Each is in every named build from stable-20261204 on.

Also known, cdexp's (reported by its session): on FAT, a long name whose 8.3 entry was overwritten with zeros is listed as a file of 0 bytes, changed on 1980-01-01, with no word; and on FAT and exFAT, where a sector of zeros lies where a folder could also end, the names after it are missing from the listing, and only check-volume says that they can be.

Deployed on this Mac on 2026-12-29, 02:58 PST: both tags good, lock files unchanged; this session's old server was stopped before the checkouts changed; server_info gave the pair with both dirty false; doctor exit 0 (23 ok, 2 missing, 0 warnings).

Deployed on Windows 11 x64 on 2026-12-29, 03:00:32 PST (11:00:32 UTC), as its session reports: both tags good, their objects and commits as given here; lock files unchanged; the old server stopped first; server_info gave the pair with both dirty false; doctor exit 0 (23 ok, 2 missing, 0 warnings). An export through the new server gave the expected SHA-256, and 16 of 16 NTFS-compressed files their right sizes and hashes. The HFS+ fix was not tried on the install itself: its tests passed in the tier 1 runs.

Deployed on Windows 11 ARM64 on 2026-12-29, 05:21:38 PST, as its session reports, after cdexp's own ci.py of 900dd255 had passed there (exit 0; 9,887 passed, 0 failed, 137 skipped; sweep 968 of 968; 2 h 19): both tags good before the run and again at the deployment; server_info gave the pair with both dirty false; doctor 21 ok, 2 missing, 0 warnings, 3 not on this platform. An index was built again (1,443 names) and one export gave the expected SHA-256. The HFS+ fix was not tried on the install itself: that machine has no HFS+ disk.

### mcp-stable-20261228d: 2ece25f (named 2026-12-28, tag object 74a8f8f8a5478187b4b82dfc7055da07984809e6)

cdexp: `stable-20261228d` (adaf8bb3, tag object 784b5b56b99ba9a1702d1bffb69763a31d9bdf8b).

Since mcp-stable-20261228c (each with its reasons and tests in docs/history.md):
- **What an image's acquisition could not read is said first where it can hide something.** A list of files made partly from such sectors (`list_unread_warning`); a journal that lies partly on them, so that it cannot be told whether changes are missing (`journal_unsure`); a journal, logfile, ext-journal, ext-deleted, xfs-log, check-times or recycle-bin job whose journal was not read whole (`journal_lost`). Each has its flag. 0 rows there are no sign that nothing happened.
- A Btrfs volume whose log tree was not replayed is warned of, as other file systems' journals are.
- check-volume is offered on Btrfs. With integrity, on Btrfs or ReFS, over a network and over 4 GiB, it needs confirm_cost.
- cdexp_carve's custody note is corrected (the known fault of the pair before), and carving asks no room for the whole disk.
- A disk that a restart of cdexp closed: the error says how to open it again.
- evtx's audit policy is given grouped by setting.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, a clean worktree at 2ece25f, cdexp pinned at adaf8bb3; one process, the tests' own order) | 1 | 12,405 passed, 0 failed, 88 skipped (exit 0) | 23 min 9 s, beside cdexp's own run |
| Windows 11 x64 (Azure VM; one process, the tests' own order) | 1 | 12,368 passed, 0 failed, 0 errors, 125 skipped (exit 0; the same skips as the pair before) | 26 min 5 s |
| Windows 11 ARM64 (RTX) | 2 | 12,397 passed, 0 failed, 96 skipped (exit 0; the same skips as the pair before) | 27 min 33 s |
| Linux ARM64 (ZGX) | 2 | (pending) | |

cdexp's own whole runs (tools/ci.py, reported by its session): on this Mac 9,806 passed, 0 failed, 0 errors, and the two test files that need unrar apart, 32 passed; validation 15 reports, all met or partly met, as for the pair before; GUI sweep 968 of 968; Pythons 3.11 to 3.14, 192 passed each; both installs passed. On Windows x64 (Azure VM, reported by that machine's session): 9,842 passed, 0 failed, 149 skipped.

No dependency of either changed since the pair before.

**Known faults of this pair** (corrected since, for the next one), two in check-times on NTFS, and in the pairs before too. A finding given as `inconsistent`, "written outside NTFS", can be an ordinary change of a time:
- a `logfile` finding, where the volume has no change journal, or one that starts after the file was created ($LogFile does not have every such change). Compare the file's created time with the oldest record of kind journal before reporting one;
- a usn, logfile or history finding, where some of the change journal lies on sectors that the image's acquisition could not read. The job has `journal_lost` for the volume's own journals; with `history` or `also`, another copy's are not named.

And in burns: over a change journal of which some lies on such sectors, 0 rows say "not found" with no word that the journal was not read whole.

Also known, cdexp's: on ext2, ext3 and ext4, a file whose inode reads as zeros (a bad sector copied as zeros) is listed as kind "other" with 0 bytes, times of 1970 and the owner 0, and no note. Run here on the pair, on 2026-12-28 (this corrects the first wording): reading it gives 0 bytes, and cdexp_hash_files the hash of an empty file; cdexp_export and `cdexp cp` leave it out with no word ("Exported 0 of 0 file(s)", done), and cdexp_search_files does not select it. HFS+ and JFFS2 have such cases too.

Known since 2026-12-28, after the naming, cdexp's, **and in every named build before this one** (its session ran the same image through a60e0f94 and through 00305204 of 2026-10-12, the first commit of cdexp/apple.py, with the same result; reproduced here on the pair, listed, hashed and exported as empty), so a rollback does not help: on HFS+, where one node of the volume's attributes file is damaged, every file with an extended attribute that it held is listed, copied and hashed as an empty file. One zeroed sector did that to 65 of 65 files of a test image. The index's `problems` say "unreadable extended attributes of PATH", but not that the size is wrong, and name at most 50. Until the fix: where an HFS+ index has one such problem, do not report any file of 0 bytes on that volume as empty, named there or not, nor use its hash.

Deployed on this Mac on 2026-12-28, 22:29 PST: both tags good, lock files unchanged; this session's old server was stopped before the checkouts changed; server_info gave the pair with both dirty false; doctor exit 0 (23 ok, 2 missing, 0 warnings).
Windows 11 x64 (laptop, live since 22:30:58 PST on 2026-12-28, reported by its session): both tags good; lock files unchanged; server_info gave the same pair, both dirty false; doctor exit 0 (23 ok, 2 missing, 0 warnings); an exported file and 16 of 16 files of an NTFS-compressed image had the right SHA-256.
Windows 11 ARM64 (RTX, live since 00:51:58 PST on 2026-12-29, reported by its session): cdexp's own whole run of adaf8bb3 first, 9,846 passed, 0 failed, 137 skipped, sweep 968 of 968; both tags good; server_info gave the same pair, both dirty false; doctor 21 ok, 2 missing, 0 warnings, 3 not on this platform; an exported file had the right SHA-256.

### mcp-stable-20261228c: 7735bca (named 2026-12-28, tag object 8609b761ff697c8e5d9b455f6e6733a5cf7177a3)

cdexp: `stable-20261228c` (a60e0f94, tag object e166173790765c3894b85967baa4cde4f19a68df).

Since mcp-stable-20261228b (each with its reasons and tests in docs/history.md):
- **`cdexp_export_find` saves everything that a cdexp_find matches as one CSV under the export root** (the owner's decision of 2026-12-28): up to 200,000 matches, all of one build of the index; a list that would be cut is refused.
- The faults known in the pair before are corrected: HFS+ hard links, the end of UDF files that Linux wrote, a POSIX mode of more than 16 bits, a split set inside a disk (read whole, with a note where a part is missing), and cdexp_find's text on `mode`.
- Solid Windows images (`.esd`) are read, and check-archive's path to the first part of a split set reads the parts beside it.
- cdexp_stat of a file in a Windows image, tar or RAR says where its owner is given, and pages through a file's extended attributes.
- Text searches, exif and doc-meta in a solid `.esd` or 7z give their rows in the order the files lie in, with a note; they are read much faster so.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, a clean worktree at 7735bca, cdexp pinned at a60e0f94, the test files in four parts at once, each its own `--basetemp`) | 1 | 12,260 passed, 0 failed, 88 skipped (exit 0) | 7 min 26 s (the longest part, beside cdexp's own run) |
| Windows 11 x64 (Azure VM; one process, the tests' own order) | 1 | 12,223 passed, 0 failed, 125 skipped (exit 0) | 25 min 7 s |
| Windows 11 ARM64 (RTX) | 2 | 12,252 passed, 0 failed, 96 skipped (exit 0; the pair before had 94: 2 more POSIX-only cases in tests/test_zgx_1223_folders.py) | 27 min 35 s |
| Linux ARM64 (ZGX) | 2 | (pending) | |

Also on this Mac, the same two commits in one process and the tests' own order: 12,260 passed, 0 failed, 88 skipped (21 min 47 s).

cdexp's own whole runs (tools/ci.py, reported by its session): on this Mac exit 0, 9,682 passed, 0 failed, and the two test files that need unrar apart, 32 passed; validation 15 reports, all met or partly met, as for the pair before; GUI sweep 962 of 962; Pythons 3.11 to 3.14, 192 passed each; both installs passed. On Windows x64 (Azure VM, reported by that machine's session): exit 0, 9,718 passed, 0 failed, 149 skipped, 140.7 min.

No dependency of either changed since the pair before.

**Known fault, in every pair since 20261217** (corrected since, for the next pair). cdexp_carve's custody_note, in its answer and in the provenance logs, says that PhotoRec writes in the export folder by path and that custody is weaker than an export's. That is no longer so: PhotoRec works in a private folder of cdexp's cache, and the carved files are copied out, each checked. The files, hashes and other records are right. Carving is also refused where the whole disk would not fit under the export root, which is not needed.

A first candidate, 62075a9 with 93eaf2dd, passed on this Mac and was not named: on Windows cdexp showed the whole folder path of a split set's first part, and udf-history called the bytes past a file's extents "recorded".

Deployed on this Mac on 2026-12-28 by 13:49 PST: both tags good; server_info gave the pair with both dirty false, doctor exit 0 (23 ok, 2 missing). The checkouts were changed before this session's old server had stopped (its stop command failed); it was then stopped, and the server checked is one started after the change.
Windows 11 x64 (laptop, reported by 13:51 PST): both tags good; lock files unchanged; server_info gave the same pair, both dirty false; doctor exit 0 (23 ok, 2 missing, 0 warnings); an export verified, and 16 of 16 test files exported from a new index with the right SHA-256.

Windows 11 ARM64 (RTX, live since 16:51 PST on 2026-12-28): both tags good; server_info gave the pair with both dirty false; doctor 21 ok, 2 missing, 0 warnings, 3 not on this platform; one exported file verified; `compressed-end` found none on an index of 1,443 names. cdexp's own whole run there: 9,722 passed, 0 failed, 137 skipped.

### mcp-stable-20261228b: cc05f0f (named 2026-12-28, tag object af8894c1d764871a91a4be6e53285d93d12d990d)

cdexp: `stable-20261228b` (ec4fbf1e, tag object 5df16e0b29f68115caa5a4d1f0633143e9117590).

Since mcp-stable-20261228 (each with its reasons and tests in docs/history.md):
- Extended attributes: shown by cdexp_stat and read whole (variant `ea`) on ext, XFS, Btrfs, F2FS and EROFS; found by cdexp_find (`ea`, `user-ea`, `acl`) on them. A filter that cdexp does not look for on a file system is refused and no longer answered with an empty list.
- A `$LogFile` that was not read whole leads the status and pages of logfile, check-times and recycle-bin jobs (`log_damage`), and is a flag.
- cdexp_accounts gives the sudo rules that match no account listed, not their number alone.
- Windows images (`.wim`, `.swm`): cdexp_ls gives the call that checks one, and the texts name them.
- cdexp_open_inner's text no longer says that an image with files beside it is refused. recycle-bin's `folder_was_empty`, programs with file capabilities, quota records and overwritten-before-delete are named in the help.
- The refusal of a `hash_changed` diff opens with what is not known before it runs.
- **The contents and hashes of NTFS-compressed files are right (cdexp 9f449d0f; wrong in every pair before, see the next record), and cdexp_find's `with_` `compressed-end` lists the files that were given wrong.**
- The refusal of a `hash_changed` diff where a side's size is not known opens with what it reads too.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, a clean worktree at cc05f0f, cdexp pinned at ec4fbf1e, the test files in five parts at once, each its own `--basetemp`) | 1 | 12,191 passed, 0 failed, 88 skipped (exit 0) | 5 min 36 s (the longest part) |
| Windows 11 x64 (Azure VM, 25H2 build 26200, CPython 3.13.14, no admin rights; five parts at once) | 1 | 12,156 passed, 0 failed, 123 skipped (exit 0; the same skips as the pair before) | 10 min 40 s |
| Windows 11 ARM64 (RTX) | 2 | 12,185 passed, 0 failed, 94 skipped (exit 0; one process, the tests' own order; the same skips as the pair before) | 25 min 16 s |
| Linux ARM64 (ZGX) | 2 | 12,184 passed, 0 failed, 95 skipped (exit 0; the same skips as the pair before) | 18 min 4 s |

Also on this Mac, the same two commits in one process and the tests' own order: 12,191 passed, 0 failed, 88 skipped (20 min 24 s).

cdexp's own whole runs: 9,564 passed, 0 failed on this Mac, sweep 962 of 962; 9,600 passed, 0 failed, 149 skipped on Windows x64 (138.9 min).

The automatic security reviews of cdexp's last two commits found nothing, as cdexp's session reports; that of the ones before found three faults in the new filter and the new reader, fixed before ec4fbf1e.

**Known faults, in the pair before too** (all corrected since, for the next pair). HFS+: hard links made by Linux or by macOS before 10.5, and the other names of a hard-linked folder (Time Machine's), are listed as empty files, with nothing said.
A split set (X.001, a split zip, RAR or cabinet set, X.swm) that lies inside a disk opens as its first part only; of a raw X.001 nothing says so. UDF written by Linux: the end of a file that grew inside its last block is given as zeros. A crafted POSIX mode of more than 16 bits (Btrfs, ZFS, archives) makes the listing of its folder fail with an error. In this server, cdexp_find's text says that `mode` is for ext and XFS only: it works on HFS+, APFS and the other file systems that keep a POSIX mode.

Deployed on this Mac on 2026-12-28 at 06:08 PST: both tags good, server_info gave the pair with both dirty false, doctor exit 0 (23 ok, 2 missing).

Windows 11 x64 (ASUS, the laptop; reported on 2026-12-28): both tags good; server_info gave the pair with both dirty false; doctor exit 0 (23 ok, 2 missing, 0 warnings); one export verified. On cdexp's NTFS-compressed volume `find --with compressed-end` (its command line) listed the 6 files expected, and all 16 files with a known SHA-256 matched it.

Linux ARM64 (ZGX, live since 07:27 PST on 2026-12-28): both tags good; no dependency changes; doctor exit 0 (25 ok, 0 missing, 0 warnings); server_info gave the pair with both dirty false, carving off; the export check verified 2 of 2 files. cdexp's own whole run there: 9,618 passed, 0 failed, sweep 962 of 962.

Windows 11 ARM64 (RTX, live since 08:52 PST on 2026-12-28): both tags good; server_info gave the pair with both dirty false; doctor exit 0 (21 ok, 2 missing, 0 warnings, 3 not on this platform); one exported file verified; `compressed-end` works there on an NTFS volume with no such file. cdexp's own whole run there: 9,604 passed, 0 failed, 137 skipped, sweep 962 of 962 (2 h 15 min).

The independent security review checked the exact pair on 2026-12-28 (Windows ARM64): its 51 checks of this server and its 4 of cdexp's repairs passed, the compressed files among them. It keeps the known faults above open until the next pair, and says that its checks are no clearance of the whole.

A first candidate, fd41082 with 2655baaf, passed on this Mac and was not named, because of the fault in NTFS-compressed files.

### mcp-stable-20261228: 2dd594d (named 2026-12-27, tag object 75f6e3c5)

cdexp: `stable-20261228` (1433f7ab, tag object bab57496).

Since mcp-stable-20261227b (each with its reasons and tests in docs/history.md):
- An image that is not whole is said to be so and flagged (`image_incomplete`): one that ends before its partitions, or whose file system is larger than what is there. It is looked at by cdexp_disk_info, an index,
  the journal kinds and a search of raw bytes. Where the disk goes on past the partition, only the partition is said to be smaller than its file system (`file_system_larger`).
- A flag of a volume goes when the disk no longer lists that volume, and only by an answer that is whole.
- A DMG's check is told as what it is: CRC-32s, which show damage and not that nobody changed the image.
- check-image is offered only for an image that stored something to compare. It was offered for any disk with a line of evidence (a VHD Set, a source without a version marker), where it can only fail.
- In a blind examination, the address in a source's version line, the name and file of a snapshot, and the name of a qcow2's data file are hidden. The first two were shown in every pair before this one.
- cdexp_ls gives a folder's names alone (`rows_as: "names"`); the reasons for unread folders are given when an index is reused.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, a clean worktree at 2dd594d, cdexp pinned at 1433f7ab, the test files in five parts at once, each its own `--basetemp`) | 1 | 12,114 passed, 0 failed, 88 skipped (exit 0) | 4 min 33 s (the longest part) |
| Windows 11 x64 (an Azure VM, build 26200, not an administrator, Python 3.13.14; five parts) | 1 | 12,079 passed, 0 failed, 123 skipped (the same skips as the pair before) | 10 min 9 s |
| Windows 11 ARM64 (RTX) | 2 | 12,108 passed, 0 failed, 94 skipped (exit 0; one process, the tests' own order; the same skips as the pair before) | 24 min 7 s |
| Linux ARM64 (ZGX) | 2 | 12,107 passed, 0 failed, 95 skipped (exit 0; the same skips as the pair before) | 17 min 26 s |

Also on this Mac: 160c5de, the commit before it, against cdexp d0c167d3 in one process and the tests' own order: 12,097 passed, 0 failed, 102 skipped (18 min 54 s). RTX's whole run of 778b3e7 against d0c167d3 (12,089 passed,
2 failed, 107 skipped) had found two faults of the tests, fixed in 160c5de.

cdexp's own whole runs: 9,493 passed, 0 failed on this Mac, sweep 960 of 960; 9,529 passed, 0 failed, 149 skipped on Windows x64, sweep 960 of 960 (139.1 min).

**Not adopted yet** (cdexp has them, this server's texts do not name them): extended attributes of ext and XFS and their download, file capabilities in `persistence`, WIM archives, XFS quota records in check-volume.
**Known fault, in this pair and in every pair before it: the contents, hashes and searches of some NTFS-compressed files are wrong, with no warning** (found by cdexp's session on 2026-12-28). A file compressed by NTFS (attribute 0x800, `compact /c`; not WOF) whose last 64 KiB part takes as many bytes on the disk as the
file has left in it is given with that part still compressed. Only a size that is a multiple of the cluster size can be hit, and 4,096 bytes in one cluster is the usual one. On one Windows XP image 212 files were hit, system DLLs among them. Check a hash of such a file with another tool. Everything that reads a file's contents is affected (exports, hashes, known-bad matching, searches, the analyses that parse files), and an image opened from inside a volume where the image file is itself one of those; listings, names, times, sizes and raw reads are not.
Fixed in cdexp 9f449d0f, for the next pair, whose cdexp_find with `with_: ["compressed-end"]` lists the files hit. cdexp keeps no contents and no hashes between runs, so no index is to be built again, but for that of such an inner image; hash lists, exports and bookmarks with a hash are to be made again for the files listed.
**Known fault:** cdexp_open_inner's text says that an image with a parent, a backing file or extents of its own, a qcow v1 and an encrypted qcow2 are refused. cdexp opens them (in every pair since December's first). Corrected on main in 1cb228b, for the next pair.
**Known faults found after it was named** (corrected on main, for the next pair): cdexp_find with a `with_` filter that this cdexp does not look for on the volume's file system (`ea` on ext, say) gives an empty list, which is no sign that no file has one (4d4aeee; in every pair before it too).
check-times on a damaged `$LogFile` says so in summary.coverage only, not in its status or in cdexp_flagged (dd3d5d7). `missing_bytes`, and so `file_system_larger`, can be wrong for an HFS+ or NTFS volume opened by the copy of its header (cdexp 7e523e87).
**Disks made of several files, one of them at a URL, are indexed again** once.

Deployed on this Mac (22:48 PST): both tags good; no package changes; this session's own server stopped, others on this Mac change at their next start; both trees clean after; doctor exit 0 (23 ok, 2 missing, 0 warnings); server_info gave cdexp 1433f7ab (dirty false) and mcp_server {tag mcp-stable-20261228, commit 2dd594d, dirty false}, carving off, no export root. To go back: mcp-stable-20261227b with stable-20261227b, which brings its known faults back.
Windows 11 x64 (the laptop, reported 22:50 PST): both tags good; no package changes; doctor exit 0 (23 ok, 2 missing, 0 warnings); server_info gave the same pair, both dirty false; one file exported through a separate server of the same install had the expected SHA-256.

Linux ARM64 (ZGX, reported on 2026-12-28): both tags good; no dependency changes; doctor exit 0 (25 ok, 0 missing, 0 warnings); server_info gave the same pair, both dirty false, carving off; the export check verified 2 of 2 files. cdexp's own whole run there: 9,547 passed, 0 failed; sweep 960 of 960.
Windows 11 ARM64 (RTX, live since 01:31 PST on 2026-12-28): both tags good; doctor exit 0 (21 ok, 2 missing, 0 warnings, 3 not on this platform); server_info gave the same pair, both dirty false; one exported file verified. cdexp's own whole run there: 9,533 passed, 0 failed, 137 skipped; sweep 960 of 960. No real WIM, DMG or qcow2 with snapshots was tried through the server there.

### mcp-stable-20261227b: 9148607 (named 2026-12-27, tag object f11d580b)

cdexp: `stable-20261227b` (d0c167d3, tag object 5fc2d160).

Since mcp-stable-20261227 (each with its reasons and tests in docs/history.md):
- cdexp_flagged gives a disk's volumes whose index has problems (`volume_problems`), and how many volumes cdexp recognised and could not read (`volumes_not_read`).
- cdexp_decode_text answers where `row` is a log's line number or a place in a filtered page, and says which row it decoded.
- A finished index job says why its first unread folders were not read (`unreadable_why`).
- cdexp: a UFS superblock with impossible numbers no longer ends the listing of the disk's volumes, and a false one no longer hides a volume; UFS, HFS+ and QNX6 try every copy; F2FS says when a
  folder's names are another folder's; a QNX file whose name is lost, and ReiserFS files that no folder names, are listed. This ends the three known faults of cdexp in mcp-stable-20261227.

**Volumes of UFS, QNX, F2FS and ReiserFS are indexed again** at their next use.
**Carving is off in this pair** unless the examiner sets `CDEXP_MCP_CARVE=1`.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, a clean worktree at 9148607, cdexp pinned at d0c167d3, the test files in five parts at once, each its own `--basetemp`) | 1 | 11,934 passed, 0 failed, 88 skipped (exit 0) | 4 min 9 s (the longest part) |
| Windows 11 x64 (an Azure VM, build 26200, not an administrator, Python 3.13.14; five parts) | 1 | 11,899 passed, 0 failed, 123 skipped (the same skips as the pair before) | 9 min 50 s |
| Windows 11 ARM64 (RTX) | 2 | 11,928 passed, 0 failed, 94 skipped (the same skips as the pair before) | 21 min 57 s |
| Linux ARM64 (ZGX) | 2 | 11,927 passed, 0 failed, 95 skipped (the same skips as the pair before) | 16 min 8 s |

cdexp's own whole runs: 9,165 passed, 0 failed on this Mac, sweep 942 of 942; 9,201 passed, 0 failed, 147 skipped on Windows x64.

**Known faults:** (cdexp's; the rest of its list is in its own record)
- A split image (X.001, X.002, ...) without its last parts passes for a whole, shorter disk; only the volume says that it runs past the end (cdexp 1ad0aa3a, after it, says so).
- The copy of a damaged UFS superblock is looked for in the first MiB only.

Deployed on this Mac (08:45 PST): both tags good; no package changes; this session's own server stopped, others on this Mac change at their next start; both trees clean after; doctor exit 0 (23 ok, 2 missing, 0 warnings); server_info gave cdexp d0c167d3 (dirty false) and mcp_server {tag mcp-stable-20261227b, commit 9148607, dirty false}, carving off, no export root. To go back: mcp-stable-20261227 with stable-20261227, which brings its known faults back.
Windows 11 x64 (the laptop, reported the same morning): both tags good; no package changes; doctor exit 0 (23 ok, 2 missing, 0 warnings); server_info gave the same pair, both dirty false; one file exported through a separate server of the same install had the expected SHA-256.
Linux ARM64 (tier 2, 10:00 PST): cdexp's own run 9,219 passed, 0 failed, sweep 942 of 942. Deployed: both tags good; no package changes; doctor exit 0 (25 ok, 0 missing, 0 warnings); server_info gave the same pair, both dirty false; an export of two files was verified.
Windows 11 ARM64 (tier 2, 11:16 PST): cdexp's own run 9,205 passed, 0 failed, 135 skipped, sweep 942 of 942, Python 3.11 to 3.14 each passed. Deployed: doctor exit 0 (21 ok, 2 missing, 0 warnings, 3 not on this platform); server_info gave the same pair, both dirty false; an export of one file was verified. **The pair is on all four machines.** Not tested there beyond the suites: indexing a real UFS, F2FS, QNX or ReiserFS volume again, and real damaged volumes.

### mcp-stable-20261227: 611af50 (named 2026-12-27, tag object f41a43cb)

cdexp: `stable-20261227` (00a50b40, tag object 623780e9).

Since mcp-stable-20261226d (each with its reasons and tests in docs/history.md):
- **cdexp_flagged names a change journal's absence only where cdexp can tell it from damage** (Codex's review, Medium). This ends that known fault of mcp-stable-20261226d, with cdexp's own part (060839f8, c0593042).
- doc-meta runs with `deleted: true` and `preview: true`, which is what it does anyway, and says why a document's text is missing.
- cdexp_decode_text names the rows that hold different payloads, and decodes one by `row`.
- cdexp_accounts counts the sudo rules that match no account.
- A page with cut cells says how to keep one column whole.
- cdexp: damaged HFS+, UFS, QNX, F2FS, EROFS and JFFS2 volumes say what could not be read, which ends the second known fault there; APFS, HFS+, UFS, QNX6 and UDF are opened by the copies they keep where the start is damaged, and the change journal is read by its own file record where $Extend is.

**Volumes of APFS, HFS+, UFS, QNX, F2FS, EROFS and JFFS2 are indexed again** at their next use.
**Carving is off in this pair** unless the examiner sets `CDEXP_MCP_CARVE=1`.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, a clean worktree at 611af50, cdexp pinned at 00a50b40, the test files in five parts at once, each its own `--basetemp`) | 1 | 11,878 passed, 0 failed, 88 skipped (exit 0) | 5 min 0 s (the longest part) |
| Windows 11 x64 (an Azure VM, build 26200, not an administrator, Python 3.13.14; five parts) | 1 | 11,843 passed, 0 failed, 123 skipped (the same skips as the pair before) | 9 min 6 s |
| Windows 11 ARM64 (RTX) | 2 | 11,872 passed, 0 failed, 94 skipped | 23 min 12 s |
| Linux ARM64 (ZGX) | 2 | 11,871 passed, 0 failed, 95 skipped | 15 min 59 s |

cdexp's own whole runs: 9,063 passed, 0 failed on this Mac, sweep 942 of 942; 9,099 passed, 0 failed, 147 skipped on Windows x64.

**Known faults, fixed after it** (the first three are cdexp's, and older than this pair):
- One damaged number in a UFS superblock ends the listing of all the disk's volumes with an error.
- A false UFS superblock at 64 KiB has a whole volume listed as empty.
- A damaged address on F2FS can have a folder listed with another folder's names, with no word.
- cdexp: where $Extend is damaged, a volume's problems say "not read, the change journal", though kind journal then reads it.
- cdexp_flagged does not say that a volume's index has problems (b20c814 does). cdexp_disk_info does: read `problems` there before a report.

Deployed on this Mac (03:58 PST): both tags good; no package changes; this session's own server stopped, others on this Mac change at their next start; both trees clean after; doctor exit 0 (23 ok, 2 missing, 0 warnings);
server_info gave cdexp 00a50b40 (dirty false) and mcp_server {tag mcp-stable-20261227, commit 611af50, dirty false}, carving off, no export root. To go back: mcp-stable-20261226d with stable-20261226d, which brings its known faults back.
Windows 11 x64 (the laptop, reported the same morning): both tags good; no package changes; doctor exit 0 (23 ok, 2 missing, 0 warnings); server_info gave the same pair, both dirty false; one file exported through a separate server of the same install had the expected SHA-256.
Linux ARM64 (tier 2, reported the same morning): 11,871 passed, 0 failed, 95 skipped, total 11,966, in 15 min 59 s; cdexp's own run 9,117 passed, 0 failed, sweep 942 of 942. Deployed: both tags good; no package changes; doctor exit 0 (25 ok, 0 missing, 0 warnings); server_info gave the same pair, both dirty false; an export of two files was verified.
Windows 11 ARM64 (tier 2, reported the same morning): the MCP suite gave 11,872 passed, 0 failed, 94 skipped, total 11,966, in 23 min 12 s; cdexp's own run 9,103 passed, 0 failed, 135 skipped, sweep 942 of 942, in 2 h 9 min. Deployed (08:14 PST): both tags good; doctor exit 0 (21 ok, 2 missing, 0 warnings, 3 not on this platform); server_info gave the same pair, both dirty false; an export of one file was verified. Not tested there: indexing a real volume of the kinds above again, and real damaged volumes.

### mcp-stable-20261226d: ebbf119 (named 2026-12-26, tag object 63b26739)

cdexp: `stable-20261226d` (1a1f6942, tag object ca35476b).

Since mcp-stable-20261226c (each with its reasons and tests in docs/history.md):
- cdexp's own start is not counted in the time a blind examination gives its list of disks, so a first call is not refused for it.
- A diff whose rows hold mail stores offers mail-diff of the same two sides.
- udf-history says when a file or folder got another name, and a listing gives each deleted UDF folder's time of naming.
- A `where` test for a time to the second no longer calls that time absent where rows have it with a fraction.
- cdexp_flagged says where a failed job would fail the same way again, and what to do in its place.
- cdexp: a damaged ISO 9660 disc is read as far as it can be; two files of one name in a folder are two entries; a raw CD image is known by sectors 16 to 18 where its first are damaged; dynamic disks and ZFS pools are read by the copies at the disk's end where the start is damaged; fat-orphans looks at the first part of what lies outside the partitions.

**Changed:** on an ISO image made on a Mac without UDF, volume `0:joliet` is volume `0` now, and the other tree is `0:rockridge`.
**Carving is off in this pair** unless the examiner sets `CDEXP_MCP_CARVE=1`.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, a clean worktree at ebbf119, cdexp pinned at 1a1f6942, the test files in five parts at once, each its own `--basetemp`) | 1 | 11,823 passed, 0 failed, 88 skipped (exit 0) | 4 min 11 s (the longest part) |
| Windows 11 x64 (an Azure VM, build 26200, not an administrator, Python 3.13.14; five parts) | 1 | 11,788 passed, 0 failed, 123 skipped (each part exit 0; the same skips as the pair before) | 8 min 52 s |
| Windows 11 ARM64 (RTX) | 2 | 11,817 passed, 0 failed, 94 skipped (exit 0; the same skips as the pair before) | 25 min 38 s |
| Linux ARM64 (ZGX) | 2 | 11,816 passed, 0 failed, 95 skipped (exit 0; the same skips as the pair before) | 15 min 54 s |

cdexp's own whole runs: 8,972 passed, 0 failed on this Mac, sweep 942 of 942; 9,008 passed, 0 failed, 147 skipped on Windows x64.

**Known faults, fixed after it:**
- `journal` says "this volume has no change journal" also where damage kept it from being looked up (8 of 11 damaged copies of a test disk, by its session). cdexp_flagged's note says that none was found to read, never that there was none. Fixed in 060839f8.
  **This server's part (Codex's review, Medium):** the field `why` beside that note says `no_change_journal`, a definite absence, for those jobs too. Go by the note, not by the field alone.
  Fixed after this build: `journal_not_found_or_unreadable`, unless cdexp can tell the two apart.
- Names can be missing with no word from damaged HFS+, UFS, QNX, F2FS and EROFS folders, and from a JFFS2 volume with a false node size. Fixed by 4f768316.

Deployed on this Mac (23:49 PST): both tags good; no package changes; this session's own server stopped, others on this Mac change at their next start; both trees clean after; doctor exit 0 (23 ok, 2 missing, 0 warnings);
server_info gave cdexp 1a1f6942 (dirty false) and mcp_server {tag mcp-stable-20261226d, commit ebbf119, dirty false}, carving off, no export root. To go back: mcp-stable-20261226c with stable-20261226c, which has the journal fault too.
Windows 11 x64 (the laptop, reported just after): both tags good; no package changes; doctor exit 0 (23 ok, 2 missing, 0 warnings); server_info gave the same pair, both dirty false; one file exported through the deployed server, in a check with an export folder of its own, had the expected SHA-256.
Linux ARM64 (ZGX, reported on 2026-12-27): both tags good; no dependency changes; doctor exit 0 (25 ok, 0 missing, 0 warnings); server_info gave the same pair, both dirty false; an export of 2 files verified. cdexp's own whole run there: 9,026 passed, 0 failed, sweep 942 of 942.
Windows 11 ARM64 (RTX, 03:03 PST on 2026-12-27): both tags good; doctor exit 0 (21 ok, 2 missing, 0 warnings, 3 not on this platform); server_info gave the same pair, both dirty false; an index built again gave the same 1,443 names; one export verified. cdexp's own whole run there: 9,012 passed, 0 failed, 135 skipped, sweep 942 of 942. Not tried by hand there: a real damaged disc, and a real ISO image made on a Mac.

### mcp-stable-20261226c: fe9eb3c (named 2026-12-26, tag object 3eca5b53)

cdexp: `stable-20261226c` (ad1a27c1, tag object 38bebfc9).

Since mcp-stable-20261226b (each with its reasons and tests in docs/history.md):
- **cdexp: a Google Cloud reader VM starts without the evidence**, which is attached once the VM has proved itself (8fe761ed), and a running reader proves itself again before it gets another disk (5ee9e0a0). Readers started by an earlier build are refused. This ends the first known fault under mcp-stable-20261226b.
- clock-changes counts a logged change once. This ends the second known fault there.
- A diff can hash only the files whose entries differ already (`hash_changed`), inside disk images too. A small hashed diff with a remote side starts with a limit of its own, without a confirm_cost.
- clock-changes gives a short verdict for each stretch of wrong time (`clock_stretches`), and srum can correct the times written on a wrong clock.
- fat-orphans tries the boot sectors of earlier FAT file systems, and those that fit come as ready calls (`earlier_volumes`).
- A list cut to fit a page gets back the items that still fit.
- A `not` test on a value that no row has says that it left nothing out.

**Carving is off in this pair** unless the examiner sets `CDEXP_MCP_CARVE=1`.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, a clean worktree at fe9eb3c, cdexp pinned at ad1a27c1, the test files in five parts at once, each its own `--basetemp`) | 1 | 11,730 passed, 0 failed, 88 skipped (exit 0) | 5 min 9 s (the longest part) |
| Windows 11 x64 (an Azure VM, build 26200, not an administrator, Python 3.13.14; five parts) | 1 | 11,695 passed, 0 failed, 123 skipped (each part exit 0; the same skips as the pair before) | 9 min 53 s |
| Windows 11 ARM64 (RTX) | 2 | 11,724 passed, 0 failed, 94 skipped (exit 0; the same skips as the pair before) | 27 min 27 s |
| Linux ARM64 (ZGX) | 2 | 11,723 passed, 0 failed, 95 skipped (exit 0; the same skips as the pair before) | 15 min 51 s |

cdexp's own whole runs: 8,921 passed, 0 failed on this Mac, sweep 942 of 942 (its second run: the first had one failure, of a test's own web server on a busy Mac); 8,957 passed, 0 failed, 147 skipped on Windows x64.
Tried by hand on the disks of round r1229: `hash_changed` with `into_images`, and `clock_stretches`, were right. fat-orphans looks for no earlier boot sector where more than 2 GiB lies written outside the partitions, and says so: cdexp 3ef5f53c, after this pair, looks at the first part there.

Deployed on this Mac (18:14 PST): both tags good; no package changes; no Google Cloud reader among the saved sources; this session's own server stopped, others on this Mac change at their next start; both trees clean after; doctor exit 0 (23 ok, 2 missing, 0 warnings);
server_info gave cdexp ad1a27c1 (dirty false) and mcp_server {tag mcp-stable-20261226c, commit fe9eb3c, dirty false}, carving off, no export root. To go back: mcp-stable-20261226b with stable-20261226b, which brings its two known faults back.
The caution about `cdexp gcp open` ends on a machine once this pair is live there. Readers started by an earlier build are refused: close them (`cdexp gcp close NAME`) and open again.
Windows 11 x64 (the laptop, reported the same day): both tags good; no package changes; no open Google Cloud reader before it; doctor exit 0 (23 ok, 2 missing, 0 warnings); server_info gave the same pair, both dirty false; an export through the deployed server, in a separate check, had the expected SHA-256.
Linux ARM64 (ZGX, reported the same day): both tags good; no dependency changes; doctor exit 0 (25 ok, 0 missing, 0 warnings); server_info gave the same pair, both dirty false; the export check verified 2 of 2 files. cdexp's own whole run there: 8,975 passed, 0 failed; sweep 942 of 942. No saved disks there, and `cdexp gcp open` was not tried against Google from it.
Windows 11 ARM64 (RTX, live since 20:53 PST the same day): both tags good; no package changes; no Google Cloud source saved before it; doctor exit 0 (21 ok, 2 missing, 0 warnings, 3 not on this platform); server_info gave the same pair, both dirty false; an index was built again, and an export of one file had the expected SHA-256. cdexp's own whole run there: 8,961 passed, 0 failed, 135 skipped; sweep 942 of 942. A real Google Cloud reader was not tried there.

### mcp-stable-20261226b: 0dbc224 (named 2026-12-26, tag object 9ccefd6a)

cdexp: `stable-20261226b` (3c6d4728, tag object 890120ab).

Since mcp-stable-20261226 (each with its reasons and tests in docs/history.md):
- A hashed diff with a remote side starts without a confirm_cost where the agent gives a fetch_limit of 0 to 4 GiB; one that reached it is told as not whole everywhere. The limit counts what Amazon's library asks for again too (cdexp 31975849).
- cdexp_owner names a finished recovery job where an offset has no file.
- A job of 0 rows says why for eleven more analyses (cdexp's no_rows), and "left out" no longer says that the records were read.
- A job of 0 rows on a volume whose journal was not replayed, or is not known to be, says so first.
- A job's own pages say that it read a replayed view.
- The record of job numbers is made readable by its account only.
- cdexp: a carve's manifest names the carved disk's own source only (95aae4fb). The pairs before it could name another case's: see the known fault under mcp-stable-20261226.

**Carving is off in this pair** unless the examiner sets `CDEXP_MCP_CARVE=1`.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, a clean worktree at 0dbc224, cdexp pinned at 3c6d4728, the test files in five parts at once, each its own `--basetemp`) | 1 | 11,612 passed, 0 failed, 88 skipped (exit 0) | 6 min 26 s (the longest part) |
| Windows 11 x64 (an Azure VM, build 26200, not an administrator, Python 3.13.14; five parts) | 1 | 11,577 passed, 0 failed, 123 skipped (each part exit 0; the same skips as the pair before) | 10 min 32 s |
| Windows 11 ARM64 (RTX) | 2 | 11,606 passed, 0 failed, 94 skipped (exit 0; the same skips as the pair before) | 21 min 59 s |
| Linux ARM64 (ZGX) | 2 | 11,605 passed, 0 failed, 95 skipped (exit 0; the same skips as the pair before) | 15 min 39 s |

Deployed on this Mac (13:01 PST): both tags good; no Google Cloud reader among the saved sources; this session's own server stopped, others on this Mac change at their next start; both trees clean after; doctor exit 0 (23 ok, 2 missing, 0 warnings);
server_info gave cdexp 3c6d4728 (dirty false) and mcp_server {tag mcp-stable-20261226b, commit 0dbc224, dirty false}, carving off, no export root. To go back: mcp-stable-20261226 with stable-20261226.
Windows 11 x64 (the laptop, reported the same day): both tags good; no package changes; doctor exit 0 (23 ok, 2 missing, 0 warnings); server_info gave the same pair, both dirty false; an export through the deployed server had the expected SHA-256.
Its search of the user folder and the drives D:, E: and F: found 777 cdexp-manifest.csv files, 3 of them carves' (all its own tests'), none with "source http" (11 folders could not be listed).
Linux ARM64 (ZGX, reported the same day): both tags good; no dependency changes; doctor exit 0 (25 ok, 0 missing, 0 warnings); server_info gave the same pair, both dirty false; the export check verified 2 of 2 files. cdexp's own whole run there: 8,960 passed, 0 failed; sweep 938 of 938.
Windows 11 ARM64 (RTX, reported the same day): both tags good, checked again just before the swap; doctor exit 0 (21 ok, 2 missing, 0 warnings, 3 not on this platform); server_info gave the same pair, both dirty false; an index built again gave the same 1,443 names; one export verified. cdexp's own whole run there: 8,946 passed, 0 failed, 135 skipped. Not tried by hand there: a carve, and a hashed diff with fetch_limit.

**Known fault, found after it: `cdexp gcp open` starts the reader VM with the evidence attached** (reported by cdexp's session; so of every earlier cdexp too). Evidence made from the same public image as the reader could start in place of the reader's own system. It is the likely cause of a failed test on Google Cloud, not a shown one.
The evidence is attached read-only and is not changed, but a system made to do so could run on the reader, with the reader's token, in the project's network. AWS and Azure are not affected. Until a pair with cdexp 8fe761ed and 5ee9e0a0 (a running reader proves its key again before it gets another disk; readers started by this build or an earlier one are refused): no `cdexp gcp open` of a snapshot whose system is not trusted. mcp-stable-20261226c is that pair.

**Known fault, found after it: clock-changes' counts can be too high.** This is so of every pair with a cdexp from stable-20261214 on (since cdexp 3927c8b6). `clock_jumps`, `large_jumps` and cdexp_flagged's `clock_large_jumps` count a logged set-back again for each place where a log's own records step back at it: 4 were given as 12.
The rows themselves (cdexp_job_results) are right: a row whose source begins "the log's own records step back, as a logged change set back" is the change it names, not another. Fixed in 911377c.

### mcp-stable-20261226: ac7cbdb (named 2026-12-26, tag object 23f58fbe)

cdexp: `stable-20261226` (b6c07863, tag object b1ea2573).

Since mcp-stable-20261225b (each with its reasons and tests in docs/history.md):
- **The fixes for the security review of this server** (docs/history.md names each finding). Among them: secret URLs are hidden also where a message cuts them; an export root's log is made private; each server's job numbers are kept in a record so that no two share one; no pattern is sent to a cdexp that cannot stop it.
- **A hashed diff with a remote side always asks for a confirm_cost.** The figure it shows, a sum of sizes or a finished hash_estimate, is a forecast: nothing holds the run to it.
- A diff ends unread (`index_changed`) where an index was built again just before it.
- Archives whose list of files is encrypted say what to unlock.

**Before the update of cdexp: close open Google Cloud readers.** This cdexp refuses readers that an earlier version made, and `gcp open` now needs the permission compute.instances.getGuestAttributes (from cdexp's session).

**Carving is off in this pair** unless the examiner sets `CDEXP_MCP_CARVE=1`.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, a clean worktree at ac7cbdb, cdexp pinned at b6c07863, five parts at once, each its own `--basetemp`) | 1 | 11,553 passed, 0 failed, 88 skipped (exit 0) | 5 min 59 s (the longest part) |
| Windows 11 x64 (an Azure VM, build 26200, not an administrator, Python 3.13.14; five parts) | 1 | 11,518 passed, 0 failed, 123 skipped (each part exit 0; the skips are links without Developer Mode, and POSIX, Linux and macOS checks) | 9 min 57 s |
| Windows 11 ARM64 (RTX) | 2 | 11,547 passed, 0 failed, 94 skipped (exit 0; both trees clean after) | 21 min 42 s |
| Linux ARM64 (ZGX) | 2 | 11,546 passed, 0 failed, 95 skipped (exit 0; Windows-only and macOS-only checks) | 15 min 56 s |

No package changes in either half: cdexp now names urllib3, which its lock already had, as a direct dependency.

Known in this build: a confirmed hashed diff can fetch more than its figure said (pages that the cache does not keep are fetched again). A budget that stops the run is planned in cdexp.

**Known fault, found after it: a carve's manifest can name another case's source.** This is so of every pair with a cdexp from stable-20261215b to stable-20261226 (since cdexp 521cb983). It needs a carve through this server (off unless `CDEXP_MCP_CARVE=1`) or in cdexp's web interface, and a source
without a strong ETag (an http or https URL whose server gives none) that the same cdexp process had opened before, closed since or not. The `notes` of the carved rows then give that source too: its scheme, host and the last part of its path, so a storage account's and a disk file's name, never a token or a password.
The files, hashes and offsets are right, and an ordinary export is not affected. Before a carve's manifest from these builds is handed on, look in its `notes` column for "source http" with a host that is not the carved disk's.

Deployed on this Mac (by 03:25 PST): both tags good; no Google Cloud reader among the saved sources; this session's own server stopped, others on this Mac change at their next start; both trees clean after; doctor exit 0 (23 ok, 2 missing, 0 warnings);
server_info gave cdexp b6c07863 (dirty false) and mcp_server {tag mcp-stable-20261226, commit ac7cbdb, dirty false}, carving off, no export root. To go back: mcp-stable-20261225b with stable-20261225b.
Windows 11 x64 (the laptop, reported the same night): both tags good; no saved disks there, so no reader to close; reinstalled from the lock files; both trees clean; doctor exit 0 (23 ok, 2 missing, 0 warnings); server_info gave the same
pair, dirty false; one export through the server gave the expected hash.
Linux ARM64 (ZGX, reported the same night): both tags good; no saved disks there; urllib3 2.8.0 as before; doctor 25 ok, 0 missing, 0 warnings; server_info gave the same pair, dirty false; an export verified, 2 of 2, folders 0700 and files 0600.
Windows 11 ARM64 (RTX, reported the same night): both tags good; no Google Cloud reader there; doctor exit 0 (21 ok, 2 missing, 0 warnings, 3 not on this platform); server_info gave the same pair, dirty false; an index built again with as many
names as before, and an export verified with the same hash as under the earlier pairs.
The outside reviewer has closed all 28 findings of its review of this server on this pair (reported by cdexp's session, 2026-12-26).

### mcp-stable-20261225b: e2b0426 (named 2026-12-25, tag object debfc204)

cdexp: `stable-20261225b` (e9a1adac, tag object 493e6dcf).

Since mcp-stable-20261225 (each with its reasons and tests in docs/history.md):
- **The bytes, hash, type and matches of a file whose own records are damaged say so**, and a Btrfs file read from a sound second copy is told apart from one whose contents fail their checksum, or could not be checked. For a file over
  16 MiB, damage found after the first 16 MiB is asked for after the download.
- cdexp_find gives hundreds of found files by name on one page (rows_as "names").
- A subkey's long registry value is cut before it fills the page, so that the other values are shown.
- ext-deleted says what an inode's earlier files can be.
- A file on a floppy image's sectors that were read with a data error says so.
- A raw search's matches are placed in the files that mft-search found, or in the record that they lie in.
- A search says first that it left files before their end by an error nobody expected.
- cdexp_disk_info offers check-volume on XFS version 5, with what its checksums do not show.
- Folders read in part are told from those not read.
**Carving is off in this pair** unless the examiner sets `CDEXP_MCP_CARVE=1`.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, a clean worktree at e2b0426, cdexp pinned at e9a1adac, the test files in five parts at once, each its own `--basetemp`) | 1 | 10,721 passed, 0 failed, 75 skipped (exit 0) | 6 min 9 s (the longest part) |
| Windows 11 x64 (an Azure VM, 25H2 build 26200.10251, not an administrator, Python 3.13.14; five parts) | 1 | 10,699 passed, 0 failed, 97 skipped (each part exit 0; the same skips as the pair before) | 8 min 14 s |
| Windows 11 ARM64 (RTX) | 2 | 10,728 passed, 0 failed, 68 skipped (exit 0; both trees clean after) | 19 min 35 s |
| Linux ARM64 (ZGX) | 2 | 10,713 passed, 0 failed, 83 skipped (Windows-only and macOS-only checks) | 14 min 12 s |

No change of pyproject.toml or uv.lock in either half since the pair before.

Known in this build, fixed after it: where the question about a large file's later damage fails, nothing is said of it (`later_damage_unknown` since 7bff30b). More is in cdexp's own record of stable-20261225b.

Deployed on this Mac (by 08:41 PST): both tags good; no dependency change in either half; this session's own server stopped, others on this Mac change at their next start; both trees clean after; doctor exit 0 (23 ok, 2 missing, 0 warnings);
server_info gave cdexp e9a1adac (dirty false) and mcp_server {tag mcp-stable-20261225b, commit e2b0426, dirty false}, carving off, no export root. To go back: mcp-stable-20261225 with stable-20261225.
Windows 11 x64 (the laptop, reported the same morning): both tags good; no dependency change, reinstalled from the lock files; both trees clean; doctor exit 0 (23 ok, 2 missing: aws, OpenZFS; 0 warnings); server_info gave the same
pair, dirty false; an export by a separate server process of the same install gave the expected hash (the registered server has no export root).
Windows 11 ARM64 (RTX, 10:12 PST): both tags good; cdexp's own ci.py passed there first (8,462 passed, 0 failed, 125 skipped); doctor 21 ok, 2 missing, 0 warnings, 3 not on this platform; server_info gave the same pair, dirty false; a volume
indexed again and a file exported and verified, with the same hash as under the earlier pairs.
Linux ARM64 (ZGX, reported 2026-12-25): both tags good; no lock or pyproject change; doctor 25 ok, 0 missing, 0 warnings; server_info gave the same pair, dirty false; an export verified, 2 of 2, folders 0700 and files 0600. cdexp's own whole run
there has 935 of 936 in its sweep, so its session asked the owner before deploying, who said yes.
On real Btrfs volumes with two copies (mkfs.btrfs, xxhash, one 6 MiB file, one byte changed), cdexp_hash_files on the deployed server gave: first copy changed, the right hash and second_copy_read; second copy changed, the right hash and no mark;
both changed, another hash and damage_passed; neither, the right hash and no mark.

### mcp-stable-20261225: 9f15b3e (named 2026-12-25, tag object 39456727)

cdexp: `stable-20261225` (de977f96, tag object 17321780).

Since mcp-stable-20261224d (each with its reasons and tests in docs/history.md):
- **Kind mft-search**: the NTFS file records found anywhere on a volume, for one whose $MFT is lost. cdexp_disk_info gives the call for a volume that does not open.
- cdexp_disk_info says whether an image records what its acquisition could not read.
- A diff's results can be read and saved as CSV; a job with no CSV names the call that reads its result whole.
- A job whose source did not answer says what failed and that it is tried again; a cancel says that it was heard, and ends the job soon.
- What a hash of a deleted file's free blocks shows, and what it does not (xfs-log, xfs-deleted, ext-deleted). cdexp gives none where the blocks say that they are another file's.
- cdexp_search_bytes with count_only and recovered places the first matches; cdexp_find counts by folder at a chosen depth.
- Fixes from round r1227: a where that hides rows by one of a row's joined values gives the call that keeps them; one check of a report's times is offered before many reruns; true or false tested on a column of words says so;
  an offered analysis says where it was run on the other view of the volume; package lists are cut between packages.
**Carving is off in this pair** unless the examiner sets `CDEXP_MCP_CARVE=1`.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, a clean worktree at 9f15b3e, cdexp pinned at de977f96, the test files in five parts at once, each its own `--basetemp`) | 1 | 10,591 passed, 0 failed, 75 skipped (exit 0) | 4 min 53 s (the longest part) |
| Windows 11 x64 (an Azure VM, 25H2 build 26200.10251, not an administrator, Python 3.13.14; five parts) | 1 | 10,569 passed, 0 failed, 97 skipped (each part exit 0) | 8 min 15 s |
| Linux ARM64 (ZGX; the whole suite) | 2 | 10,583 passed, 0 failed, 83 skipped | 14 min 29 s |
| Windows 11 ARM64 (RTX; the whole suite, the four live tests included) | 2 | 10,598 passed, 0 failed, 68 skipped (exit 0) | 19 min 3 s |

The skips on Windows x64 went from 101 to 97: the four live tests behind a changed cdexp now start there, and pass.

No change of pyproject.toml or uv.lock in either half since the pair before.
On macOS the same commit also passed with cdexp 46a4f212: 10,583 passed, 0 failed, 83 skipped.

Known in this build, fixed after it: the bytes and hash of a file whose own MFT record (NTFS) or tree blocks (Btrfs) are damaged come with no word of it (cdexp_stat's entry_note has it); folders read in part are counted with those not read. More is in cdexp's
own record of stable-20261225.

Deployed on this Mac (by 05:23 PST): both tags good; no dependency change in either half; this session's own server stopped, others on this Mac change at their next start; both trees clean after; doctor exit 0 (23 ok, 2 missing, 0 warnings);
server_info gave cdexp de977f96 (dirty false) and mcp_server {tag mcp-stable-20261225, commit 9f15b3e, dirty false}, carving off, no export root. To go back: mcp-stable-20261224d with stable-20261224d.
Windows 11 x64 (the laptop, reported the same morning): both tags good; no dependency change, reinstalled from the lock files; both trees clean; doctor exit 0 (23 ok, 2 missing: aws, OpenZFS; 0 warnings); server_info gave the same
pair, dirty false; an export by a separate server process of the same install gave the expected hash (the registered server has no export root).
Linux ARM64 (ZGX, the same morning): both tags good; no lock change; doctor 25 ok, 0 missing, 0 warnings; server_info gave the same pair, dirty false, carving off, export root set; an export verified, 2 of 2, with the hashes known
for that image. cdexp's own whole ci.py passed there at de977f96 (8,356 passed, 0 failed).
Windows 11 ARM64 (RTX, 07:48 PST the same morning): both tags good; doctor 21 ok, 2 missing, 0 warnings, 3 not on this platform; server_info gave the same pair, dirty false, carving off, export root set (missing readers: lzfse,
indexed_gzip); an export verified, with the hash that the earlier pairs gave. cdexp's own whole ci.py passed there at de977f96 (8,350 passed, 0 failed, 125 skipped). To go back: the 20261224d pair.

### mcp-stable-20261224d: e8ade9f (named 2026-12-24, tag object f0749224)

cdexp: `stable-20261224d` (46a4f212, tag object 911b47f4).

Since mcp-stable-20261224c (each with its reasons and tests in docs/history.md):
- **A file partly on sectors that the image's acquisition could not read says so** (never_read), beside its bytes, hash, type and search matches; a diff calls such a file undetermined. The help names what cannot be marked.
- An index build that cdexp did not use keeps what is known of the one in use.
- A deleted NTFS file whose clusters another deleted file names says that they can be the other's.
- Each carved file is hashed again and logged, where carving is on.
- cdexp_search_bytes with count_only and owners names the files of the first matches.
- exif refused over one user's folder offers that user's picture folders.
- Mail with no `date` says where its time is; a filter for no linked_logon says what it left out; a match with a job of 0 rows is not offered.
**Carving is off in this pair** unless the examiner sets `CDEXP_MCP_CARVE=1`.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, a clean worktree at e8ade9f, cdexp pinned at 46a4f212, the test files in five parts at once, each its own `--basetemp`) | 1 | 10,476 passed, 0 failed, 75 skipped (exit 0) | 6 min 47 s (the longest part) |
| Windows 11 x64 (an Azure VM, 25H2 build 26200.10251, not an administrator, Python 3.13.14; five parts) | 1 | 10,450 passed, 0 failed, 101 skipped (each part exit 0) | 7 min 52 s |
| Windows 11 ARM64 (RTX; the whole suite) | 2 | 10,479 passed, 0 failed, 72 skipped (exit 0) | 17 min 37 s |
| Linux ARM64 (ZGX; the whole suite) | 2 | 10,468 passed, 0 failed, 83 skipped | 13 min 45 s |

Known in this build: tests/test_r1110.py::test_clearing_the_index_job_marks_its_prefetch_warning can fail where tests/test_carve.py ran earlier in the same process. The fault is in the tests (fixed in 6bc00f4), not in the server.
Four live tests skip on Windows, since the wrapper they start is a shell script. For users: NTFS volumes with deleted files are indexed again at their first use, and hashset and bookmarks give no hash for a file on sectors nobody
read; a remote image in many parts keeps up to 256 MiB in memory for each part (cdexp has it fixed for its next build).

Deployed on this Mac (21:29 PST): both tags good; no change of pyproject.toml or uv.lock; this session's own server stopped, others on this Mac change at their next start; both trees clean after; doctor exit 0
(23 ok, 2 missing, 0 warnings); server_info gave cdexp 46a4f212 (dirty false) and mcp_server {tag mcp-stable-20261224d, commit e8ade9f, dirty false}, carving off, no export root. To go back: mcp-stable-20261224c with
stable-20261224c.
Windows 11 x64 (the laptop, the same evening): both tags good; no lock change; both trees clean; doctor exit 0 (23 ok, 2 missing: aws, OpenZFS; 0 warnings); server_info gave the same pair, dirty false, carving off, no
export root; an export with a settings folder of its own gave the same hash as with 20261224c.
Linux ARM64 (ZGX, the same evening): both tags good; doctor 25 ok, 0 missing, 0 warnings; server_info gave the same pair, dirty false, carving off, export root set; an export verified, 2 of 2, with the hashes known for
that image. The test named above as known did not fail there. cdexp's own whole ci.py passed there at 46a4f212.
Windows 11 ARM64 (RTX, 23:37 PST): both tags good; doctor 21 ok, 2 missing, 0 warnings, 3 not on this platform; server_info gave the same pair, dirty false, carving off, export root set, missing readers lzfse and
indexed_gzip; an export verified, with the same hash as with the earlier pairs. The test named above did not fail there. cdexp's own suite there: 8,237 passed, 0 failed, 118 skipped; its Python 3.11 and 3.12 steps passed at a
second try, after pypi.org could not be resolved. All four machines have this pair.

### mcp-stable-20261224c: c0a401a (named 2026-12-24, tag object 51b9837d)

cdexp: `stable-20261224c` (c7f5d05e, tag object 5eacef18).

Since mcp-stable-20261224b (each with its reasons and tests in docs/history.md):
- **What the disk's source did not give is said first** (cdexp's source_failures): on a job's status, on every results page, in cdexp_flagged and in an export's end record. A run that was stopped early
  covers no other run.
- **cdexp_export_results** saves a finished analysis's whole result as CSV under the export root (the owner's decision of 2026-12-24), and a long result's first page names it.
- The advice to build an index again says when to stop, and is not given for folders that are damaged on the disk, where cdexp says that they are.
- cdexp_export says which of its copies are only zeros; a search that finds nothing in a file of only zeros says so.
- A FAT file read through the volume's second FAT says so.
- The provenance logs say how a carve ended.
- An image on a Windows share or a mapped drive is read over a network, and is treated so.
**Carving is off in this pair** unless the examiner sets `CDEXP_MCP_CARVE=1`.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, a clean worktree at c0a401a, cdexp pinned at c7f5d05e, the test files in five parts at once, each its own `--basetemp`) | 1 | 10,345 passed, 0 failed, 75 skipped (exit 0) | 7 min 3 s (the longest part) |
| Windows 11 x64 (an Azure VM, 25H2 build 26200.10251, not an administrator, Python 3.13.14; five parts at once) | 1 | 10,323 passed, 0 failed, 97 skipped (each part exit 0) | 7 min 49 s |
| Windows 11 ARM64 (RTX; one process; both trees clean after) | 2 | 10,352 passed, 0 failed, 68 skipped, exit 0 | 17 min 40 s |
| Linux ARM64 (ZGX; one process) | 2 | 10,337 passed, 0 failed, 83 skipped, exit 0 | 13 min 14 s |

Rows compared before pairing (2108a855 against 84c9ce86, command lines on six cases: Windows, Linux, USB and optical media): 86 commands, every one identical. Between 84c9ce86 and c7f5d05e only the error
number of a failed read on Windows changed in cdexp itself. No macOS volume, FAT volume or failing source was in the comparison.

A source that stops answering, with cdexp's real waits (ZGX, Linux ARM64, this pair): a grep kept the rows from before and led with source_failures in all four runs. Known in this pair, wrong in words only: the notes
say an outage is waited out for about 4 minutes, and it took 8.5 (answers of 503) and 22.7 (no answer at all); a cancel meanwhile took 97 and 424 s and the job ended done.

Deployed on this Mac (16:54 PST): both tags good; no change of pyproject.toml or uv.lock; this session's own server stopped, others on this Mac still ran the old pair and change at their next start; both trees clean
after; doctor exit 0 (23 ok, 2 missing, 0 warnings); server_info gave cdexp c7f5d05e (dirty false) and mcp_server {tag mcp-stable-20261224c, commit c0a401a, dirty false}, carving off, no export root. To go back:
mcp-stable-20261224b with stable-20261224b.
Windows 11 x64 (the laptop, about 17:00 PST): both tags good; no lock change; both trees clean; doctor exit 0 (23 ok, 2 missing, 0 warnings); server_info gave the same pair, dirty false; the ext4 fixture's /etc/passwd
exported with the same hash as before. cdexp_export_results was offered and not called there.
Linux ARM64 (ZGX, same day): both tags good; no lock change; doctor 25 ok, 0 missing; server_info gave the same pair, dirty false; an export verified, 2 of 2, its folders 0700 and files 0600. `pcap` and the macOS
`persistence` with `--format csv`, which failed in stable-20261224b, end with 0 there and have as many rows as their JSON. cdexp's own whole ci.py ran there at 84c9ce86, and three test files at c7f5d05e.
Windows 11 ARM64 (RTX, 18:35 PST): both tags and hashes good, checked before anything was stopped; doctor 21 ok, 2 missing (aws, OpenZFS), 0 warnings; server_info gave the same pair, dirty false, carving off,
export root set; a volume indexed again gave 1,443 names, and an export verified, 1 of 1, with the same hash as in every earlier deployment. cdexp's own whole run there at c7f5d05e: 7,964 passed, 0 failed, 106 skipped.

### mcp-stable-20261224b: 7018831 (named 2026-12-24, tag object 8bf8aa82)

cdexp: `stable-20261224b` (2108a855, tag object c9a112df).

Since mcp-stable-20261224 (each with its reasons and tests in docs/history.md):
- **A raw range that is only zeros says so** where it is hashed or exported, in the provenance log too, and xfs-log and xfs-deleted jobs count such rows.
- An analysis that ended in an error says first that reads of its source failed.
- cdexp_search_files says which clock logs use, where a time matched in no file.
- The replayed view of a file system opened by its place (at:OFFSET) is offered too.
- An entry under a folder whose own MFT record is damaged says what its path is; a FAT or exFAT folder read in part is not said to be empty.
- macOS: a match process's memory counts at its peak, not only as it is looked at.
**Carving is off in this pair** unless the examiner sets `CDEXP_MCP_CARVE=1`.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, a clean worktree at 7018831, cdexp pinned at 2108a855, the test files in five parts at once, each its own `--basetemp`) | 1 | 10,196 passed, 0 failed, 75 skipped (exit 0) | 6 min 17 s (the longest part) |
| Windows 11 x64 (ASUS's Azure VM, Windows 11 Enterprise 25H2 build 26200.10251, a standard user, CPython 3.13.14; both trees clean before and after; five parts at once) | 1 | 10,176 passed, 0 failed, 95 skipped, exit 0 | 8 min 19 s |
| Windows 11 ARM64 (RTX; one process; both trees clean after) | 2 | 10,205 passed, 0 failed, 66 skipped, exit 0 | 17 min 43 s |
| Linux ARM64 (ZGX; one process) | 2 | 10,188 passed, 0 failed, 83 skipped | 12 min 32 s |

Not verified: on Windows x64, 14 tests that run a POSIX shell script and 12 of symbolic links did not run.

Rows compared before pairing (4c15fc47 against 2108a855, command lines on two cases, a Linux web server on LVM and a Windows 10 desktop): 27 commands, every one identical.

Deployed on this Mac (10:06 PST): both tags good; both lock files unchanged; this session's own server stopped, others on this Mac still ran the old pair and
change at their next start; both trees clean after; doctor exit 0 (23 ok, 2 missing, 0 warnings); server_info gave cdexp 2108a855 (dirty false) and
mcp_server {tag mcp-stable-20261224b, commit 7018831, dirty false}, carving off, no export root. To go back: mcp-stable-20261224 with stable-20261224.
Windows 11 x64 (the laptop, same day): both tags good; both lock files unchanged; its session's server, the only one, stopped first; both trees clean;
doctor exit 0 (23 ok, 2 missing, 0 warnings); server_info gave the same pair, dirty false; an export of an ext4 fixture's /etc/passwd verified, 1 of 1.
Linux ARM64 (ZGX, same day): both tags good; no lock change; doctor 25 ok, 0 missing; the server restarted by its path; server_info gave the same pair,
dirty false; an export of the ext4 fixture's /etc verified, 2 of 2, its folders 0700 and files 0600.
Windows 11 ARM64 (RTX, 11:05 PST): both tags good, checked first; both trees clean; doctor 20 ok, 2 missing; server_info gave the same pair, dirty false, carving off;
a volume indexed again (1,443 names), and an export of its /$AttrDef verified, 1 of 1.

### mcp-stable-20261224: aad2d21 (named 2026-12-24, tag object 3513c331)

cdexp: `stable-20261224` (4c15fc47, tag object 793ef5f9).

Since mcp-stable-20261223b (each with its reasons and tests in docs/history.md):
- **The known gap of the pair below is closed:** an ext3, ext4 or XFS volume whose journal was not replayed is said first wherever its files are
  listed, and leads cdexp_flagged. For ext3 and ext4 cdexp also gives such a volume with its journal replayed in memory (LABEL@replayed); this
  server points to it, and says of everything read from it that it is computed, not what lies on the disk. XFS has the warning, not the view, in this pair.
- **Recovered files that read as only zeros are told** in every kind that recovers files, and by cdexp_hash_files; cdexp_match_hashes no longer
  counts files of zeros, or empty ones, as one file on two media.
- **An export says which copies are not whole files, and why** (not_whole), in the result and in the provenance log.
- A file its archive ends inside is read again where the connection's reset took its bytes; a volume's index problems are given;
  browser-history has search_urls and times_seen; a ZIP over a disk's start is no longer said to be near its end.
**Carving is off in this pair** unless the examiner sets `CDEXP_MCP_CARVE=1`.
No index is built again (schema 22, as before), and neither lock changed.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, a clean worktree at aad2d21, cdexp pinned at 4c15fc47, the test files in five parts at once, each its own `--basetemp`) | 1 | 10,157 passed, 0 failed, 78 skipped (exit 0) | 5 min 24 s (the longest part) |
| Windows 11 x64 (ASUS's Azure VM, Windows 11 Enterprise 25H2 build 26200.10251, a standard user, CPython 3.13.14; both trees clean before and after; five parts at once) | 1 | 10,139 passed, 0 failed, 96 skipped, exit 0 | 7 min 28 s |
| Windows 11 ARM64 (RTX; one process, on a machine that other programs kept busy; both trees clean after) | 2 | 10,168 passed, 0 failed, 67 skipped, exit 0 | 24 min 19 s |
| Linux ARM64 (ZGX) | 2 | 10,151 passed, 0 failed, 84 skipped, exit 0 | 12 min 2 s |

Not verified: three tests need a newer cdexp (an XFS replayed view, a ZIP at each end of a disk). On Windows x64, 14 tests that run a POSIX shell script and
12 of symbolic links did not run.

Rows compared before pairing (a5077c8c against 4c15fc47, command lines on two cases of round r1225-1, a Windows 10 desktop and a Linux web
server): of 25, 18 gave the same rows (journal 326,026 and timeline 537,630 among them), and the rest differ as intended:
- Linux: info lists the replayed view; text-logs' year_from gives a boot time to the second (40,148 rows, no other field); ext-journal's
  changes have each inode's generation; 8 of 15,835 ext-deleted rows lost a sha256 that was not the file's own, their size being 0 and
  their blocks other files' now or since.
- Windows: usb has a note on a user's hive whose last write did not finish; recycle-bin has a new field, empty here; browser-history gives a
  search's visits as one row (69 rows became 32, times_seen adding up to 69, no search and no time lost, all other rows the same).

Deployed: macOS (this Mac, on this session's judgment under the owner's 2026-12-19 instruction): both tags good against this repository's
release/allowed_signers (objects 3513c331 and 793ef5f9); cdexp-stable at 4c15fc47 (`pip install --no-deps -e .`, `pip check` clean), mcp-stable
at aad2d21 (`uv sync --frozen`), both checkouts clean; `cdexp doctor` exit 0 (23 ok, 2 missing, 0 warnings); `claude mcp get` Connected;
server_info cdexp 4c15fc47 (dirty false) and mcp_server {tag mcp-stable-20261224, commit aad2d21, dirty false}, carving off;
cdexp_list_disks answered. No export check: no export root is set here. Only this session's own server was stopped (by pid). Six servers of
other sessions keep the older server code until each reconnects. Rollback: mcp-stable-20261223b with stable-20261223c.

Deployed: Windows 11 x64 (the laptop, Windows 11 Pro, reported by its session): both tags good (objects 3513c331 and 793ef5f9); both locks
unchanged, both checkouts clean; the old server's processes stopped first; doctor exit 0 (23 ok, 2 missing: aws and OpenZFS, 0 warnings); 49
tools; server_info cdexp 4c15fc47 (dirty false) and mcp_server {tag mcp-stable-20261224, commit aad2d21, dirty false}; an export of the ext4
fixture's /etc/passwd, 1 of 1 verified, its SHA-256 as in earlier deploys. Rollback: mcp-stable-20261223b with stable-20261223c.

Deployed: Linux ARM64 (ZGX, reported by its session): tag verified with the release key; locks unchanged; doctor 25 ok; server_info gives both
commits and the tag, neither dirty; an index and an export of the ext4 fixture, 2 of 2 verified, SHA-256 and SHA-384 as before, folders 0700 and
files 0600. The replayed view was tried through the server on cdexp's kernel-ext4-cut image, and is told as it should be. Rollback:
mcp-stable-20261223b with stable-20261223c.

Deployed: Windows 11 ARM64 (RTX, reported by its session, after the owner's yes there): both tags good, checked before anything was stopped; `uv sync
--frozen` 40 packages, both working trees clean; doctor 20 ok, 2 missing (aws and OpenZFS); server_info cdexp 4c15fc47 (dirty false) and mcp_server {tag
mcp-stable-20261224, commit aad2d21, dirty false}, carving off; an existing index reused; an export of /$AttrDef, 1 of 1 verified, its SHA-256 as on every
earlier deploy. cdexp's own tier 2 at its tag had 2 failures there,
both shown by its session to be the tests' own (Windows' path limit; both pass from a short folder). Rollback: mcp-stable-20261223b with stable-20261223c.

### mcp-stable-20261223b: 69edfc6 (named 2026-12-23, tag object 3fe1e73b)

cdexp: `stable-20261223c` (a5077c8c, tag object 1591b684).

Since mcp-stable-20261223 (each with its reasons and tests in docs/history.md):
- **Both faults found on Windows ARM64 in the pair below are fixed:** after cdexp crashes, lost jobs are named (lost_jobs) instead of
  an empty list; after this server restarts, an old job ID names no job of the next one. stop() also ends a cdexp behind a wrapper script.
- **What could not be read is said, never counted as nothing:** folders unread (accounts, system, network, usb, timezone, triage), a
  finished job of 0 rows whose source failed, check-disk's unreadable places, files their archive ends inside (reads, searches, hashes
  and exports), links whose target could not be read, damaged and incomplete images.
- **A hash that is not the file's is told as such:** ext-deleted's overwritten and only-zeros rows, in cdexp_match_hashes too.
- Page and filter faults: counts are of the rows shown; where's tests on times, accents, quotes and hash-like texts; regexes cut short
  are counted; registry values and case notes longer than a page come in parts.
- Exports on Windows: long paths, a component that cannot be examined refused, a synced folder seen by any of its names.
- New from cdexp: kind systemd-journal; evtx's ranges; check-image's sample, seed and resume; clock_corrected on six more kinds and on
  cdexp_usb, cdexp_accounts, cdexp_network and cdexp_system; diff's hash_estimate; browser-history's no_ad_hosts; APFS and ZFS volumes at
  an offset.
**Carving is off in this pair** unless the examiner sets `CDEXP_MCP_CARVE=1`.

**Answers from the pair below that may have been wrong** (cdexp's faults, corrected in stable-20261223c; run the analysis again where one matters):
- usb, and usb_volume in lnk and jumplists: sticks sharing a serial not told apart; the examined disk's own volume paired with a USB device.
- jumplists of Windows 11 (DestList 6): last access, position, pin and count missing or of other data.
- lnk: a target only in the environment block came out empty; explorer: lists said to be empty, or values missing from them.
- lnk, jumplists, shellbags, explorer: short folder names; names inside ZIPs unknown; non-ASCII ANSI names garbled. Tor Browser's rows said Firefox.
- clock changes: "about N s fast" for a session with no logged correction, wrong in all four cases cdexp checked on one Windows 10 image.
- ext-deleted: a "recoverable" row's contents and hash could be another file's, or zeros, with nothing said; modified times.
- check-disk: a place that could not be read was not told apart from an empty one.
Indexes are built again once with this cdexp (index schema 22).

**Known gap (cdexp's session, 2026-12-23; in this pair and those before it):** an XFS or ext4 volume that was not unmounted cleanly is listed
as it lies, its journal not replayed, and can lack most of its files (on 65 of cdexp's 100 test XFS volumes, at least 9 in 10 entries). The
listing does not say so. Do not report a file as absent from such a volume on the listing alone. To see it with this pair:
- ext3 and ext4: cdexp_volume_info has the note "the journal needs recovery", and needs_recovery in features_incompat. Do not go by
  clean_unmount or state, which said "yes" and "clean" on such a volume.
- XFS: cdexp_volume_info says nothing. Run kind xfs-log: a state "committed; in the active log: replayed on the next mount" means not unmounted
  cleanly. No such row is weaker evidence, as xfs-log lists only inodes, directory blocks and free intents.
What an examiner can do: keep the image as it is, let Linux mount a second copy, which replays the journal, and examine both, as each can list
files the other does not. A coming cdexp names such volumes (features journal-not-replayed and index-problems).

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, a clean worktree at 69edfc6, cdexp pinned at a5077c8c, the test files in five parts at once, each its own `--basetemp`) | 1 | 10,077 passed, 0 failed, 75 skipped (exit 0) | 6 min 36 s (the longest part) |
| Windows 11 x64 (ASUS's Azure VM, Windows 11 Enterprise 25H2 build 26200.10251, a standard user, CPython 3.13.14; both trees clean before and after; a new basetemp) | 1 | 10,046 passed, 0 failed, 106 skipped (all Windows by design), exit 0 | 17 min 8 s |
| Windows 11 ARM64 (RTX) | 2 | 10,049 passed, 0 failed, 103 skipped | 28 min |
| Linux ARM64 (ZGX; inside a 16 GB memory limit) | 2 | 10,071 passed, 0 failed, 81 skipped (all for another platform) | 12 min |

Rows compared before pairing (cdexp 29c45212, tested here at 887b85f, against a5077c8c, on one Windows 10 case of round r1225-1): 18 command
lines, the row counts equal in all; 15 with identical rows (journal 326,026 and timeline 537,630 among them). The differences are named in cdexp's
CHANGELOG: launched's note on a first run later than the last (30 of 408 rows), a folder inside a zip named in shellbags (1 of 54), and new
fields in usb and explorer. The round's other five cases were compared with a5077c8c's predecessor 7b51b379, as was this one's evtx.

An earlier candidate, 5e3238b, had one failure on both Windows machines: a test expected POSIX's words for a missing file, where the server's
answer was right. This build is that commit with the test corrected.

Deployed: macOS (this Mac, on this session's judgment under the owner's 2026-12-19 instruction): both tags good against this repository's
release/allowed_signers (objects 3fe1e73b and 1591b684); cdexp-stable at a5077c8c (`pip install --no-deps -e .`, `pip check` clean; neither
lock changed since the pair below); mcp-stable at 69edfc6 (`uv sync --frozen`), both checkouts clean; `cdexp doctor` exit 0 (23 ok, 2 missing,
0 warnings); `claude mcp get` Connected; server_info cdexp a5077c8c (dirty false) and mcp_server {tag mcp-stable-20261223b, commit 69edfc6,
dirty false}, carving off; cdexp_list_disks answered. No export check: no export root is set here. Only this session's own server was stopped
(by pid). Six servers of other sessions keep the older server code until each reconnects. Rollback: mcp-stable-20261223 with stable-20261223b.

Deployed: Windows 11 x64 (the laptop, reported by its session): both tags good against its own signers file (objects 3fe1e73b and 1591b684);
both locks unchanged; cdexp-stable reinstalled from its lock with hashes; doctor exit 0 (23 ok, 2 missing: aws and OpenZFS, 0 warnings);
`claude mcp get` Connected, 49 tools; server_info cdexp a5077c8c (dirty false) and mcp_server {tag mcp-stable-20261223b, commit 69edfc6,
dirty false}; an export of an ext4 fixture's /etc/passwd, 1 verified, 0 errors, its SHA-256 as in earlier deploys. Its server came back at the
next tool call, with no /mcp. Rollback: mcp-stable-20261223 with stable-20261223b.

Deployed: Linux ARM64 (ZGX, reported by its session): tag verified with the release key; server_info gives both commits, neither dirty; an index
and an export of the ext4 fixture, 2 of 2 verified, SHA-256 and SHA-384 as before, folders 0700 and files 0600; the registration unchanged.
Rollback: mcp-stable-20261223 with stable-20261223b.

Deployed: Windows 11 ARM64 (RTX, reported by its session): both tags' signatures and object IDs checked; server_info gives both commits, the tag,
and dirty false; an index built, and one file exported and verified with the expected SHA-256. Rollback: mcp-stable-20261223 with
stable-20261223b. All four machines have this pair.

### mcp-stable-20261223: c002e50 (named 2026-12-23, tag object 9614c91f)

cdexp: `stable-20261223b` (e5db1399, tag object a2431845). It closes all three known gaps of the pair below: the examiner's zone passed over on
Windows, journal `under` leaving out files deleted by way of /$Extend/$Deleted, and sqlite rows under the wrong table. No
pair was named for cdexp's stable-20261223 (98790e39): it still had the sqlite fault, and Windows x64 had not run it.
Since mcp-stable-20261222e also, from evaluation round r1225: launched offered from cdexp_system on Windows
(021d438); logon_type by number (8993294); distinct with numbers_alike (8fc590a); packages run on a Linux root (1fe9de5);
clock_corrected calls (54aa48c), on journal and lnk too (eb00490); volume labels in errors (405f896); a journal's wipe_renames
counted first and flagged (c24f0c1); a signature search for the largest unidentified piece (242ea21), MP4 and HEIC counted
(c43167e); path_before_delete beside a journal's path (160d9d7); a page a few rows short says so first (d2697e7).
From cdexp's own changes: a linked path among several named (eb00490); time_estimated (820d170); browser-history's url_kind
(95a1d39). And **a deleted file's contents can be another file's**: `recovery` says how many of its clusters are in use now, on reads
and hashes (33b0b3e), matches and exports (63ff3c9) and types (49743c3); find, ls and stat say it of a type (c002e50).
**Carving is off in this pair** unless the examiner sets `CDEXP_MCP_CARVE=1`.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, a clean worktree at c002e50, cdexp pinned at e5db1399, its own `--basetemp`) | 1 | 8,357 passed, 0 failed, 39 skipped (exit 0) | 8 min 3 s |
| Windows 11 x64 (ASUS's Azure VM, Windows 11 Enterprise 25H2 build 26200.10251, a standard user; both porcelains clean before and after; a new basetemp; both commits in the report header) | 1 | 8,309 passed, 0 failed, 87 skipped (all Windows by design), exit 0 | 11 min 25 s |
| Windows 11 ARM64 (RTX; both commits checked) | 2 | 8,312 passed, 0 failed, 84 skipped | 15 min 28 s |
| Linux ARM64 (ZGX; both commits checked) | 2 | 8,350 passed, 0 failed, 46 skipped, exit 0 | 8 min 51 s |

Deployed: macOS (this Mac, on this session's judgment under the owner's 2026-12-19 instruction): both tags good against
this repository's release/allowed_signers; cdexp-stable at e5db1399 (`pip install --no-deps -e .`, `pip check` clean; its
pyproject.toml dropped one test dependency, no runtime one); mcp-stable at c002e50 (`uv sync --frozen`), both checkouts clean;
`cdexp doctor` exit 0 (23 ok, 2 missing, 0 warnings); `claude mcp get` Connected; server_info cdexp e5db1399 (dirty false) and
mcp_server {tag mcp-stable-20261223, commit c002e50, dirty false}, carving off. Only this session's own server was stopped
(by pid). Six servers of other sessions keep the older server code until each reconnects. Rollback: mcp-stable-20261222e with
stable-20261222d.

Deployed: Windows 11 x64 (the laptop, reported by its session): both tags good (objects 9614c91f and a2431845); cdexp's
dependencies reinstalled from its lock with hashes; doctor exit 0 (23 ok, 2 missing: aws and OpenZFS, 0 warnings); `claude mcp get`
Connected, 49 tools; server_info cdexp e5db1399 (dirty false) and mcp_server {tag mcp-stable-20261223, commit c002e50, dirty
false}; an export of an ext4 fixture's /etc/passwd, 1 verified, 0 errors, its SHA-256 as in earlier deploys. Rollback:
mcp-stable-20261222e with stable-20261222d.

Deployed: Windows 11 ARM64 (RTX, reported by its session, at 14:40 PST on 2026-12-23): tag good; server_info cdexp e5db1399
(dirty false) and mcp_server {tag mcp-stable-20261223, commit c002e505, dirty false}; doctor 20 ok, 2 missing (aws, OpenZFS),
as before; an export check 1 of 1 verified, SHA-256 as expected. Rollback: mcp-stable-20261222e with stable-20261222d.
An earlier run there, on a heavily loaded laptop, had at least 6 failures and was ended by a crash of the laptop at 92 %, so there
are no tracebacks; all six passed in the quiet run above. Tight time limits under load would explain them, which is not proven.
Two faults found there, in this build too: after cdexp crashes, cdexp_list_jobs and cdexp_flagged answer empty, as if nothing had
been run or found; after the MCP server restarts, an old job ID can name another disk's job, with no warning.

Deployed: Linux ARM64 (ZGX, reported by its session, since 13:32 PST on 2026-12-23): both tags good; requirements.lock and
uv.lock unchanged; doctor 25 ok, 0 missing, 0 warnings; server_info cdexp e5db1399 (dirty false) and mcp_server {tag
mcp-stable-20261223, commit c002e50, dirty false}, carving off; an export check 2 of 2 verified, SHA-256 and SHA-384 as in
earlier deploys, folders 0700 and files 0600. Rollback: mcp-stable-20261222e with stable-20261222d.

Rows compared before pairing (one kept round, r1225-1, ff8e8eb4 against e5db1399): 49 analyses replayed as
they were called, 41 identical, and 13 more command lines (journal, evtx, diff, launched). No row was lost. The differences are cdexp's
own changes: url_kind, res:// hosts, times to 100 ns, ext-deleted's generation, web scripts in a new order, and 981 deletions more
under one Windows 10 profile. Whole-volume listings (find, live and deleted)
of nine volumes, one of them a shadow copy, are identical line for line (271,452 lines on the largest), and hashset over chosen folders,
deleted files included and files over 1 MiB left out, gave 9,556 rows with the same hashes; only its note on some deleted files is reworded.

**Known gaps of this pair's cdexp (e5db1399):**
- `sqlite` misses most deleted rows written before a column was added to their table: few or no deleted rows there do not show that
  there are none (reported by cdexp's session; fixed after it, in f8629521).
- `journal` with `exclude` does not look at path_before_delete, while `under` does: files deleted by way of /$Extend/$Deleted stay in
  whatever folder is excluded (981 of 994 rows in one such call). Read the job's rows twice:
  `where` path_before_delete exists false (the ordinary rows), then not_contains the folder (the others). not_contains
  alone drops every row with no path_before_delete, the ordinary ones (dropped_null counts them). Fixed after it, in 5049fb09.
- An image with no partition table that ends in a ZIP, DOCX, XLSX or JAR (within its last 64 KiB) shows no file system: open the
  volume as `at:0`. `logins` misreads wtmp, btmp and lastlog of 64-bit ARM Linux, with no warning. Both are old faults, found on
  2026-12-23 (cdexp's record).

**Known faults of this pair's server (c002e50), found by reviews on 2026-12-23 and older than this pair; not in any pair yet:**
- `where` compares times as text: a bound without a fraction leaves out events later in its own second (gte), and lets in up to a second
  too many (lt). Give the bound a fraction, or start a second early.
- `where` reads some 8-digit hex values as numbers (digits with one E in them, such as a prefetch hash), so eq and in can match a different one:
  compare the values in the rows given. Versions such as 1.1 and 1.10 count as equal too.
- A path with single backslashes matches nothing in evtx's `data` or another object or list column. Test `data.KEY`, or a part without a backslash.
- An accented name matches only in the Unicode form typed.
- `cdexp_read_file` past the first page of non-English text, or with tail, can return a page in a wrong encoding (utf-16 for UTF-8): give
  encoding, and read on from an offset at a character's start.
- `cdexp_decode_time` with format local ignores a Z or an offset written in the value.
- `cdexp_registry` does not return a value over about 10 KB.
- A symbolic link hashed, typed or searched looks like an empty file (seen on tar volumes).
- Where a Windows folder could not be read when the volume was indexed, accounts, system, network, usb and timezone say none.
- `cdexp_system` can drop its installation's facts when a shadow copy differs by many programs; Linux boots shown can be from the middle.
- A re-run analysis does not replace the earlier unread one in cdexp_flagged. A narrowed ext-deleted run can be offered as if it were whole.
- `diff` with older_first can name its sides the wrong way round when it swaps them: the rows are right, the words `sides` gives are not.

### mcp-stable-20261222e: a009571 (named 2026-12-22, tag object 0ff0e18d)

cdexp: `stable-20261222d` (ff8e8eb41415a353b9c74f4bc98d7b082d236907, tag object bd1bfaeb). **Needed for its page cache fixes:** in every earlier pair, two cdexp
processes on one remote disk with one cache folder could leave zeros in cached pages (since 2026-10-30); on macOS one
process was enough where an inner image was read beside its remote outer disk; and on Windows a single process could damage
a cache's last page (since 2026-10-12). This cdexp reads suspect pages of older caches again; an index or a result already
made from them is not repaired. Every server still running the older pair must be reconnected: an old process can blank
pages again. It happened in practice: 11 kept evaluation runs held blanked pages, with no index, hash or score found
changed (`docs/history.md`).
Since mcp-stable-20261222d also: window_counts (f05ca27); a Mac entry's writer_offsets before its raw utc_offsets
(6174019); first_offsets with count_only (d6273aa, bb622ee); text-logs' address and logins' address_note (8886b47);
launched's uninstall fields left out before programs are cut (e878fda); browser-history's url_accounts (bbe1e5e); a page of
repeated log messages offers the distinct ones (e872835); ext-deleted's deleted_again (2be47e2). uv.lock and pyproject.toml
unchanged. **Carving is off in this pair** unless the examiner sets `CDEXP_MCP_CARVE=1`.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, a clean worktree at a009571, cdexp pinned at ff8e8eb4, its own `--basetemp`) | 1 | 8,165 passed, 0 failed, 39 skipped (exit 0) | 7 min 55 s |
| Windows 11 x64 (x64's Azure VM, Windows 11 Enterprise 25H2 build 26200.10251, a standard user; HEADs unchanged and both porcelains clean before and after; a new basetemp outside any profile; both commits in the report header) | 1 | 8,117 passed, 0 failed, 87 skipped (the same 15 file and reason keys as cf67206's run), exit 0 | 11 min 3 s |
| Windows 11 ARM64 (RTX, the RTX Spark laptop; the whole suite at a009571 with cdexp ff8e8eb4, both trees clean after) | 2 | 8,120 passed, 0 failed, 84 skipped (the same count, files and reasons as cf67206's run), exit 0 | 16 min 10 s |
| Linux ARM64 (ZGX; both commits in the report header) | 2 | 8,158 passed, 0 failed, 46 skipped (cf67206's run: 8,121 and 46; the skips Windows or macOS only), exit 0 | 8 min 21 s |

Deployed: macOS (this Mac, on this session's judgment under the owner's 2026-12-19 instruction): both tags good against
this repository's release/allowed_signers; cdexp-stable at ff8e8eb4 (`pip install --no-deps -e .`, `pip check` clean);
mcp-stable at a009571 (`uv sync --frozen`), both checkouts clean; `cdexp doctor` exit 0 (23 ok, 2 missing, 0 warnings);
`claude mcp get` Connected on the venv's entry point; server_info cdexp ff8e8eb4 (dirty false) and mcp_server {tag
mcp-stable-20261222e, commit a009571, dirty false}, carving off. Only this session's own server was stopped (by pid, before
the swap). Six servers of other sessions (five Claude sessions and one Codex) keep the older server code until each
reconnects. None had a cdexp process running, and the page cache is cdexp's: one of them that starts cdexp now starts it
from cdexp-stable, which is the new build. Rollback: mcp-stable-20261222d with stable-20261222c (without the page cache
fixes).

Deployed: Windows 11 x64 (the laptop, reported by its session): both tags good (objects 0ff0e18d and bd1bfaeb); doctor exit
0 (23 ok, 2 missing: aws and OpenZFS, 0 warnings); `claude mcp get` Connected; server_info cdexp ff8e8eb4 (dirty false) and
mcp_server {tag mcp-stable-20261222e, commit a009571, dirty false}; an export of an ext4 fixture's /etc/passwd done, 1 of 1
file verified, its SHA-256 the same as in earlier deploys. The only server processes there were that session's own six
(matched by executable path and command line, so the base interpreter's children too): all stopped before the swap, and
none of the old build left after it.

Deployed: Windows 11 ARM64 (RTX, reported by its session, since 22:30 PST on 2026-12-22): server_info cdexp ff8e8eb4
(dirty false) and mcp_server {tag mcp-stable-20261222e, commit a009571, dirty false}, the export root set, carving off;
doctor 20 ok, 2 missing (aws and OpenZFS), 0 warnings; an export of `/$AttrDef` done, 1 of 1 file verified, its SHA-256 as
expected. No cdexp gui or MCP server from before the swap was left running: all were that session's own. Rollback:
mcp-stable-20261222d with stable-20261222c.

Deployed: Linux ARM64 (ZGX, reported by its session): both tags good; the lock files and both pyproject.toml files
unchanged; doctor 25 ok; server_info gives both commits, tag mcp-stable-20261222e, dirty false; an export check 2 of 2
verified, the provenance's SHA-384 equal to a fresh hash, folders 0700 and files 0600. The old server and its cdexp gui
exited on SIGTERM, and no cdexp gui of the old build is left. Rollback: mcp-stable-20261222d with stable-20261222c. With
this, the pair is on all four machines.

**Known gaps of this pair's cdexp (ff8e8eb4), found after it was named; mcp-stable-20261223 has the fixes:**
- The examiner's zone can be passed over, on Windows only (reported by cdexp's session from its code; possible, never
  observed): when another cdexp process saves zones.json in the instant a zone is looked up, the zone falls back to the
  volume's own system's, else another volume's, else none, with no warning. Check the zone's basis: "set by the examiner" is
  sound; on a disk with a zone set, a basis naming the system, or a local time with no utc, is the sign. Times stored in UTC
  are not affected. Fixed after 33f115b2.
- On Windows 10 and later, journal with `under` and without `lifecycles` leaves out files deleted by way of
  /$Extend/$Deleted, so a count of deletions under a folder can be too low (every system). With `lifecycles`, or without
  `under`, they are listed. Fixed in 33f115b2.
- `sqlite` can list rows under the wrong table, and leave some out (every system, every cdexp before b63cdeb0): a row went to the
  first table whose columns it fitted. On one Chrome profile 12 of 35 rows carried another table's name. Where the database has another table with the
  same columns, do not name the table from this output: confirm it in an exported copy opened with SQLite.
  Completed in 245a6e8b (the builds between are in no pair: do not use them). google-drive uses the same reader: on the evaluation case checked, its rows were the same.

### mcp-stable-20261222d: cf67206 (named 2026-12-22, tag object 5f546142)

cdexp: `stable-20261222c` (07931d30e651e2f58b8e93fe5676d8669631e59d, tag object 13c97ab9). Mind the names: this pair is
MCP "d" with cdexp "c". It closes the known clock-changes gap of the pair below: records the event log service wrote
late are no longer called a clock step (cdexp 88f2d4a5, 2ea6e90). Since mcp-stable-20261222c also: what each unrecovered
piece of a nonzero-map begins with (b8b255f); the paths a job of 0 rows never read (2ea6e90); clock-changes'
check_times and clock_doubts, and cdexp_decode_text on a job's own row (a8e45e5); text hidden before that piece is
matched, and guest_clock (cf67206; the fault it fixes was in no named build). uv.lock and pyproject.toml unchanged. Not
in it: f05ca27 (window_counts). **Carving is off in this pair** unless the examiner sets `CDEXP_MCP_CARVE=1`.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, a clean worktree at cf67206, cdexp pinned at 07931d30, its own `--basetemp`; the log was lost when the Mac restarted the same day, so the counts are as noted at the time) | 1 | 8,128 passed, 0 failed, 39 skipped (exit 0) | 7 min 49 s |
| Windows 11 x64 (x64's Azure VM, Windows 11 Enterprise 25H2 build 26200.10251, a standard user; both commits in the report header; the output kept by x64) | 1 | 8,080 passed, 0 failed, 87 skipped (the skips of fe18a73's run), exit 0 | 11 min 20 s |
| Linux ARM64 (ZGX; both commits in the report header; cdexp's test checkout) | 2 | 8,121 passed, 0 failed, 46 skipped (the same 46, for the same 13 reasons, as fe18a73's run), exit 0 | 8 min 13 s |
| Windows 11 ARM64 (RTX; cdexp's test checkout, a basetemp outside the profile; both trees clean after the run) | 2 | 8,083 passed, 0 failed, 84 skipped (the same count, files and reasons as fe18a73's run), exit 0; slower than that run (15 min 53 s), begun minutes after a reboot, the cause not checked | 21 min 2 s |

Deployed: macOS (this Mac, on this session's judgment under the owner's 2026-12-19 instruction): both tags good against
this repository's release/allowed_signers; cdexp-stable at 07931d30 (`pip install --no-deps -e .`, `pip check` clean);
mcp-stable at cf67206 (`uv sync --frozen`), both checkouts clean; `cdexp doctor` exit 0 (23 ok, 2 missing, 0 warnings; a
first run, under the load after the restart, warned of slow hashing, and two more did not); `claude mcp get` Connected on
the venv's entry point; server_info cdexp 07931d30 (dirty false) and mcp_server {tag mcp-stable-20261222d, commit cf67206,
dirty false}, carving off. Only this session's own server was stopped (by pid); five servers of other sessions, none with a
cdexp running, keep the older server code until each session restarts or reconnects. Rollback: mcp-stable-20261222c with
stable-20261222b.

Deployed: Windows 11 x64 (the laptop, reported by its session): both tags good (objects 5f546142 and 13c97ab9); doctor exit
0 (23 ok, 2 missing: aws and OpenZFS, 0 warnings); `claude mcp get` Connected; server_info cdexp 07931d30 (dirty false) and
mcp_server {tag mcp-stable-20261222d, commit cf67206, dirty false}; an export of an ext4 fixture's /etc/passwd done, 1 of 1
file verified, its SHA-256 the same as in earlier deploys.

Deployed: Linux ARM64 (ZGX, reported by its session, after its tier 2): both tags good, both checkouts clean; doctor 25 ok, 0
missing, 0 warnings; server restarted; server_info cdexp 07931d30 (dirty false) and mcp_server {tag mcp-stable-20261222d,
commit cf67206, dirty false}, carving off, export root set; an export of an ext4 fixture's /etc, 2 of 2 files verified, SHA-384
in the provenance equal to a fresh hash.

Deployed: Windows 11 ARM64 (RTX, reported by its session, after its tier 2 and cdexp's own there): both tags good, both
checkouts clean at them; doctor 20 ok, 2 missing (aws, OpenZFS), 0 warnings; server_info cdexp 07931d30 (dirty false) and
mcp_server {tag mcp-stable-20261222d, commit cf67206, dirty false}, export root set, carving off; an export of a fixture's
/$AttrDef, 1 of 1 file verified. All four machines run this pair.

### mcp-stable-20261222c: fe18a73 (named 2026-12-22, tag object 5aab380c)

cdexp: `stable-20261222b` (22463b8ba5af829aa5267a102d6dc2b57d49f917, tag object 6144b772). Mind the names: this pair is
MCP "c" with cdexp "b"; mcp-stable-20261222b (below) goes with cdexp stable-20261222. **Security fix (62e5c85, MEDIUM):**
cdexp_job_results' `items` ran a regular expression in the server's own process with no time limit (since r1218's
`items`, so in earlier stables too): it is refused now, and no regex is ever matched outside the killable child. Since
mcp-stable-20261222b also: free-search on NTFS, FAT and exFAT, and ext-deleted's holder (55b71d0); recycle-bin offered
from a bin's records (0c36ad7); cdexp_accounts' lists read on (b6cba64); names_outside_bin, removal and
accessed_only_files, and hard_links cut whole (3112df3); launched offered from cdexp_system (d8f59f7); evtx's
linked_logon in counts (5715d8e, 1fe29b3); `items` on launched's paths (5c16ec8); items behind a link (cd342d0); journal
lifecycles followed out of `under` (fe18a73). uv.lock and pyproject.toml unchanged. Not in it: b8b255f (begins_with).
**Carving is off in this pair** unless the examiner sets `CDEXP_MCP_CARVE=1`.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, a clean tree at fe18a73 before and after, cdexp pinned at 22463b8b, its own `--basetemp`) | 1 | 8,072 passed, 0 failed, 39 skipped (exit 0) | 8 min 49 s |
| Windows 11 x64 (x64's Azure VM, Windows 11 Enterprise 25H2 build 26200.10251, a standard user; HEADs unchanged and both porcelains clean before and after; the cdexp checkout at 22463b8b; a new basetemp outside any profile; both commits in the report header) | 1 | 8,024 passed, 0 failed, 87 skipped (the same 15 file and reason keys as the laptop's a77e768 run), exit 0; no time-out, the regex child-process tests included; the four tests that failed on this VM at 5c165cc pass | 10 min 59 s |
| Linux ARM64 (ZGX; both tags verified; both commits in the report header) | 2 | 8,065 passed, 0 failed, 46 skipped (the same 46, for the same 13 reasons, as a77e768's run), exit 0 | 8 min 13 s |
| Windows 11 ARM64 (RTX; both trees clean after the run) | 2 | 8,027 passed, 0 failed, 84 skipped (the same files and reasons as a77e768's run), exit 0; no regex test timed out | 15 min 53 s |

Deployed: macOS (this Mac, on this session's judgment under the owner's 2026-12-19 instruction): both tags good against
this repository's release/allowed_signers; cdexp-stable at 22463b8b (`pip install --no-deps -e .`, `pip check` clean);
mcp-stable at fe18a73 (`uv sync --frozen`), both checkouts clean; `cdexp doctor` exit 0 (23 ok, 2 missing, 0 warnings);
`claude mcp get` Connected on the venv's entry point; server_info cdexp 22463b8b (dirty false) and mcp_server {tag
mcp-stable-20261222c, commit fe18a73, dirty false}, carving off. Only this session's own server was stopped (by pid); four
servers of other sessions, none with a cdexp running, keep the older server code until each session restarts or reconnects.
Rollback: mcp-stable-20261222b with stable-20261222 (without the security fix).

Deployed: Windows 11 x64 (the laptop, reported by its session): both tags good (objects 5aab380c and 6144b772); doctor exit
0 (23 ok, 2 missing: aws and OpenZFS, 0 warnings); `claude mcp get` Connected; server_info cdexp 22463b8b (dirty false) and
mcp_server {tag mcp-stable-20261222c, commit fe18a73, dirty false}; an export of an ext4 fixture's /etc/passwd done, 1 of 1
file verified, its SHA-256 the same as in earlier deploys.

Deployed: Linux ARM64 (ZGX, reported by its session, after its tier 2): both checkouts clean at the tags; doctor 25 ok, 0
missing, 0 warnings; server restarted; server_info cdexp 22463b8b (dirty false) and mcp_server {tag mcp-stable-20261222c,
commit fe18a73, dirty false}, carving off, export root set; an export of an ext4 fixture's /etc, 2 of 2 files verified, SHA-384
matching a fresh hash, folders 0700 and files 0600.

Deployed: Windows 11 ARM64 (RTX, reported by its session, after its tier 2): doctor 20 ok, 2 missing (aws, OpenZFS), 0 warnings;
server_info cdexp 22463b8b (dirty false) and mcp_server {tag mcp-stable-20261222c, commit fe18a73, dirty false}, export root
set, carving off; a test export 1 of 1 verified, its SHA-256 as expected. With it, all four machines run this pair.

**Known gap (cdexp 22463b8b and earlier; fixed on cdexp main, 88f2d4a5 to 64f43afb):** clock-changes lists log records written
late at a boot as "no change logged" steps back, and says the session before most likely ran fast, where the clock never moved.
Do not report such a step as a clock change without other support. Changes Windows logged are not affected.

### mcp-stable-20261222b: a77e768 (named 2026-12-22, tag object 530d7241)

cdexp: `stable-20261222` (8ea58ddc97406ce23079206113b04cb7fd472f8a, tag object ebe2502b). Mind the names: this pair's
cdexp is stable-20261222, while mcp-stable-20261222 (below) goes with cdexp stable-20261221. Since mcp-stable-20261222: a
wildcard pattern can no longer backtrack without end (d39d291; more than five `*` refused where cdexp is older than
bdef9869, e2eb1a7), a search or path behind a link names the link and is never read as an absence (c8ec106, a77e768), a
journal exclude that also drops each user's own Windows folder says so (510af42), a pcap page gives its commonest
mac_known_as once (f9fb2d8), and a whole-disk search with recovered gives each placed match's volume offset (3a326d8).
uv.lock and pyproject.toml unchanged. Not in it: 55b71d0 (free-search on NTFS, FAT and exFAT; ext-deleted's holder), whose
cdexp features came after 8ea58ddc. **Carving is off in this pair** unless the examiner sets `CDEXP_MCP_CARVE=1`.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, a clean tree at a77e768, cdexp pinned at 8ea58ddc, its own `--basetemp`) | 1 | 8,016 passed, 0 failed, 39 skipped (exit 0) | 7 min 38 s |
| Windows 11 x64 (the laptop, under the Task Scheduler; HEADs unchanged and both porcelains clean before and after; the cdexp checkout at 8ea58ddc; a new basetemp outside the profile; both commits in the report header) | 1 | 7,968 passed, 0 failed, 87 skipped (the same 15 file and reason keys as ae5ab41's run), exit 0 | 22 min 15 s (ae5ab41: 16 min 28 s; cause not known, the laptop's load was not recorded) |
| Linux ARM64 (ZGX, both tags' signatures good; both commits in the report header) | 2 | 8,009 passed, 0 failed, 46 skipped (the same 13 reasons as ae5ab41's run), exit 0; test_carve's 23 all ran | 8 min 21 s |
| Windows 11 ARM64 (RTX, both tags' signatures good; `--basetemp` a fresh child of the protected base; both trees clean after; both commits in the report header) | 2 | 7,971 passed, 0 failed, 84 skipped (count, file and reason as ae5ab41's run), exit 0; no time-out, the two 30 s child-process tests included | 15 min 3 s (ae5ab41: 24 min 52 s) |

Deployed: macOS (this Mac, on this session's judgment under the owner's 2026-12-19 instruction): both tags good against
this repository's release/allowed_signers; cdexp-stable at 8ea58ddc (`pip install --no-deps -e .`, `pip check` clean);
mcp-stable at a77e768 (`uv sync --frozen`), both checkouts clean; `cdexp doctor` exit 0 (23 ok, 2 missing, 0 warnings);
`claude mcp get` Connected on the venv's entry point; server_info cdexp 8ea58ddc (dirty false) and mcp_server {tag
mcp-stable-20261222b, commit a77e768, dirty false}, carving off. Only this session's own server was stopped (by pid); four
servers of other sessions, none with a cdexp running, keep the older server code until each session restarts or reconnects.
Windows 11 x64 (the laptop): both tags good; the old processes stopped; cdexp-stable at 8ea58ddc from the hashed lock,
mcp-stable `uv sync --frozen`, both porcelains clean; server_info cdexp 8ea58ddc (build 0.1.1.dev0+g8ea58ddc, dirty
false) and mcp_server {tag mcp-stable-20261222b, commit a77e768, dirty false}; doctor exit 0 (23 ok, 2 missing, 0
warnings); `claude mcp get` Connected; an export of an ext4 fixture's /etc/passwd verified, 1 of 1, its SHA-256 as in
earlier deploys.
Linux ARM64 (ZGX, the owner's standing permission there): both tags good; no lock file changed; checkouts clean; doctor 25
ok, 0 missing, 0 warnings; registration unchanged; the server restarted; server_info cdexp 8ea58ddc (dirty false) and
mcp_server {tag mcp-stable-20261222b, commit a77e768, dirty false}, carving off, export_root_set true; an export verified,
2 of 2 (SHA-256 and SHA-384), folders 0700 and files 0600.
Windows 11 ARM64 (RTX, the owner's standing delegation there): the old servers stopped by path (4); cdexp-stable at
8ea58ddc from the hashed lock, mcp-stable `uv sync --frozen`, both clean; doctor 20 ok, 2 missing (as before), 0 warnings;
server_info cdexp 8ea58ddc (dirty false) and mcp_server {tag mcp-stable-20261222b, commit a77e768, dirty false}; an export
verified, 1 file, provenance logs written.
Rollback: mcp-stable-20261222 with stable-20261221.

### mcp-stable-20261222: ae5ab41 (named 2026-12-22, tag object 000da530)

cdexp: `stable-20261221` (04e5a866105e8cb5a6f88eb186fc3730483c90d8, tag object 7c28367e), the same cdexp as
mcp-stable-20261221's: only this server moves. **Named for one bug:** cdexp_search_bytes with `owners` read one page
(about 40 KB) of the owner rows, so matches past it came back with `owner: []`, which reads as "no file covers it"
(795088e); in mcp-stable-20261221 and older, check an empty owner of a large search with cdexp_owner. Since
mcp-stable-20261221 also: round r1224's fixes (into_images_call without a hash that would be refused, index_files_gone
flagged, the mail status by count with mail and news apart, ext_rows_mostly's newest_top, cdexp_zone's pointer, joins of
names listed before the job was done, partly_read_jobs, a flagged time's own utc_offsets, the regex hint), text-logs'
no_kernel (refused by this cdexp, which does not declare it), and the clean-up before the repository became public.
uv.lock unchanged; pyproject.toml without the author's e-mail address. **Carving is off in this pair** unless the examiner
sets `CDEXP_MCP_CARVE=1`.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, cdexp pinned at 04e5a866, its own `--basetemp`; run on the working tree that was then committed, unchanged, as ae5ab41) | 1 | 7,974 passed, 0 failed, 39 skipped (exit 0) | 9 min 7 s |
| Windows 11 x64 (the laptop, under the Task Scheduler; HEADs unchanged and both porcelains clean before and after; the cdexp checkout at 04e5a866; a new basetemp outside the profile; both commits in the report header) | 1 | 7,926 passed, 0 failed, 87 skipped (the same 15 file and reason keys as 5c165cc's run), exit 0 | 16 min 28 s |
| Linux ARM64 (ZGX, both tags' signatures good; the cdexp test checkout at 04e5a866; its own basetemp under a 0700 folder; both commits in the report header) | 2 | 7,967 passed, 0 failed, 46 skipped (the same 13 Windows- or macOS-only reasons as 5c165cc's run), exit 0; test_carve's 23 all ran | 8 min 12 s |
| Windows 11 ARM64 (RTX, the tag's signature good; clean checkouts at the tag and at stable-20261221, both clean after; `--basetemp` a fresh child of the protected base; both commits in the report header) | 2 | 7,929 passed, 0 failed, 84 skipped (count, file and reason as 5c165cc's run), exit 0 | 24 min 52 s (5c165cc: 15 min 26 s; the laptop, not the code: the same 8 search tests at both tags, alternated, took 383, 375 and 380 s) |

Deployed: macOS (this Mac, on this session's judgment under the owner's 2026-12-19 instruction): both tags good against
this repository's release/allowed_signers; cdexp-stable unchanged at 04e5a866; mcp-stable at ae5ab41 (`uv sync --frozen`),
both checkouts clean; `cdexp doctor` exit 0 (23 ok, 2 missing, 0 warnings); `claude mcp get` Connected on the venv's entry
point; server_info cdexp 04e5a866 (dirty false) and mcp_server {tag mcp-stable-20261222, commit ae5ab41, dirty false},
carving off. Only this session's own server was stopped (by pid); four servers of other sessions, none with a cdexp
running, were left on the old build until each session restarts or reconnects.
Windows 11 x64 (the laptop, that session's choice not to wait for the next pair): both tags good; cdexp-stable unchanged
at 04e5a866; the old processes stopped; mcp-stable `uv sync --frozen`, porcelain clean; server_info cdexp 04e5a866 (build
0.1.1.dev0+g04e5a866, dirty false) and mcp_server {tag mcp-stable-20261222, commit ae5ab41, dirty false}; doctor exit 0
(23 ok, 2 missing, 0 warnings); `claude mcp get` Connected; an export of an ext4 fixture's /etc/passwd verified, 1 of 1,
its SHA-256 as in earlier deploys. The owners fix was not exercised separately there: it rests on the suite.
Linux ARM64 (ZGX, the owner's standing permission there, not waiting for the next pair): both tags good; cdexp-stable
unchanged; uv.lock unchanged; checkouts clean; doctor 25 ok; registration unchanged; the server restarted; server_info
cdexp 04e5a866 (dirty false) and mcp_server {tag mcp-stable-20261222, commit ae5ab41, dirty false}, carving off,
export_root_set true; an export verified, 2 of 2 (SHA-256 and SHA-384), folders 0700 and files 0600. The owners fix was not
exercised separately there either.
Windows 11 ARM64 (RTX, the owner's standing delegation there): the old servers stopped by path (4); mcp-stable `uv sync
--frozen`; cdexp-stable unchanged; both clean; doctor 20 ok, 2 missing (as before); server_info cdexp 04e5a866 (dirty
false) and mcp_server {tag mcp-stable-20261222, commit ae5ab41, dirty false}; an export verified, provenance logs written.
The owners fix was not exercised separately. Rollback: mcp-stable-20261221 on the same cdexp.

### mcp-stable-20261221: 5c165cc (named 2026-12-21, tag object 11d8f9a0)

cdexp: `stable-20261221` (04e5a866105e8cb5a6f88eb186fc3730483c90d8, tag object 7c28367e). Since mcp-stable-20261220
(38 commits): round r1223's fixes (renamed_type_changed reading record-sequence references, the mail status leaving
single-store notes to the first page with stores_with_messages, not_recovered's live bytes by piece offset,
search_bytes' placements_not_shown, ext_rows_mostly's newest share on the same rows, search_files' modified_after and
modified_before, drive_type's pointer at usb_volume, find's by_folder pointer), ls joining ext-deleted rows and UDF
folder names, a diff's into_images offer, search-index's index_files_gone, cdexp_system's programs_against (where cdexp
declares system-against), execution's recentfilecache, the columns text-logs, ps-history, lnk, pcap and mail bring, and
cdexp_unlock's at: wording. uv.lock and pyproject.toml unchanged since 4d5836a. **Carving is off in this pair** unless
the examiner sets `CDEXP_MCP_CARVE=1`.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, cdexp pinned at 04e5a866, the checkout clean at 5c165cc, its own `--basetemp`) | 1 | 7,940 passed, 0 failed, 39 skipped (exit 0) | 7 min 30 s |
| Windows 11 x64 (the laptop, build 26300, under the Task Scheduler; HEADs unchanged and both porcelains clean before and after; the cdexp checkout at 04e5a866, tag verified; basetemp outside the profile; both commits in the report header) | 1 | 7,892 passed, 0 failed, 87 skipped (the same 15 file and reason keys as e218a9e's run), exit 0 | 16 min 37 s |
| Linux ARM64 (ZGX, both tags' signatures good; the cdexp test checkout at 04e5a866; both commits in the report header) | 2 | 7,933 passed, 0 failed, 46 skipped (Windows- or macOS-only reasons), exit 0; test_carve's 23 all ran | 8 min 11 s |
| Windows 11 ARM64 (RTX, both tags' signatures good; a clean worktree at the tag after `uv sync --frozen` and a clean cdexp checkout at stable-20261221; `--basetemp` a fresh child of the protected base; both commits in the report header; both trees clean after) | 2 | 7,895 passed, 0 failed, 84 skipped (platform reasons only), exit 0 | 15 min 26 s |

Not counted: the same commit on x64's Azure Windows 11 VM (build 26200, stock, non-admin) gave 7,887 passed, 4 failed,
88 skipped. All four were test environment: three swap-runner probes, where that build's `icacls /inheritance:r` kept
inherited entries as explicit ones, and a 1 s timing case under load (both fixed on main after the pair, a777ba0 and
184799b, test-only, verified on the VM); the extra skip was PhotoRec not on cdexp's default path there.

Deployed: macOS (this Mac's own registration, on this session's judgment under the owner's 2026-12-19 instruction):
both tags good against this repository's release/allowed_signers; no change to uv.lock or pyproject.toml since
e218a9e; both checkouts clean before and after; the old servers (5) stopped by pid, none left; cdexp-stable at
04e5a866 (`pip install --no-deps -e .`, pip check clean), mcp-stable at 5c165cc (`uv sync --frozen`); `cdexp doctor`
exit 0 (23 ok, 2 missing, 0 warnings); `claude mcp get` Connected on the venv's entry point; server_info cdexp 04e5a866
(build dirty false) and mcp_server {tag mcp-stable-20261221, commit 5c165cc, dirty false}, carving off.
Windows 11 x64 (the laptop, about 17:35 PST, under the standing rule there): both tags good; both lock files unchanged;
the old processes stopped (4); cdexp-stable from requirements.lock with hashes, then `-e`; mcp-stable `uv sync
--frozen`; both porcelains clean; server_info cdexp 04e5a866 (build 0.1.1.dev0+g04e5a866, dirty false) and mcp_server
{tag mcp-stable-20261221, commit 5c165cc, dirty false}; doctor exit 0 (23 ok, 2 missing, 0 warnings); `claude mcp get`
Connected on the .exe entry point; an export of an ext4 fixture's /etc/passwd verified, 1 of 1, the job done with no
errors (a second export into an existing folder was refused, as the new-folder rule intends).
Linux ARM64 (ZGX, the owner's standing permission there): both tags good; no change to requirements.lock, uv.lock or
pyproject.toml; checkouts clean; doctor 25 ok; registration unchanged; the server restarted; server_info cdexp 04e5a866
(dirty false) and mcp_server {tag mcp-stable-20261221, commit 5c165cc, dirty false}, carving off, export_root_set true;
an export verified, 2 of 2 (SHA-256 and SHA-384), folders 0700 and files 0600.
Windows 11 ARM64 (RTX, the owner's standing delegation there): the old servers stopped by path (4); cdexp-stable from
requirements.lock with hashes, then `-e`; mcp-stable `uv sync --frozen`; both clean; doctor 20 ok, 2 missing (as
before); server_info cdexp 04e5a866 (dirty false) and mcp_server {tag mcp-stable-20261221, commit 5c165cc, dirty
false}; an export of an NTFS fixture's /$AttrDef verified, provenance logs written. Rollback: the 20261220 pair.

### mcp-stable-20261220: e218a9e (named 2026-12-20, tag object 8556d32b)

cdexp: `stable-20261220` (1872f0dbd90b0021406f19a791d419ba85694811, tag object dfe06c61): its progress_phase and the
fields that replace this server's note matching (by_hand, store_numbers, listed and journal_records,
chunks_not_decoded, clean_unmount, a ranges row's doubt, databases_state and shadows), text-logs group. Since
mcp-stable-20261219b: the ext-deleted regression fixed (a sort of rows with no uid or folder), round r1222's server
fixes (typed installs one per command with the first and last kept, renamed lifecycles that changed type, exFAT writer
notes once a page, mail's numbered store list as a count, launched's sentence without a time, server_info's carving and
export_root_set, a registry note dropped where nothing differed, no flagged_since for a job of no rows). uv.lock
unchanged since 4d5836a. **Carving is off in this pair** unless the examiner sets `CDEXP_MCP_CARVE=1`.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, cdexp pinned at 1872f0db, the checkout clean at e218a9e, its own `--basetemp`) | 1 | 7,893 passed, 0 failed, 39 skipped (exit 0) | 7 min 51 s |
| Windows 11 x64 (under the Task Scheduler, detached from the app; HEADs unchanged and both porcelains clean before and after; the cdexp checkout at 1872f0db; basetemp removed; both commits in the report header) | 1 | 7,845 passed, 0 failed, 87 skipped (the same 15 file and reason keys and counts as 89c0e71's run), exit 0 | 15 min 44 s |
| Linux ARM64 (ZGX, both tags' signatures good; the cdexp test checkout at 1872f0db; both commits in the report header) | 2 | 7,886 passed, 0 failed, 46 skipped (the same 13 Windows- or macOS-only reasons), exit 0; test_carve's 23 all ran | 8 min 3 s |
| Windows 11 ARM64 (RTX, both tags' signatures good; a clean worktree at the tag after `uv sync --frozen` and a clean cdexp checkout at stable-20261220; `--basetemp` a fresh child of the protected base; both commits in the report header; both trees clean after) | 2 | 7,848 passed, 0 failed, 84 skipped (platform reasons only), exit 0 | 16 min 0 s |

Deployed: macOS (this Mac's own registration, on this session's judgment under the owner's 2026-12-19 instruction):
both tags good against this repository's release/allowed_signers; no change to uv.lock or pyproject.toml since
89c0e71; both checkouts clean before and after; the old server and its cdexp gui stopped by path, none left;
cdexp-stable at 1872f0db (`pip install --no-deps -e .`, pip check clean), mcp-stable at e218a9e (`uv sync --frozen`);
`cdexp doctor` exit 0 (23 ok, 2 missing, 0 warnings); `claude mcp get` Connected on the venv's entry point; server_info
cdexp 1872f0db (build dirty false) and mcp_server {tag mcp-stable-20261220, commit e218a9e, dirty false}, carving off.
Windows 11 x64 (about 09:45 PST, under the standing delegation there): both tags good; uv.lock unchanged since
mcp-stable-20261219b; both porcelains clean after the install; server_info cdexp 1872f0db (build 0.1.1.dev0+g1872f0db,
dirty false) and mcp_server {tag mcp-stable-20261220, commit e218a9e, dirty false}, carving off, export_root_set false;
doctor exit 0 (23 ok, 2 missing, 0 warnings); `claude mcp get` Connected; an export of an ext4 fixture's /etc/passwd
verified, 1 of 1, the job done with no errors.
Linux ARM64 (ZGX, the owner's standing permission there): both tags good; no change to requirements.lock, uv.lock or
pyproject.toml; checkouts clean; doctor 25 ok; registration unchanged; the server restarted; server_info cdexp 1872f0db
(dirty false) and mcp_server {tag mcp-stable-20261220, commit e218a9e, dirty false}, carving off, export_root_set true;
an export verified, 2 of 2 (SHA-256 and SHA-384), folders 0700 and files 0600.
Windows 11 ARM64 (RTX, the owner's standing delegation there): the old servers stopped by path (4); cdexp-stable from
requirements.lock with hashes, then `-e`; mcp-stable `uv sync --frozen`; both clean; doctor 20 ok, 2 missing (as
before); server_info cdexp 1872f0db (dirty false) and mcp_server {tag mcp-stable-20261220, commit e218a9e, dirty
false}, carving off, export_root_set true; an export of an NTFS fixture's /$AttrDef verified, 1 of 1, provenance logs
written. Rollback: the 20261219b pair.

### mcp-stable-20261219b: 89c0e71 (named 2026-12-19, tag object d6c819d0)

cdexp: `stable-20261219b` (f5510c3ea5aaedbc5e46335c8d2fb18fcd2fd011, tag object 55fa59d5): its round r1220 and r1221
work (diff row times and accessed-only counts, FileZilla findings, exFAT writers, logon columns, udf-history removal,
persistence's web scripts, sudoers_times, ext slack earlier_files). Since mcp-stable-20261219: round r1221's server fixes
(forward clock sets lead and stay, ext_rows_mostly never root with the newest deletions' share, flagged exFAT times
pointing at writers, utc_offsets_common, mail notes folded before the cut, launched's cost, check-image's cost with a
bound call, small items), cdexp_network's own settings-file search, recovered matches counted by file, not_recovered's
first_bytes_type, and help for cdexp's newer output. uv.lock unchanged since 4d5836a. **Carving is off in this pair**
unless the examiner sets `CDEXP_MCP_CARVE=1`.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, cdexp pinned at f5510c3e, the checkout clean at 89c0e71, its own `--basetemp`) | 1 | 7,877 passed, 0 failed, 39 skipped (exit 0) | 7 min 27 s |
| Windows 11 x64 (a clean worktree at 89c0e71 after `uv sync --frozen` and the cdexp test checkout at stable-20261219b, its signature good; porcelain clean before and after; `--basetemp` a fresh folder outside the profile; both commits in the report header) | 1 | 7,829 passed, 0 failed, 87 skipped (the same reasons and counts as bdaac4b's run), exit 0 | 21 min 52 s |
| Linux ARM64 (ZGX, both tags' signatures good; the cdexp test checkout at f5510c3e, back on main after, clean; both commits in the report header) | 2 | 7,870 passed, 0 failed, 46 skipped (the same 13 Windows- or macOS-only reasons as 20261219), exit 0; test_carve's 23 all ran | 8 min 4 s |
| Windows 11 ARM64 (RTX, both tags' signatures good; a clean worktree at the tag after `uv sync --frozen` and a clean cdexp checkout at stable-20261219b; `--basetemp` a fresh child of the protected base; CDEXP_PHOTOREC set; both commits in the report header; both trees clean after) | 2 | 7,832 passed, 0 failed, 84 skipped (platform reasons only), exit 0 | 15 min 50 s |

Deployed: macOS (this Mac's own registration, the owner's pop-up here): both tags good against this repository's
release/allowed_signers; no lock change; both checkouts clean before and after; the old server and its cdexp gui stopped
by path, none left; cdexp-stable at f5510c3e (`pip install --no-deps -e .`, pip check clean), mcp-stable at 89c0e71
(`uv sync --frozen`); doctor exit 0 (23 ok, 2 missing optional); `claude mcp get` Connected on the venv's entry point;
server_info cdexp f5510c3e (build dirty false) and mcp_server {tag mcp-stable-20261219b, commit 89c0e71, dirty false}.
Windows 11 x64 (the owner's OK there): both tags good; the old server's 4 processes stopped; `uv sync --frozen` and
cdexp's lock with hashes; the server respawned on the first call; server_info cdexp f5510c3e (dirty false) and
mcp_server {tag mcp-stable-20261219b, commit 89c0e71, dirty false}; doctor exit 0 (23 ok, 2 missing); `claude mcp get`
Connected; an export verified, 1 of 1, not_verified empty.
Linux ARM64 (ZGX, the owner's pop-up there): both tags good; no change to requirements.lock, uv.lock or pyproject.toml;
both checkouts clean; doctor 25 ok, 0 missing; registration unchanged; the server restarted (one process); server_info
cdexp f5510c3e (dirty false) and mcp_server {tag mcp-stable-20261219b, commit 89c0e71, dirty false}; an export of an
ext4 fixture's /etc verified, 2 of 2 (SHA-256 and SHA-384 recomputed equal), folders 0700 and files 0600.
Windows 11 ARM64 (RTX, the owner's pop-up there): both tags good; the old servers stopped by executable path (4
processes); cdexp-stable installed from requirements.lock with hashes, then editable; `uv sync --frozen`; both checkouts
clean; doctor 20 ok, 2 missing optional; server_info cdexp f5510c3e (dirty false) and mcp_server {tag
mcp-stable-20261219b, commit 89c0e71, dirty false}; an export verified, 1 of 1, with its provenance logs. The whole fleet
runs this pair.

### mcp-stable-20261219: bdaac4b (named 2026-12-19, tag object 922bbcd0)

cdexp: `stable-20261219` (23026cb14047ffe9a7ee0ff7bd9b4cb443d9d888, tag object 800775df): the rest of its round r1218
work, round r1219's clock item (a boot's step read as the next session's slow start) with its two security fixes, the
round-name guard, the diff ready call with its security fix, diff categories, udf-history removed and last_named, burns
staged, XP UserAssist stored_count, prefetch files_matching. Since mcp-stable-20261218b: round r1220's server items
(typed_installs, ext_rows_mostly, utc_offsets folded by the commonest value, decoded and gps_edit_signs never cut, where
not_any, Linux boots trimmed, not_recovered's largest runs first, the into_images cap words, time_writers), the two
security fixes of their scrub (the raw row counts, ext_rows_mostly's value), prefetch files_matching, the round-name
guard over every string literal, and help for cdexp's newer output. uv.lock unchanged since 4d5836a. **Carving is off in
this pair** unless the examiner sets `CDEXP_MCP_CARVE=1`.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, cdexp pinned at 23026cb1, the checkout clean at bdaac4b, its own `--basetemp`) | 1 | 7,843 passed, 0 failed, 39 skipped (exit 0) | 7 min 55 s |
| Windows 11 x64 (a fresh worktree at bdaac4b after `uv sync --frozen` and the cdexp test checkout at stable-20261219, its signature good; porcelain empty before and after; `--basetemp` a fresh folder outside the profile; both commits in the report header) | 1 | 7,795 passed, 0 failed, 87 skipped (the same reasons and counts as d640281's run), exit 0 | 22 min 15 s |
| Linux ARM64 (ZGX, both tags' signatures good; the cdexp test checkout at 23026cb1, back on main after, clean; both commits in the report header) | 2 | 7,836 passed, 0 failed, 46 skipped (the same 13 Windows- or macOS-only reasons as 20261218b), exit 0; test_carve's 23 all ran | 8 min 7 s |
| Windows 11 ARM64 (RTX, both tags' signatures good; a clean worktree at the tag after `uv sync --frozen` and a clean cdexp checkout at stable-20261219; `--basetemp` a fresh child of the protected base (only the user, SYSTEM and Administrators, nothing inherited, no reparse points on the path); CDEXP_PHOTOREC set; both commits in the report header; both trees clean after) | 2 | 7,798 passed, 0 failed, 84 skipped (platform reasons only), exit 0 | 16 min 0 s |

Deployed: macOS (this Mac's own registration, the owner's pop-up here): both tags good against this repository's
release/allowed_signers; no lock change; both checkouts clean before and after; the old servers (two, and a cdexp gui)
stopped by path, none left; cdexp-stable at 23026cb1 (`pip install --no-deps -e .`, pip check clean), mcp-stable at
bdaac4b (`uv sync --frozen`); doctor exit 0 (23 ok, 2 missing optional); `claude mcp get` Connected on the venv's entry
point; server_info cdexp 23026cb1 (build dirty false) and mcp_server {tag mcp-stable-20261219, commit bdaac4b, dirty
false}.
Linux ARM64 (ZGX, the owner's pop-up there): both tags good; no change to requirements.lock, uv.lock or pyproject.toml;
both checkouts clean; doctor 25 ok, 0 missing; registration unchanged; the server restarted (one process); server_info
cdexp 23026cb1 (dirty false) and mcp_server {tag mcp-stable-20261219, commit bdaac4b, dirty false}; an export of an ext4
fixture's /etc verified, 2 of 2 (SHA-256 and SHA-384 recomputed equal), folders 0700 and files 0600.
Windows 11 ARM64 (RTX, the owner's pop-up there): both tags good; the old servers stopped by executable path (4
processes); cdexp-stable installed from requirements.lock with hashes, then editable; `uv sync --frozen`; both checkouts
clean; doctor 20 ok, 2 missing optional; server_info cdexp 23026cb1 (dirty false) and mcp_server {tag
mcp-stable-20261219, commit bdaac4b, dirty false}; an export verified, 1 of 1, with its provenance logs.
Windows 11 x64 (the owner's OK there): both tags good; the server respawned on the first call; server_info cdexp
23026cb1 (dirty false) and mcp_server {tag mcp-stable-20261219, commit bdaac4b, dirty false}; doctor exit 0 (23 ok, 2
missing); `claude mcp get` Connected; an export verified, 1 of 1. The whole fleet runs this pair.

### mcp-stable-20261218b: d640281 (named 2026-12-18, tag object 763d5d05)

cdexp: `stable-20261218b` (0feb6a516bdaa0e19b2b50a2fe1ba23adc988e0b, tag object 5ddcbdc7): the rest of its round r1218
work since stable-20261218 (ntfs_recovery, likely_run, launched per_path, ext-journal entries_changed, slack names'
inode_fields, usb_volume by label), Open inside, AWS shared snapshots, UDF live counts, udf-history last_named and
removed, nonzero-map first_bytes_type. Since mcp-stable-20261218: round r1219's server items (the FILE_DELETE note with
reason, the subkey_values value cut, the journal refusal's words, drive_files_with_checksum and the shadow offer's
payoff, a late job's flags inline, the mail message cut and per_store named from its folder, exFAT utc_offsets once,
ext-deleted uid, lnk column aliases, a capped where with no match leading with the cap), logins remote, ntfs_recovery
and cdexp_job_results' items. uv.lock unchanged since 4d5836a. **Carving is off in this pair** unless the examiner sets
`CDEXP_MCP_CARVE=1`.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, cdexp pinned at 0feb6a51, the checkout clean at d640281, its own `--basetemp`) | 1 | 7,819 passed, 0 failed, 39 skipped (exit 0) | 8 min 27 s |
| Windows 11 x64 (a fresh worktree at d640281 after `uv sync --frozen` and the cdexp test checkout at stable-20261218b, its signature good; porcelain empty before and after; `--basetemp` a fresh folder outside the profile; both commits in the report header) | 1 | 7,771 passed, 0 failed, 87 skipped (the same reasons and counts as 4d5836a's run), exit 0 | 21 min 29 s |
| Linux ARM64 (ZGX, both tags' signatures good; the cdexp test checkout at 0feb6a51, back on main after, clean; both commits in the report header) | 2 | 7,812 passed, 0 failed, 46 skipped (all Windows- or macOS-only, unchanged), exit 0; test_carve's 23 all ran | 8 min 6 s |
| Windows 11 ARM64 (RTX, both tags' signatures good against its own trusted signers file; a clean worktree detached at the tag after `uv sync --frozen` and a clean cdexp checkout at stable-20261218b; `--basetemp` a fresh child of the protected base; CDEXP_PHOTOREC naming PhotoRec for Windows; both commits in the report header; both trees clean after) | 2 | 7,774 passed, 0 failed, 84 skipped, exit 0; test_carve's 23 all ran, its live PhotoRec test too | 17 min 0 s |

Deployed: macOS (this Mac's own registration, the owner's pop-up here): both tags good against this repository's
release/allowed_signers; no lock change; both checkouts clean before and after; the old servers (one and a cdexp gui)
stopped by their executable's path, none left; cdexp-stable reinstalled at the tag (pip check clean,
0.1.1.dev0+g0feb6a51); mcp-stable `uv sync --frozen`; registration unchanged, Connected; doctor exit 0 (23 ok, 2
missing); server_info cdexp 0feb6a51 (dirty false) and mcp_server {tag mcp-stable-20261218b, commit d6402814, dirty
false}, from the server the client started again on its next call. No export check (export is off here).
Windows 11 x64 (the owner's OK there, about 22:37 PST 2026-12-18): both tags good; the server started again on its
first call (no /mcp); server_info mcp_server {tag mcp-stable-20261218b, commit d6402814, dirty false} and cdexp
0feb6a51, dirty false; doctor 23 ok, 2 missing, exit 0; `claude mcp get` Connected; an export verified, 1 of 1 (its
purpose text named mcp-stable-20261218 by a slip in that host's check script, since fixed).
Linux ARM64 (ZGX, the owner's pop-up there): both tags good; no lock change; cdexp 0.1.1.dev0+g0feb6a51, both
checkouts clean; doctor 25 ok, 0 missing, 0 warnings; one server process after a restart by pkill; server_info cdexp
0feb6a51 and mcp_server {tag mcp-stable-20261218b, commit d6402814, dirty false}; an export from the ext4 fixture
verified, 2 of 2 (SHA-256 and SHA-384 recomputed equal), folders 0700 and files 0600.
Windows 11 ARM64 (RTX, the owner's pop-up there, after both tier 2 passes): both tags good against its own signers
file; both stable checkouts detached at the tags, clean; requirements.lock with --require-hashes, `uv sync --frozen`;
the old servers stopped by executable path; doctor exit 0 (20 ok, 2 missing optional); server_info cdexp 0feb6a51
(dirty false) and mcp_server {tag mcp-stable-20261218b, commit d6402814, dirty false}; an export verified, 1 of 1. The
whole fleet runs this pair.

### mcp-stable-20261218: 4d5836a (named 2026-12-18, tag object f3ae9e77)

cdexp: `stable-20261218` (5ac6d2512b83b84938fce7c117160cac56497629): its round r1218 work (IE WebCache local times by
the zone the System log names for then, clock sessions, would_decide on unpaired USB volumes, mail store_index and the
grouped owner note, writer_offsets, inode_fields, installed_now, logins remote) and the review lows since
stable-20261217. Since mcp-stable-20261217: round r1218's server items (flagged times in fields, check_image_call only
where it starts, from_owner's exists note, clock verdicts once a job, disc_burns' drive_events, flagged_since and
jobs_running, files_with_checksum, date-only bounds, renamed lifecycles and the FILE_DELETE note, store numbers in a mail
where, collapse_call counting ports as cdexp folds them, a journal's measured pace, where_matched_none, writer_offsets,
the max_files hint, carved texts folded by their numbers, long registry values cut with a read_call, streams per path),
mail columns bringing identifier and orphan_basis, and unread_jobs held while a job runs. uv.lock unchanged since
c526d65. **Carving is off in this pair** unless the examiner sets `CDEXP_MCP_CARVE=1`. Not in it (on main after):
logins remote, ntfs_recovery, cdexp_job_results' items.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, cdexp pinned at 5ac6d251, the checkout clean at 4d5836a, its own `--basetemp`) | 1 | 7,791 passed, 0 failed, 39 skipped (exit 0) | 7 min 56 s |
| Windows 11 x64 (a fresh worktree at 4d5836a after `uv sync --frozen` and the cdexp test checkout at stable-20261218, its signature good; porcelain empty before and after; `--basetemp` a fresh folder outside the profile; both commits in the report header) | 1 | 7,743 passed, 0 failed, 87 skipped (the same reasons and counts as c526d65's run), exit 0 | 22 min 0 s |
| Linux ARM64 (ZGX, both tags' signatures good; the cdexp test checkout at 5ac6d251, back on main after, clean; both commits in the report header; Python 3.13.14, pytest 9.1.1) | 2 | 7,784 passed, 0 failed, 46 skipped (all Windows- or macOS-only, the same count as before), exit 0; test_carve's 23 all ran | 8 min 3 s |

Deployed: Windows 11 x64 (the owner's OK there, about 16:00 PST 2026-12-18): both tags good; the server started again on
its first call (no /mcp); server_info mcp_server {tag mcp-stable-20261218, commit 4d5836a9, dirty false} and cdexp
5ac6d251, dirty false; doctor 23 ok, 2 missing, exit 0; `claude mcp get` Connected; an export verified, 1 of 1.
macOS (this Mac's own registration, the owner's pop-up here): both tags good against this repository's
release/allowed_signers; no lock change; both checkouts clean before and after; the old servers (two and a cdexp gui)
stopped by their executable's path, none left; cdexp-stable reinstalled at the tag (pip check clean,
0.1.1.dev0+g5ac6d251); mcp-stable `uv sync --frozen`; registration unchanged, Connected; doctor exit 0 (23 ok, 2
missing); server_info cdexp 5ac6d251 (dirty false) and mcp_server {tag mcp-stable-20261218, commit 4d5836a9, dirty
false}, from the server the client started again on its next call. No export check (export is off here).
Linux ARM64 (ZGX, the owner's pop-up there): both tags good; no lock change; cdexp 0.1.1.dev0+g5ac6d251, both
checkouts clean; doctor 25 ok, 0 missing, 0 warnings; one server process after a restart by pkill; server_info cdexp
5ac6d251 and mcp_server {tag mcp-stable-20261218, commit 4d5836a9, dirty false}; an export from the ext4 fixture
verified, 2 of 2 (SHA-256 and SHA-384 recomputed equal), folders 0700 and files 0600.

### mcp-stable-20261217: c526d65 (named 2026-12-18, tag object e0ae348e)

cdexp: `stable-20261217` (b12eefda1a6254743b98f328ca20e8d0eb0698f4): its round r1217 group 1 work (clock verdicts per
change and the boot-step notes, Internet Explorer's Low/Medium and weekly copies, same_as on search rows, the other-search
title note, clock_corrected's "not known" and measured-session notes), diff `under` on a file, mail's per_store_folder,
the likely moves on FAT and exFAT, and the /.fseventsd note. Since mcp-stable-20261215b: round r1217's server items
(hoisted findings given once, visits_once and unpaired-volume pointers, the launched call in the prefetch refusal, store
numbers on read_bodies, later_run on unread diffs, the bin offer kept for offered_not_run, the check-image pointer, the
offset refusal on find and ls, value_names_note, where_kept_all_note first, column_forms on columns_only) and a time's
cdexp flag kept in ls's and find's summaries. uv.lock unchanged since 94bea7d. **Carving is off in this pair** unless
the examiner sets `CDEXP_MCP_CARVE=1`, as in the 20261215b pair.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, cdexp pinned at b12eefda, the checkout clean at c526d65, its own `--basetemp`) | 1 | 7,760 passed, 0 failed, 39 skipped (exit 0) | 8 min 36 s |
| Windows 11 x64 (a fresh worktree at c526d65 after `uv sync --frozen` and the cdexp test checkout at stable-20261217, its signature good; porcelain empty before and after; `--basetemp` a fresh folder outside the profile; both commits in the report header) | 1 | 7,712 passed, 0 failed, 87 skipped (the same reasons and counts as the 94bea7d run), exit 0 | 30 min 3 s |
| Linux ARM64 (ZGX, a fresh detached worktree at the tag after `uv sync --frozen`, removed after; the cdexp test checkout at b12eefda, back on main after; `--basetemp` absent under a 0700 parent; both commits in the report header; both tags' signatures good) | 2 | 7,753 passed, 0 failed, 46 skipped (all Windows- or macOS-only, the same set as before), exit 0; 7,799 collected; test_carve's 23 all ran | 7 min 59 s |

Deployed: Windows 11 x64 (the owner's OK there, about 00:25 PST 2026-12-18): both tags good; the server started again on
its first call (no /mcp); server_info mcp_server {tag mcp-stable-20261217, commit c526d651, dirty false} and cdexp
b12eefda, dirty false; doctor 23 ok, 2 missing, exit 0; `claude mcp get` Connected; an export verified, 1 of 1.
Linux ARM64 (ZGX, the owner's pop-up there): both tags good, no newer tag; no lock change; cdexp 0.1.1.dev0+gb12eefda,
both checkouts clean; doctor 25 ok, 0 missing, 0 warnings; one server process after a restart by pkill; server_info cdexp
b12eefda and mcp_server {tag mcp-stable-20261217, commit c526d651, dirty false}; an export from the ext4 fixture
verified, 2 of 2 (SHA-256 and SHA-384 recomputed equal), folders 0700 and files 0600.
macOS (this Mac's own registration, the owner's pop-up here): both tags good against this repository's
release/allowed_signers; no newer stable tag; no lock change; both checkouts clean before and after; the old servers
(three and two cdexp gui children) stopped by their executable's path, none left; cdexp-stable reinstalled at the tag
(pip check clean, 0.1.1.dev0+gb12eefda); mcp-stable `uv sync --frozen`; registration unchanged, Connected; doctor exit 0
(23 ok, 2 missing); server_info cdexp b12eefda (dirty false) and mcp_server {tag mcp-stable-20261217, commit c526d651,
dirty false}, from the server the client started again on its next call. No export check (export is off here).

### mcp-stable-20261215b: 94bea7d (named 2026-12-15)

cdexp: `stable-20261215b` (b94497f7a18edc7c148c8328a693f61e855dd274, tag object f49503f7): its round r1216 work (the
continuation times, zone labels, clock verdicts, visits_once, the WebCache copies, the mail store index, the Recycle
Bin note, carving with output_identity) and the review fixes since stable-20261215. Since mcp-stable-20261215: round
r1216's server items (column names, max_cell_chars per column, ready calls, the mail message cut, unpaired USB volumes,
XP settings searches, where_range_seen, the inner image's index calls, and the rest), the adoptions of those cdexp
changes, the deleted marker on find and ls, and `cdexp_carve`. **Carving is off in this pair:** refused unless the
examiner sets `CDEXP_MCP_CARVE=1`, since the Codex review of carving (security-reviews 20261215T2337Z, "needs
changes") is open; its MCP item (the request logged before the POST) is fixed in this commit and relayed for checking
(1dbf750); its other items are cdexp's or the owner's.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, cdexp pinned at b94497f7, the checkout clean at 94bea7d, its own `--basetemp`) | 1 | 7,730 passed, 0 failed, 39 skipped (exit 0) | 7 min 26 s |
| Windows 11 x64 (a fresh worktree at 94bea7d after `uv sync --frozen` and the cdexp test checkout at stable-20261215b, its signature good; porcelain empty before and after; `--basetemp` a fresh child outside AppData; both commits in the report header) | 1 | 7,682 passed, 0 failed, 87 skipped (one fewer than before: the uncell comparison runs; test_carve's 23 all ran, its live PhotoRec test too), exit 0; 7,769 collected, as on the Mac | 30 min 5 s |
| Windows 11 ARM64 (RTX, a clean worktree detached at the tag after `uv sync --frozen` and a clean cdexp test checkout at stable-20261215b, porcelain empty after; `--basetemp` a fresh child of a protected base outside AppData; CDEXP_PHOTOREC naming PhotoRec for Windows (TestDisk 7.3-WIP); both commits in the report header) | 2 | 7,685 passed, 0 failed, 84 skipped (one fewer than before: the uncell comparison runs), exit 0; 7,769 collected; test_carve's 23 all ran, its live PhotoRec test too; both tags' signatures good, against its own trusted signers file | 16 min 17 s |
| Linux ARM64 (ZGX, a fresh detached worktree at the tag after `uv sync --frozen`, removed after; the cdexp test checkout at b94497f7, back on main after; `--basetemp` absent under a 0700 parent; both commits in the report header) | 2 | 7,723 passed, 0 failed, 46 skipped (all Windows- or macOS-only), exit 0; 7,769 collected; test_carve's 23 all ran (PhotoRec 7.1 on the path); both tags' signatures good | 8 min 8 s |

Deployed: macOS (this Mac's own registration, the owner's pop-up here; from the 20261215 pair): both tags good against
this repository's release/allowed_signers; no newer stable tag; no lock change since the last pair; both checkouts clean
before and after; the old servers (two and a cdexp gui) stopped by their executable's path, none left; cdexp-stable from
the lock with hashes (binary wheels only), pip check clean, 0.1.1.dev0+gb94497f7; mcp-stable `uv sync --frozen`;
registration unchanged, Connected; doctor exit 0 (22 ok, 2 missing: unrar, OpenZFS's dRAID maps; 1 warning: 18.3 GiB
free under the cache); server_info cdexp b94497f7 and mcp_server {tag mcp-stable-20261215b, commit 94bea7d0, dirty
false}, from the server the client started again on its next call. No export check (export is off here).
Linux ARM64 (ZGX, the owner's pop-up there): both tags good; no lock change; cdexp 0.1.1.dev0+gb94497f7, both
checkouts clean; doctor 25 ok, 0 missing, 0 warnings; one server process after a restart by pkill; server_info cdexp
b94497f7 and mcp_server {tag mcp-stable-20261215b, commit 94bea7d0, dirty false}; an export from the ext4 fixture
verified, 2 of 2 (SHA-256 and SHA-384 recomputed equal), folders 0700 and files 0600.
Windows 11 x64 (the owner's pop-up there): both tags good; the 4 live server processes stopped by executable path, none
left; cdexp-stable from the lock with hashes, no debris, 0.1.1.dev0+gb94497f7; mcp-stable `uv sync --frozen`; the first
cdexp_server_info call after both installs started the server on the new pair (no `/mcp`), Connected; doctor exit 0
(23 ok, 2 missing, 0 warnings); an export verified, 1 of 1 (the same SHA-256 as earlier deploys).
Windows 11 ARM64 (RTX, the owner's pop-up there, after the pause): both tags good against its own signers file; both
checkouts detached at the tags, clean; cdexp from the lock with hashes, mcp `uv sync --frozen`; the old servers stopped by
executable path; doctor exit 0 (20 ok, 2 missing optional, 0 warnings); server_info cdexp b94497f7 and mcp_server {tag
mcp-stable-20261215b, commit 94bea7d0, dirty false}; an export from the win-traps fixture verified, 1 of 1 (the same
SHA-256 as earlier deploys). The fleet is on this pair.

### mcp-stable-20261215: 8a16e09 (named 2026-12-15)

cdexp: `stable-20261215` (b5d092d2f50ec0548a70d7d8cbe32801912ad555, tag object 931cd76b): round r1215's cdexp answers
(forte-agent's wording, grep's progress and cancel, STORE#IDENTIFIER with a long store path, clock_corrected on evtx and
prefetch), the claims audit and ci's steps. Not in it: "message repeated" folding works only from c24ae209 (this
server's text-logs help does not claim it), and the engineering review's cdexp fixes (after b5d092d2). Since
mcp-stable-20261214b: round r1215's server items (1-8, 10-12), the `_display` form for names with hidden characters
and its three security-review fixes, the engineering review's MCP findings (D-908, D-308, D-1005, D-205, D-906, D-913,
D-914, D-904, D-302, D-901, D-912, D-915, D-916, D-902, D-905, D-911) and the PDF and regex-guard follow-ups.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, cdexp pinned at b5d092d2, the checkout clean at 8a16e09, its own `--basetemp`) | 1 | 7,637 passed, 0 failed, 40 skipped (exit 0) | 9 min 4 s |
| Windows 11 x64 (a fresh worktree at 8a16e09 after `uv sync --frozen` and the cdexp test checkout at stable-20261215; porcelain empty before and after; `--basetemp` a fresh child outside AppData; both commits in the report header) | 1 | 7,589 passed, 0 failed, 88 skipped (the reasons as before, plus the uncell comparison's skip: f1a1c650 is not in b5d092d2), exit 0; 7,677 collected, as on the Mac | 30 min 2 s |
| Windows 11 ARM64 (RTX, a clean worktree detached at the tag after `uv sync --frozen` and a clean cdexp test checkout detached at stable-20261215, porcelain empty after; `--basetemp` a fresh child of a protected base outside AppData; both commits in the report header) | 2 | 7,592 passed, 0 failed, 85 skipped (84 as before, plus the uncell comparison), exit 0; 7,677 collected; both tags' signatures good, against its own trusted signers file | 14 min 56 s |
| Linux ARM64 (ZGX, a fresh detached worktree at the tag after `uv sync --frozen`, removed after; the cdexp test checkout at b5d092d2, back on main after; `--basetemp` absent under a 0700 parent; both commits in the report header) | 2 | 7,630 passed, 0 failed, 47 skipped (the 46 Windows- or macOS-only, and the uncell comparison), exit 0; 7,677 collected; both tags' signatures good, against an allowed_signers kept outside every checkout | 7 min 57 s |

Deployed: macOS (this Mac's own registration, the owner's pop-up here; from the 20261214 pair): both tags good against
this repository's release/allowed_signers; no newer stable tag since the approval; both checkouts clean before and
after; the old server processes (two servers and a cdexp gui) stopped by their executable's path, none left;
cdexp-stable from the lock with hashes (binary wheels only; exit 0, pip check clean, 0.1.1.dev0+gb5d092d2), mcp-stable
`uv sync --frozen`; registration unchanged, Connected; doctor exit 0 (22 ok, 2 missing: unrar, OpenZFS's dRAID maps;
1 warning: 16.8 GiB free under the cache); server_info cdexp b5d092d2 and mcp_server {tag mcp-stable-20261215, commit
8a16e098, dirty false}, from a server the client started again on its next call; cdexp_list_disks answered with the
owner's saved disks. No export check: export is not turned on in this Mac's registration.
Linux ARM64 (ZGX, the owner's pop-up there; no newer stable tag at deploy time): both tags good against the
allowed_signers kept outside every checkout; no lock changes; cdexp 0.1.1.dev0+gb5d092d2, both checkouts clean;
doctor 25 ok, 0 missing, 0 warnings; registration unchanged; one server process after the restart by pkill;
server_info cdexp b5d092d2 and mcp_server {tag mcp-stable-20261215, commit 8a16e098, dirty false}; an export from the
ext4 fixture verified, 2 of 2 (SHA-256 and the provenance's SHA-384 recomputed equal), folders 0700 and files 0600.
Windows 11 x64 (the owner's pop-up there): both tags good; no live stable processes to stop; both checkouts clean
before; cdexp-stable from the lock with hashes (binary wheels only), no debris, 0.1.1.dev0+gb5d092d2; mcp-stable
`uv sync --frozen`; Connected; doctor exit 0 (23 ok, 2 missing, 0 warnings); server_info cdexp b5d092d2 and mcp_server
{tag mcp-stable-20261215, commit 8a16e098, dirty false}; an export verified, 1 of 1 (the same SHA-256 as earlier deploys).
Windows 11 ARM64 (RTX, the owner's pop-up there, after both tier-2 passes): both tags good against its own trusted
signers file; both checkouts detached at the tags, clean; cdexp from the lock with hashes, mcp `uv sync --frozen`; the
old servers stopped by executable path, the client restarting the server; doctor exit 0 (20 ok, 2 missing optional, 0
warnings); server_info cdexp b5d092d2 and mcp_server {tag mcp-stable-20261215, commit 8a16e098, dirty false}; an
export from the win-traps fixture verified, 1 of 1 (the same SHA-256 as earlier deploys). The fleet is on this pair.

### mcp-stable-20261214b: 3218f4d (named 2026-12-14)

cdexp: `stable-20261214b` (131d72eb4287a1c8df7f20321f8ab7e04b5c716a, tag object c36ae294): stable-20261214 plus cdexp's
Python 3.11 fixes (two f-strings that were syntax errors there, and values after options) and requires-python below
3.15; its locks unchanged. The server's code is mcp-stable-20261214's (3218f4d): only the cdexp it is paired with
changes. On the fleet's Python 3.13 and 3.14 nothing the server calls behaves differently.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, cdexp pinned at 131d72eb, the checkout clean, code at 3218f4d, its own `--basetemp`) | 1 | 7,463 passed, 0 failed, 39 skipped (exit 0) | 9 min 43 s |
| Windows 11 x64 (a fresh worktree at 3218f4d after `uv sync --frozen` and the cdexp test checkout at stable-20261214b, tag verified; porcelain empty before and after; `--basetemp` a fresh child outside the profile; both commits in the report header) | 1 | 7,415 passed, 0 failed, 87 skipped (the same reasons as at 12cb3eec), exit 0 | 29 min 52 s |
| Windows 11 ARM64 (RTX, a clean worktree detached at the tag after `uv sync --frozen` and a clean cdexp test checkout detached at stable-20261214b, porcelain empty after; `--basetemp` a fresh child of a protected base outside AppData; both commits in the report header) | 2 | 7,418 passed, 0 failed, 84 skipped (as for mcp-stable-20261214), exit 0; both tags' signatures good, against its own trusted signers file | 15 min 18 s |
| Linux ARM64 (ZGX, a fresh detached worktree at the tag after `uv sync --frozen`, removed after; the cdexp test checkout clean at 131d72eb; `--basetemp` absent under a 0700 parent, removed after; both commits in the report header) | 2 | 7,456 passed, 0 failed, 46 skipped (all Windows- or macOS-only), exit 0; both tags' signatures good, against an allowed_signers kept outside every checkout | 7 min 55 s |

Deployed: Windows 11 x64 (the owner's pop-up there): both tags good (mcp-stable-20261214b b1d4c00c to 3218f4d9,
stable-20261214b c36ae294 to 131d72eb); no live stable processes to stop; cdexp-stable from the lock with hashes
(0.1.1.dev0+g131d72eb), mcp-stable `uv sync --frozen`, all trees clean; registration Connected; doctor exit 0 (23 ok, 2
missing, 0 warnings); server_info cdexp 131d72eb and mcp_server {tag mcp-stable-20261214b, commit 3218f4d9, dirty
false}; an export from the ext4 fixture verified, 1 of 1. Linux ARM64 (ZGX, the owner's pop-up there, the restart by
pkill included; no newer stable tag since the approval): both tags good; cdexp's only change is pyproject's
requires-python (below 3.15), its lock unchanged (the venv is 3.14); cdexp from the lock with hashes
(0.1.1.dev0+g131d72eb), mcp `uv sync --frozen`, both trees clean; doctor 23 ok, 2 missing (aws, gcloud), 0 warnings;
registration unchanged, Connected; one server process after the restart; server_info cdexp 131d72eb and mcp_server
{tag mcp-stable-20261214b, commit 3218f4d9, dirty false} (the tag named is 20261214b though 20261214 names the same
commit); an export from the linux-ext4 fixture verified, 2 of 2 (SHA-256 and the provenance's SHA-384 recomputed
equal), folders 0700 and files 0600.

### mcp-stable-20261214: 3218f4d (named 2026-12-14)

cdexp: `stable-20261214` (12cb3eecaad3c0558f9cbc2edd1546381434d3b6, tag object 0e69b809), a new pairing carrying all
of round r1214's cdexp work (5360b1aa, the text-logs collapse, the clock-changes steps, 80553f2e's mail-message-store,
0a01f1ac), PST high encryption, and a5b04b7e (the GUI opens multi-disk sources whose paths have spaces). Named at the
owner's choice by pop-up ("Pair a new stable"). Since mcp-stable-20261213b: round r1214's server items (1: a job's long
notes named once on later pages, and find and ls pages pointing at rows_as table; 2: the packages offer's whole-history
reason; 4: column aliases; 5: older_first and labels cover, a clock-changes job read through its large_jumps, the
mail bodies' stores note; 7: an offset another filter's page gave; 8: the XP address read; 9 and 10: a diff's side
order and older_first_call; 11: the ext slack pointer at a running or new ext-deleted run; 12: the wide paths named;
13: clock-changes' affected windows). The commits after 3218f4d change docs/stable-builds.md only.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, cdexp pinned at 12cb3eec, the checkout clean at 3218f4d, its own `--basetemp`) | 1 | 7,463 passed, 0 failed, 39 skipped (exit 0) | 13 min 31 s |
| Windows 11 x64 (a fresh worktree at 3218f4d after `uv sync --frozen` and the cdexp test checkout at stable-20261214, tag verified; porcelain empty before and after; `--basetemp` a fresh child outside the profile; both commits in the report header) | 1 | 7,415 passed, 0 failed, 87 skipped (the same reasons as at 514bab7); 7,502 collected, as on the Mac; its wrapper did not capture pytest's exit code | 30 min 34 s |
| Windows 11 ARM64 (RTX, a clean worktree detached at the tag after `uv sync --frozen` and a clean cdexp test checkout detached at stable-20261214, porcelain empty after; `--basetemp` a fresh child of a protected base outside AppData; both commits in the report header) | 2 | 7,418 passed, 0 failed, 84 skipped (as for mcp-stable-20261213b), exit 0; 7,502 collected; both tags' signatures good, against its own trusted signers file | 15 min 35 s |
| Linux ARM64 (ZGX, a fresh detached worktree at the tag after `uv sync --frozen`, removed after; the cdexp test checkout clean at 12cb3eec; `--basetemp` absent under a 0700 parent, removed after; both commits in the report header) | 2 | 7,456 passed, 0 failed, 46 skipped (all Windows- or macOS-only), exit 0; 7,502 collected; both tags' signatures good, against an allowed_signers kept outside every checkout | 7 min 48 s |

Deployed: Windows 11 x64 (2026-12-14 15:10, the owner's pop-up there): both tags good (mcp-stable-20261214 d4d6cc3f
to 3218f4d9, stable-20261214 0e69b809 to 12cb3eec); the four live stable processes stopped; cdexp-stable from the
lock with hashes (0.1.1.dev0+g12cb3eec), mcp-stable `uv sync --frozen`, both trees clean; registration unchanged,
Connected; doctor exit 0 (23 ok, 2 missing, 0 warnings); server_info cdexp 12cb3eec and mcp_server {tag
mcp-stable-20261214, commit 3218f4d9, dirty false}; an export from the ext4 fixture verified, 1 of 1 (a second run of
the check script by mistake was refused, its folder already existing, and changed nothing). Linux ARM64 (ZGX, the owner's pop-up there, the
restart by pkill included; no newer stable tag since the approval): both tags good; cdexp's lock change since 04bf731d
only drops entries for Python below 3.11 (the venv is 3.14), no MCP lock changes; cdexp from the lock with hashes
(0.1.1.dev0+g12cb3eec), mcp `uv sync --frozen`, both trees clean; doctor 23 ok, 2 missing (aws, gcloud), 0 warnings;
registration unchanged, Connected; one server process after the restart; server_info cdexp 12cb3eec and mcp_server {tag
mcp-stable-20261214, commit 3218f4d9, dirty false}; an export from the linux-ext4 fixture verified, 2 of 2 (SHA-256 and
the provenance's SHA-384 recomputed equal), folders 0700 and files 0600. Windows 11 ARM64 (RTX, the owner's pop-up
there, after both tier-2 passes): both tags good against its own trusted signers file; both checkouts detached at the
tags, clean; cdexp from the lock with hashes, mcp `uv sync --frozen`; the old servers stopped by executable path, the
client restarting the server by itself; doctor exit 0 (20 ok, 2 missing, 0 warnings, 3 not on this platform);
server_info cdexp 12cb3eec and mcp_server {tag mcp-stable-20261214, commit 3218f4d9, dirty false}; an export from the
win-traps fixture verified, 1 of 1 (the same SHA-256 as at the 20261213b deploy). macOS (this Mac's own registration, the owner's pop-up here; it
had stayed on mcp-stable-20261204b and stable-20261204b): both tags good against this repository's
release/allowed_signers (fingerprint checked); both checkouts clean before and after; the five old server processes
stopped by their executable's path, none left; cdexp-stable from the lock with hashes (exit 0, pip check clean,
0.1.1.dev0+g12cb3eec), mcp-stable `uv sync --frozen` (one package changed: opentelemetry-api 1.46.1); registration
unchanged, Connected; doctor exit 0 (22 ok, 2 missing: unrar, OpenZFS's dRAID maps; 1 warning: the venv's Python
3.13.2, where 3.13.6 or later ends a damaged tar header's listing instead of looping); server_info cdexp 12cb3eec and
mcp_server {tag mcp-stable-20261214, commit 3218f4d9, dirty false}, from a server the client started again on its next
call; cdexp_list_disks answered with the owner's saved disks. No export check: export is not turned on in this Mac's
registration. The fleet, this Mac included, is on this pair. Then (the owner's pop-up in Cloud Disk Explorer (Mac)'s
session) cdexp-stable's venv was rebuilt on Python 3.13.9 (MacPorts) from the lock with hashes, the checkout still at
the tag, the old venv kept aside for rollback; doctor 23 ok, 2 missing, 0 warnings. This server, stopped for the
rebuild, started again on its next call: server_info cdexp 12cb3eec and mcp_server {tag mcp-stable-20261214, commit
3218f4d9, dirty false}, its cdexp gui on the new venv's Python 3.13.9, cdexp_list_disks answered, Connected.

### mcp-stable-20261213b: 514bab7 (named 2026-12-13)

cdexp: `stable-20261213b` (04bf731db53c68dd483b4140fb55ad6607e10074), a new pairing: cdexp's Outlook mail fix (from
f7d61f42 to before 04bf731d, mail dropped every live message of a PST or OST read by libpff; every named stable up to
stable-20261213 has it), PST version 23's encrypted unused space, and diff-root's image sizes (f8def56e). Named at the
owner's choice by pop-up. Since mcp-stable-20261213: round r1212's last server items (doc-meta's by_content call, the
Prefetch and archive pointers, check-image's verdict first, zone_changed, truncated_by, explorer's user and key,
where_columns_filled, the hashed into_images gate on diff-root-images) and a guard that counts a mail job's
"PATH: None" notes (mail_rows_lost_notes). The two commits after 514bab7 change docs/stable-builds.md only.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, cdexp pinned at 04bf731d, the checkout clean at 514bab7, its own `--basetemp`) | 1 | 7,413 passed, 0 failed, 39 skipped | 11 min 44 s |
| Windows 11 x64 (a fresh worktree at 514bab7 after `uv sync --frozen` and the cdexp test checkout at stable-20261213b, porcelain empty before and after; `--basetemp` an absent child of a private runs folder; both commits in the report header) | 1 | 7,365 passed, 0 failed, 87 skipped (the same 15 groups as mcp-stable-20261213's); 7,452 collected, as on the Mac | 27 min 14 s |
| Windows 11 ARM64 (RTX, a clean worktree detached at the tag after `uv sync --frozen` and a clean cdexp test checkout at stable-20261213b, porcelain empty after; `--basetemp` a fresh child of a protected base) | 2 | 7,368 passed, 0 failed, 84 skipped (as for mcp-stable-20261213); both tags' signatures good, against its own trusted signers file | 15 min 31 s |
| Linux ARM64 (ZGX, a fresh detached worktree at the tag after `uv sync --frozen`, removed after; the cdexp test checkout clean at 04bf731d; `--basetemp` absent under a 0700 parent, removed after; both commits in the report header) | 2 | 7,406 passed, 0 failed, 46 skipped (all Windows- or macOS-only); both tags' signatures good, against an allowed_signers kept outside every checkout | 7 min 57 s |

Deployed: Linux ARM64 (ZGX, the owner's pop-up there, the restart by pkill included; no newer stable tag since the
approval): both tags good (04bf731d, 514bab76); no lock changes; cdexp from the lock with hashes
(0.1.1.dev0+g04bf731d), mcp `uv sync --frozen`, both trees clean; doctor 23 ok, 2 missing (aws, gcloud), 0 warnings;
registration unchanged, Connected; one server process after the restart; server_info cdexp 04bf731d and mcp_server {tag
mcp-stable-20261213b, commit 514bab76, dirty false}; an export from the linux-ext4 fixture verified, 2 of 2 (SHA-256
and the provenance's SHA-384 recomputed equal), folders 0700 and files 0600. Windows 11 x64 (the owner's pop-up here
and there): both tags good, re-verified just before install; the four live stable processes stopped (none left);
cdexp-stable from the lock with hashes (0.1.1.dev0+g04bf731d), mcp-stable `uv sync --frozen`, both trees clean;
registration unchanged, Connected; doctor exit 0 (23 ok, 2 missing: aws, OpenZFS's dRAID maps); server_info cdexp
04bf731d and mcp_server {tag mcp-stable-20261213b, commit 514bab76, dirty false}; an export outside AppData verified,
1 of 1 (sha256 and sha384 as at earlier deploys). Windows 11 ARM64 (RTX, the owner's pop-up there): both tags good
against its own trusted signers file; both checkouts detached at the tags, clean; cdexp from the lock with hashes, mcp
`uv sync --frozen`; the old servers stopped by executable path; doctor exit 0 (20 ok, 2 missing, 0 warnings, 3 not on
this platform, as before); server_info cdexp 04bf731d and mcp_server {tag mcp-stable-20261213b, commit 514bab76, dirty
false}; an export from the win-traps fixture verified, 1 of 1. The fleet is on this pair.

### mcp-stable-20261213: da45328 (named 2026-12-13)

cdexp: `stable-20261213` (126445a53b3419d1e260db885c7fb9ae2ef1a7e1), a new pairing carrying all of round r1212's cdexp
work (ext-deleted exclude and earlier_files, clock-changes' also_in and affected windows, packages and webapps'
removed packages, Linux system findings, persistence's coverage note, Outlook Express owners from the user's accounts,
recovered mail identifiers unused@N, chat identities). Named at the owner's choice by pop-up ("pair now"). Since
mcp-stable-20261212: round r1212's server fixes (shorter pages, notes once per job, the XP address rows, ext slack
pointers, mail bodies for recovered messages, lnk routine kinds, renamed UDF folders, the grep pointer, distinct's
first and last times, and the adoptions above).

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, cdexp pinned at 126445a5, the checkout clean at da45328, its own `--basetemp`) | 1 | 7,367 passed, 0 failed, 39 skipped | 7 min 17 s |
| Windows 11 x64 (a fresh worktree at da45328 after `uv sync --frozen` and the cdexp test checkout at stable-20261213, porcelain empty before and after; `--basetemp` an absent child of a private runs folder; both commits in the report header) | 1 | 7,319 passed, 0 failed, 87 skipped (15 file and reason groups, the same as mcp-stable-20261212's) | 26 min 35 s |
| Windows 11 ARM64 (RTX, CPython 3.13.18, a clean worktree detached at the tag after `uv sync --frozen` and a clean cdexp test checkout at stable-20261213, porcelain empty before and after; `--basetemp` an absent child of a protected base outside the profile; both commits in the report header) | 2 | 7,322 passed, 0 failed, 0 errors, 84 skipped (the same kinds as mcp-stable-20261212's); both tags' signatures good, against its own trusted signers file | 16 min 27 s |
| Linux ARM64 (ZGX, a fresh detached worktree at the tag after `uv sync --frozen`, removed after; the cdexp test checkout clean at 126445a5; `--basetemp` absent under a 0700 parent, removed after; both commits in the report header) | 2 | 7,360 passed, 0 failed, 46 skipped (all Windows- or macOS-only); both tags' signatures good, checked against an allowed_signers kept outside every checkout | 7 min 55 s |

Deployed (the owner's choice by pop-up here, 2026-12-13: x64 and Linux now, RTX after its run). Linux ARM64 (ZGX, the
owner's pop-up there, the restart by pkill included; no newer stable tag since the approval): both tags good (126445a5,
da45328); no lock changes; cdexp from the lock with hashes (0.1.1.dev0+g126445a5), mcp `uv sync --frozen`, both trees
clean; doctor 23 ok, 2 missing (aws, gcloud), 0 warnings; registration unchanged, Connected; one server process after
the restart; server_info cdexp 126445a5 and mcp_server {tag mcp-stable-20261213, commit da45328, dirty false}; an export
from the linux-ext4 fixture verified, 2 of 2 (SHA-256 and the provenance's SHA-384 recomputed equal), folders 0700 and
files 0600. Windows 11 x64 (the owner's pop-up there): both tags good, re-verified just before install; the four live
stable processes stopped (none left); cdexp-stable from the lock with hashes (0.1.1.dev0+g126445a5), mcp-stable
`uv sync --frozen`, both trees clean; registration unchanged, Connected; doctor exit 0 (23 ok, 2 missing: aws, OpenZFS's
dRAID maps); server_info cdexp 126445a5 and mcp_server {tag mcp-stable-20261213, commit da45328, dirty false}; an export
outside AppData verified, 1 of 1 (sha256 and sha384 as at earlier deploys). Windows 11 ARM64 (RTX): not deployed, the
owner's choice by pop-up there after its tier 2 passed: wait for the pair with cdexp's Outlook mail fix (04bf731d; every
named stable to this one drops a PST's or OST's live messages); RTX stays on the stable-20261212 pair.

### mcp-stable-20261212: d639f63 (named 2026-12-12)

cdexp: `stable-20261212` (d6a6b10d39ac51b722b241d98a51dc48e797e0f9), a new pairing (ZFS dRAID, a timestamp with a seal,
SHA-384 in Postgres hash sets, recycle-bin's other_names, the fixed-text key refusal). Named at the owner's choice by
pop-up. Since mcp-stable-20261211d: the recycle-bin help names other_names; documentation. cdexp_unlock's image_keyfile
was run end to end on this cdexp (macOS, MCP e5c5bf0, the same unlock code): the Codex lead VERIFIED it, no observed
disclosure on the checked surfaces, the stderr and case-record zero counts attested and not independently rechecked.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, cdexp pinned at d6a6b10d, the checkout clean, its own `--basetemp`) | 1 | 7,291 passed, 0 failed, 39 skipped | 7 min 18 s |
| Windows 11 x64 (CPython 3.13.14, a fresh worktree at d639f63 and the cdexp test checkout at stable-20261212, porcelain empty before and after; `--basetemp` an absent child of a private runs folder) | 1 | 7,243 passed, 0 failed, 87 skipped (the same platform set); the same 7,330 collected | 22 min 18 s |
| Windows 11 ARM64 (RTX, CPython 3.13.18, a clean worktree detached at the tag and a clean cdexp test checkout at stable-20261212, porcelain empty before and after; `--basetemp` an absent child of a protected base outside the profile) | 2 | 7,246 passed, 0 failed, 0 errors, 84 skipped; the tag's signature good | 19 min 50 s |
| Linux ARM64 (ZGX, a fresh detached worktree at the tag, the cdexp test checkout clean at stable-20261212; `--basetemp` absent, under a 0700 parent) | 2 | 7,284 passed, 0 failed, 46 skipped (all Windows- or macOS-only); both tags' signatures good | 7 min 55 s |

Deployed (the owner's approval of cdexp stable-20261212, confirmed by pop-up on each host to cover this pair):
Windows 11 x64: both tags good; four stable processes stopped by executable path (none left); cdexp-stable from
requirements.lock with hashes (cdexp 0.1.1.dev0+gd6a6b10d), mcp-stable `uv sync --frozen`, both trees clean; doctor
exit 0 (23 ok, 2 missing: aws, and OpenZFS's dRAID maps, cdexp's new check); registration unchanged; server_info
cdexp d6a6b10d and mcp_server {tag mcp-stable-20261212, commit d639f63, dirty false}; an export outside AppData
verified, 1 of 1 (sha256 and sha384 as at earlier deploys). Linux ARM64 (ZGX, the owner's pop-up there, the restart included): both tags good; no
lock change; cdexp from requirements.lock with hashes (0.1.1.dev0+gd6a6b10d), mcp-stable `uv sync --frozen`, both trees
clean; doctor 23 ok, 2 missing (aws, gcloud), OpenZFS's dRAID maps found; registration unchanged; the server restarted by
its executable path and respawned; server_info as on x64; an export verified, 2 of 2, sha384 equal to an independent
hash, folders 0700 and files 0600. Windows 11 ARM64 (RTX, the owner's pop-up there): both tags good; four
servers stopped by executable path; cdexp-stable reinstalled from requirements.lock with hashes (the lock unchanged),
mcp-stable `uv sync --frozen`, both checkouts clean; doctor exit 0, 19 ok, 3 missing (the third OpenZFS's dRAID maps,
which this host's setup does not name), 3 not on this platform; registration unchanged; after the owner's /mcp,
server_info cdexp d6a6b10d and mcp_server {tag mcp-stable-20261212, commit d639f63, dirty false}; an export verified, 1
of 1, its manifest with sha384. All three hosts run the pair stable-20261212 and mcp-stable-20261212.

### mcp-stable-20261211d: 0beafbc (named 2026-12-11)

cdexp: `stable-20261211b` (14dd905bd71ea39bdb330954204130eac40b9327), a new pairing: cdexp's evidence seal and kind
crypto-inventory. Named at the owner's choice (by pop-up: the Codex lead's review first). The Codex lead VERIFIED
2a269b9's seal-name refusal (a range export's file may not take the name cdexp keeps for a manifest's seal) and
adc7737's cdexp_unlock image_keyfile for the implemented path; a real 1Password-to-cdexp unlock with a synthetic key
is still unverified (one consenting run on the Mac was not approved in its dialog and read no key). Its two notes are
in 0beafbc (a strict base64 check before any POST; the seal names in the server-level bad-names test). Also since
mcp-stable-20261211c: search_files' probe skips a known_bad file; kind crypto-inventory.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, cdexp pinned at 14dd905b, its own `--basetemp`) | 1 | 7,290 passed, 0 failed, 39 skipped | 7 min 11 s |
| Windows 11 x64 (a fresh worktree at 0beafbc and the cdexp test checkout at stable-20261211b, porcelain empty before and after; `--basetemp` an absent child of a private runs folder) | 1 | 7,242 passed, 0 failed, 87 skipped (the same platform set); the same 7,329 collected | 22 min 51 s |
| Windows 11 ARM64 (RTX, CPython 3.13.18, a clean worktree detached at the tag and a clean cdexp test checkout at stable-20261211b, porcelain empty before and after; `--basetemp` an absent child of a protected base outside the profile) | 2 | 7,245 passed, 0 failed, 0 errors, 84 skipped; the tag's signature good | 19 min 35 s |
| Linux ARM64 (ZGX, a fresh detached worktree at the tag, the cdexp test checkout clean at stable-20261211b; `--basetemp` absent, under a 0700 parent) | 2 | 7,283 passed, 0 failed, 46 skipped (all Windows- or macOS-only); both tags' signatures good | 8 min 2 s |

Deployed (the owner's decision by pop-up, 2026-12-12, on all three hosts, with cdexp stable-20261211b): Windows 11
x64: both tags good; the stable checkouts' servers stopped by executable path (none left); cdexp-stable from
requirements.lock with hashes and wheels only (cdexp 0.1.1.dev0+g14dd905b), mcp-stable `uv sync --frozen`; doctor exit 0
(23 ok, 1 missing: aws); registration unchanged; server_info cdexp commit 14dd905b and mcp_server {tag
mcp-stable-20261211d, commit 0beafbc, dirty false}; an export (its root outside AppData) verified, 1 of 1, the manifest's
sha384 equal to the file record's and to an independent hash. Linux ARM64 (ZGX): both tags good; no lock change; cdexp
installed from requirements.lock with hashes and wheels only, mcp-stable `uv sync --frozen`; doctor 22 ok, 2 missing
(aws, gcloud); registration unchanged; the server restarted by its executable path (the owner's practice there) and
respawned by Claude Code; server_info as on x64; an export verified, 2 of 2, sha384 equal to an independent hash,
folders 0700 and files 0600. Windows 11 ARM64 (RTX): both tags good; the four servers under
the stable checkouts stopped by executable path; cdexp-stable reinstalled from requirements.lock with hashes and wheels
only (the lock unchanged since stable-20261211), mcp-stable `uv sync --frozen`, both checkouts clean after; doctor 19 ok,
2 missing, 3 not on this platform, exit 0; registration unchanged; after the owner's /mcp, server_info as above; an export
verified, 1 of 1. All three hosts run the pair stable-20261211b and mcp-stable-20261211d.

### mcp-stable-20261211c: 90cd301 (named 2026-12-11)

cdexp: `stable-20261211` (2f96828c3a7c5e182abf3f524c139cec81c4dd83), the pair already deployed. Named at the owner's
request. Its changes since mcp-stable-20261211b (the owner's backlog picks) touch no export path, output placement,
manifest interpretation, private-root control or paired cdexp, so Codex's conditions on 2aec959 and 0e801c2 call for
no new review: a superseded job's own flags left out of cdexp_flagged's flagged (1ffc297), an unread mail job naming
the read mail-diff that compared it (b651e9c), and the Linux checks on a Linux root on ZFS (90cd301).

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, cdexp pinned at 2f96828c) | 1 | 7,273 passed, 0 failed, 39 skipped | 7 min 12 s |
| Windows 11 x64 (CPython 3.13.14, a fresh worktree at 90cd301 and the cdexp test checkout at stable-20261211, porcelain empty before and after; `--basetemp` an absent child of a private runs folder) | 1 | 7,225 passed, 0 failed, 87 skipped (the same platform set); the same 7,312 collected | 20 min 50 s |
| Windows 11 ARM64 (RTX, CPython 3.13.18, a clean worktree detached at the tag and a clean cdexp test checkout at stable-20261211, porcelain empty before and after; `--basetemp` an absent child of a protected base outside the profile) | 2 | 7,228 passed, 0 failed, 0 errors, 84 skipped; the tag's signature good | 19 min 45 s |
| Linux ARM64 (ZGX, Python 3.13.14, a new detached worktree at the tag, the cdexp test checkout clean at stable-20261211; `--basetemp` absent, under a 0700 parent) | 2 | 7,266 passed, 0 failed, 46 skipped (all Windows- or macOS-only); both tags' signatures good | 8 min 3 s |

Deployed (the owner's decision by pop-up, 2026-12-11, on all three hosts; cdexp stays at stable-20261211): Windows 11
x64: both tags good (cdexp-stable at 2f96828c, porcelain empty); the mcp-stable servers stopped by executable path (none
left); mcp-stable at 90cd301, porcelain empty, `uv sync --frozen` exit 0; registration unchanged; doctor exit 0 (21 ok, 3
missing: az, aws, gcloud); server_info mcp_server {tag mcp-stable-20261211c, commit 90cd301, dirty false}, cdexp commit
2f96828c, dirty false; an export (its root outside AppData) verified, 1 of 1, its manifest's sha384 equal to the file
record's. Windows 11 ARM64 (RTX): the tag good; the two servers under the stable checkouts
stopped by executable path; mcp-stable at 90cd301, `uv sync --frozen` exit 0, both stable checkouts clean after;
cdexp-stable untouched at stable-20261211, its doctor 18 ok, 2 missing, 1 warning, 3 not on this platform; registration
unchanged; after the owner's /mcp, server_info mcp_server {tag mcp-stable-20261211c, commit 90cd301, dirty false}, cdexp
commit 2f96828c, dirty false; an export verified, 1 of 1. Linux ARM64 (ZGX): the tag good; `uv sync --frozen` (no lock change); cdexp
unchanged at 2f96828c, doctor 22 ok, 2 missing (aws, gcloud); registration unchanged; the old server stopped by its
executable path (with the owner's OK) and respawned by Claude Code on the next call; server_info mcp_server {tag
mcp-stable-20261211c, commit 90cd301, dirty false}, cdexp commit 2f96828c, dirty false; an export verified, 2 of 2, the
folder held by cdexp, the manifest's sha384 column and the file records' sha384 equal to an independent hash, folders
0700 and files 0600. All three hosts run the pair stable-20261211 and mcp-stable-20261211c.

### mcp-stable-20261211b: be80dcf (named 2026-12-11)

cdexp: `stable-20261211` (2f96828c3a7c5e182abf3f524c139cec81c4dd83), its signature verified here and on x64. be80dcf's
src and tests are 0e801c2's (the commits since are documentation). The Codex lead cleared 0e801c2 as a stable
candidate for the SHA-384 export delta (20261211T1645Z), SHA-384 manifest verification supported with cdexp 2eb00603
or later: this build is the first to pair with one. Scoped, not a release decision; the H2/H3 limits still apply; any
further change to output placement, manifest interpretation or the paired cdexp needs its own impact review.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, cdexp pinned at 2f96828c, the checkout clean before and after) | 1 | 7,264 passed, 0 failed, 39 skipped (the live manifest-sha384 test ran) | 7 min 17 s |
| Windows 11 x64 (CPython 3.13.14, a clean worktree at be80dcf and a clean cdexp test checkout at stable-20261211, porcelain empty before and after; `--basetemp` an absent child of a private runs folder) | 1 | 7,216 passed, 0 failed, 87 skipped (the same platform set as 2aec959's; the live manifest-sha384 test ran); the same 7,303 collected | 25 min 40 s, alone |
| Windows 11 ARM64 (RTX, CPython 3.13.18, a clean worktree detached at the tag and a clean cdexp test checkout at stable-20261211, porcelain empty before and after; `--basetemp` an absent child of a protected base outside the profile) | 2 | 7,219 passed, 0 failed, 0 errors, 84 skipped (the live manifest-sha384 test ran); the tag's signature good | 18 min 38 s |
| Linux ARM64 (ZGX, Python 3.13.14, a new detached worktree at the tag, the cdexp test checkout clean at stable-20261211; `--basetemp` absent, under a 0700 parent) | 2 | 7,257 passed, 0 failed, 46 skipped (all Windows- or macOS-only; the live manifest-sha384 test ran); both tags' signatures good | 8 min 6 s |

The four hosts' focused checks of 0e801c2 (with Cloud Disk Explorer (Mac) and the review repository): every host passed
against both cdexp 17a5eb9a and 2eb00603, the manifest-sha384 test skipping against 17a5eb9a only.

Has, since mcp-stable-20261211: SHA-384 (an exported file's re-hash, compared wherever the manifest has the column, a
blank cell failing; the file records; cdexp_hash_range and cdexp_export_range), the hashset help's whole-row verdicts.

Deployed (the owner's decision by pop-up, 2026-12-11, on all three hosts, with cdexp stable-20261211): Windows 11 x64:
both tags good; the stable checkouts' servers stopped by executable path; cdexp-stable from requirements.lock with
hashes and wheels only (cdexp 0.1.1.dev0+g2f96828c), mcp-stable `uv sync --frozen` (no lock change); doctor exit 0 (21
ok, 3 missing: az, aws, gcloud); registration unchanged; server_info commit 2f96828c and mcp_server {tag
mcp-stable-20261211b, commit be80dcf, dirty false}, live and in a fresh start; an export verified (1 of 1) whose
manifest carries sha384 (its header's last column) and whose file record's hashes.sha384 equals it and an independent
hashlib.sha384 of the file. The swap worktree untouched. Windows 11 ARM64 (RTX): both tags good; the servers stopped
by executable path; cdexp-stable reinstalled in its venv from requirements.lock (byte-identical to stable-20261204c's)
with hashes and wheels only, mcp-stable `uv sync --frozen`; doctor exit 0 (18 ok, 2 missing, 1 warning); registration
unchanged; after the owner's reconnect, server_info commit 2f96828c and mcp_server {tag mcp-stable-20261211b, commit
be80dcf, dirty false}; an export verified (1 of 1), its manifest's sha384 equal to the file record's. The swap trees and
BASE untouched. Linux ARM64 (ZGX): both tags good; cdexp-stable from requirements.lock with hashes and wheels only,
mcp-stable `uv sync --frozen`; doctor 22 ok, 2 missing (aws, gcloud); registration unchanged; after the owner's
reconnect, server_info commit 2f96828c and mcp_server {tag mcp-stable-20261211b, commit be80dcf, dirty false}, one
server process; an export of a fixture's /etc (2 of 2 verified, the folder held by cdexp), the manifest's header ending
in sha384 and each file record's SHA-384 equal to one recomputed from the written file; files 0600, folders 0700. The
fleet runs this pair on all three hosts.

### mcp-stable-20261211: 2aec959 (named 2026-12-11)

cdexp: `stable-20261204c` (17a5eb9ab9a0e48419399925f335383b8bab216a). The Codex lead cleared 2aec959 with this cdexp as a
stable candidate for the refused-export provenance delta (20261211T0945Z): scoped, not a release decision, and not
extending H2/H3 to same-principal or administrator races. Any further change to the classification, the root-log path,
the private-root controls, the output anchor or the tested cdexp revision needs its own impact review (main's SHA-384
work after 2aec959 is under that review and is not in this build).

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, cdexp pinned at 17a5eb9a) | 1 | 7,256 passed, 0 failed, 39 skipped | 7 min 18 s |
| Windows 11 x64 (CPython 3.13.14, standard user, a clean worktree at 2aec959 and a clean cdexp test checkout at 17a5eb9a, porcelain empty before and after; `--basetemp` an absent child of a private runs folder) | 1 | 7,208 passed, 0 failed, 87 skipped (all platform; the same 7,295 collected) | 23 min 4 s, alone |
| Windows 11 ARM64 (RTX, CPython 3.13.18, a clean worktree detached at the tag and a clean cdexp test checkout at stable-20261204c, porcelain empty before and after; `--basetemp` an absent child of a new protected base outside the profile) | 2 | 7,211 passed, 0 failed, 0 errors, 84 skipped; the tag's signature good | 19 min 30 s |
| Linux ARM64 (ZGX, Python 3.13.14, a new detached worktree at the tag, the cdexp test checkout clean at 17a5eb9a; `--basetemp` absent, under a 0700 parent) | 2 | 7,249 passed, 0 failed, 46 skipped (all Windows- or macOS-only); both tags' signatures good | 8 min 6 s |

The delta checks Codex asked for, at 2aec959 against 17a5eb9a on all four hosts, each with an absent, unique
`--basetemp` child of a protected base and a clean checkout: tests/test_export_refused.py, tests/test_swap_identity.py
and tests/test_response_loss.py (macOS and Linux 26 passed; Windows x64 and ARM64 24 passed, 2 POSIX-mode skips;
test_response_loss against the real cdexp gui on all four), and the server-level step 0 (PASS, 4 of 4 refused, on
all four; the Mac's step0-matrix.json sha256 d83bf8eaaacad4e8200613ed3c06a44c180a63af9da66314fb0193955f33c4ab, the
others with Cloud Disk Explorer (Mac) and the review repository). The Mac's first step 0 at 2aec959 ran in a checkout
holding two untracked files that were not this session's, so it recorded mcp_dirty true and was set aside; the record
above is from a clean worktree.

Has, since mcp-stable-20261210: the swap test's harness merged (tests/manual as verified at 39d1b6c), refused and
unconfirmed exports recorded in the root's provenance log (the Codex reviews of cf11bca and 7254ac5), ZFS earlier
pool states and kind zfs-history, uv.lock's opentelemetry-api 1.46.1 (Dependabot alert 1), and SECURITY.md's H2/H3
section.

Deployed (the owner's decision by pop-up, 2026-12-11, on all three hosts): Windows 11 ARM64 (RTX): both tags good,
the stable checkouts clean; the servers running from them stopped by executable path; `uv sync --frozen` (opentelemetry-api
1.45.1 to 1.46.1, the only change); doctor exit 0 (18 ok, 2 missing, 1 warning); registration unchanged; after the
owner's reconnect, server_info mcp_server {tag mcp-stable-20261211, commit 2aec959, dirty false}; an export verified
(1 of 1). The swap trees and BASE untouched. Windows 11 x64: both tags good; the mcp-stable servers stopped by
executable path; `uv sync --frozen` (opentelemetry-api to 1.46.1, the only change); doctor exit 0 (21 ok, 3 missing:
az, aws, gcloud); registration unchanged; server_info mcp_server {tag mcp-stable-20261211, commit 2aec959, dirty false},
live and in a fresh start; an export (a separate run of the deployed server, its root outside AppData) verified, 1 of 1.
The swap worktree untouched. Linux ARM64 (ZGX): the tag good; `uv sync --frozen` (opentelemetry-api to 1.46.1); doctor
22 ok, 2 missing (aws, gcloud); registration unchanged (the export root the owner chose); 20261210 never went live,
the owner's reconnect went straight to 20261211; server_info mcp_server {tag mcp-stable-20261211, commit 2aec959, dirty
false}, one server process; an export of a fixture's /etc (2 of 2 verified, the folder held by cdexp, files 0600 and
folders 0700), its logs in the folder and the root's; the fixture removed from cdexp's saved sources after.

### mcp-stable-20261210: db3f508 (named 2026-12-10)

cdexp: `stable-20261204c` (17a5eb9ab9a0e48419399925f335383b8bab216a), the same pair as before. Each run's header names
both commits.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, cdexp pinned at 17a5eb9a by tests/pin-cdexp.sh), at 2097fc8 (db3f508 changes only CLAUDE.md) | 1 | 7,143 passed, 0 failed, 30 skipped | 7 min 15 s |
| Windows 11 x64 (CPython 3.13.14, standard user, Developer Mode off), `--basetemp` under a private runs folder outside AppData | 1 | 7,103 passed, 0 failed, 70 skipped (all platform: 21 POSIX private-root, 14 POSIX shell, 13 swap-runner POSIX, 5 Windows stand-ins, 4 macOS ACLs, 3 symbolic links without Developer Mode, 5 regex-deadline, 2 POSIX modes, 1 O_PATH, 1 statfs, 1 O_APPEND); same 7,173 collected | 21 min 55 s, alone |
| Windows 11 ARM64 (RTX, CPython 3.13.18, a fresh worktree; cdexp test checkout at stable-20261204c), `--basetemp` a fresh folder outside AppData | 2 | 7,106 passed, 0 failed, 0 errors, 67 skipped; tag's signature good | 18 min 50 s |
| Linux ARM64 (ZGX, Python 3.13.14, umask 022) | 2 | 7,136 passed, 0 failed, 37 skipped (all platform: 19 winfs handle layer, 4 macOS ACLs, 3 Windows only, 3 Windows' check, 3 macOS footprint watch, 2 Windows security APIs, 1 token SID, 1 owner SID on the handle, 1 macOS statfs); both tags' signatures good | 8 min 2 s |

ZGX's first pass failed 61 export tests, each refusing a group-writable folder: its basetemp sat under a folder made
under the host's umask 0002. conftest's umask 022 covers what the tests make, not a basetemp parent that already
exists, so a Linux runner keeps its basetemp under a folder made 0700. A condition of that run, not of the code.

x64's first pass at db3f508, with pytest's default basetemp, failed 53 export tests, every one refusing because of an
access entry on AppData of unknown origin (step 3's note; CLAUDE.md): a condition of that machine, not of the code.

Has, since mcp-stable-20261204c: ZFS volumes (cdexp's zfs), kind webapps, cdexp_find mode, mail's message,
browser-history's clock_corrected, unix_owner and writer_utc_offsets kept in entries, being_read on unread jobs, per-file
offers compared as the volume's file system compares names, Defender's scan store pointer on every noise setting, an
unseen cdexp_flagged check no longer counting its calls as given, and the swap test's step 0 through the server (test
code). The cdexp features it adopts are gated, so against stable-20261204c they are refused or left out as before.

Deployed: Windows 11 ARM64 (RTX, 2026-12-10, the owner's decision by pop-up): both tags' signatures good; cdexp's venv
rebuilt from requirements.lock with hashes and wheels only, on the all-users python.org 3.13.17 ARM64 (the old venv's
per-user base had been uninstalled), `uv sync --frozen`; the servers running from the stable checkouts stopped by
executable path first; doctor exit 0 (18 ok, 2 missing: az and aws; 1 warning: gcloud a .CMD); registration unchanged;
after the owner's reconnect, server_info cdexp 17a5eb9a and mcp_server {tag mcp-stable-20261210, commit db3f508, dirty
false}; an export verified (1 of 1). The swap test's trees and BASE were not touched.
Windows 11 x64 (2026-12-11, the owner's decision by pop-up): both tags good; the servers running from mcp-stable stopped
by executable path first; `uv sync --frozen`; doctor exit 0 (21 ok, 3 missing: az, aws, gcloud); registration unchanged
(no export root); the live server's server_info mcp_server {tag mcp-stable-20261210, commit db3f508, dirty false}; an
export (a separate run of the deployed server, its root outside AppData) verified, 1 of 1. Linux ARM64: asked.

### mcp-stable-20261204c: 81c87f3 (named 2026-12-04)

cdexp: `stable-20261204c` (17a5eb9ab9a0e48419399925f335383b8bab216a), its signature verified before the runs. Each run's
header names both commits.

| Platform | Tier | Result | Time |
| --- | --- | --- | --- |
| macOS (this Mac, cdexp pinned at 17a5eb9a by tests/pin-cdexp.sh) | 1 | 7,083 passed, 0 failed, 30 skipped | 6 min 59 s |
| Windows 11 Pro x64 (build 26300, CPython 3.13.14, standard user, Developer Mode off) | 1 | 7,044 passed, 0 failed, 0 errors, 69 skipped (all platform: 14 POSIX shell, 26 POSIX/macOS private-root cases, 13 swap-runner POSIX cases, 1 Linux O_PATH, 2 POSIX modes, 3 symbolic links without Developer Mode, 1 O_APPEND, 4 V1 platform cases, 5 Windows stand-ins), against a cdexp test checkout at stable-20261204c; same 7,113 collected | 17 min 27 s, alone |
| Windows 11 ARM64 (RTX, CPython 3.13.18, Developer Mode on) | 2 | 7,047 passed, 0 failed, 66 skipped (all platform: 14 POSIX shell, 1 O_APPEND, 26 POSIX/macOS private-root cases, 13 swap-runner POSIX cases, 2 POSIX modes, 5 V1 platform cases, 5 Windows stand-ins), against a cdexp test checkout at stable-20261204c; peak 472 MiB commit over the whole tree | 16 min 2 s, beside a libpq build, an archive unzip and the security review's agents |
| Linux ARM64 (ZGX, Ubuntu 24.04.5, Python 3.13.14, umask 0002) | 2 | 1 failed, 7,075 passed, 37 skipped (all platform): test_swap_runner's Linux-only test_chmod_on_linux_goes_through_the_target_itself expected chmod of a symbolic link through O_PATH to return, and Linux answers EOPNOTSUPP (a link has no mode; the folder it names unchanged, which the test is for). A test assumption, nothing unsafe; the attacker never attempts a target that is a link. The test accepts EOPNOTSUPP after this build | 7 min 44 s |

Has, since mcp-stable-20261204b: cdexp's held folder (output_identity sent where cdexp declares
export-output-identity, Windows included; FOLDER_REFUSED on its 409; the manifest's relative output joined), the
cloud-synced root warning, kind ps-history, cdexp_read_files' read_call, the suite's umask 022, and the export's
existing parent folders checked private before anything is made (Linux's step 0 of the swap test). The swap runner's
step 0 through the server came after it (bac69cd), and is test code only.

Deployed: Windows 11 x64 (2026-12-05, the owner's decision by pop-up: after the Codex lead's read of x64's
second-account run at de69c63, without waiting for ARM64's): both tags' signatures good (`git tag -v` against the
cdexp release key, SHA256:Wdw9PQcnFniw/nfIN73US0pE2BzCv8lWhr6ef0jxqtU); from the 20261204b pair, requirements.lock and
uv.lock unchanged; cdexp's venv from requirements.lock with hashes and wheels only, `uv sync --frozen`; doctor exit 0 (19
ok, 5 missing: unrar, PhotoRec, az, aws, gcloud, none on the deployed server's PATH); the registered entry point is the
venv's .exe; a fresh server from it gave 48 tools, server_info cdexp 17a5eb9a and mcp_server {tag mcp-stable-20261204c,
commit 81c87f3, dirty false}; its cdexp gui stopped when stdin closed. The swap test's folders were not touched.
Linux ARM64 (ZGX, 2026-12-10, the owner's decision by pop-up): both tags' signatures good; no lock or pyproject change
from b; cdexp's venv from requirements.lock with hashes and wheels only, `uv sync --frozen`; doctor exit 0 (22 ok, 2
missing: aws and gcloud); local-scope registration with CDEXP_MCP_EXPORT_ROOT the owner chose (a 0700 folder); after the
owner's reconnect, server_info cdexp 17a5eb9a and mcp_server {tag mcp-stable-20261204c, commit 81c87f3, dirty false};
an export of a fixture's /etc (2 of 2, verified), every file and folder written 0700/0600 though the server's umask was
0002; the fixture removed from cdexp's saved sources after.

### mcp-stable-20261204b: fb52ea0 (named 2026-12-04)

cdexp: `stable-20261204b` (39843d71d58cdd698a732fa6272c1f7d55958170). Each run's header names both commits.

Deployed: Windows 11 x64 (2026-12-04): both tags' signatures good, `uv sync --frozen`, doctor exit 0 (21 ok, 3
missing); over stdio from the registered entry point, 48 tools, server_info gave cdexp 39843d71 and mcp_server
{tag mcp-stable-20261204b, commit fb52ea0, dirty false}.
macOS (this Mac, the owner's decision by pop-up, 2026-12-04): ~/cdexp-stable and ~/mcp-stable cloned from this Mac's
own repositories at the two tags, both signatures good against release/allowed_signers (fingerprint checked);
cdexp-stable's venv from requirements.lock with hashes and wheels only (Python 3.13.2); `uv sync --frozen`; doctor
exit 0 (22 ok, 1 missing: unrar, 1 warning: the Python version); the user-scope registration moved from `uv run` on
the development checkout to mcp-stable's entry point with CDEXP_MCP_CDEXP at cdexp-stable's cdexp, Connected; over
stdio from it, 48 tools, server_info cdexp 39843d71 and mcp_server {mcp-stable-20261204b, fb52ea0, dirty false}, and
the saved disks listed.
Windows 11 ARM64 (RTX, 2026-12-04, after both tier-2 runs passed): both tags' signatures good, mcp-stable at fb52ea0
with `uv sync --frozen` (uv.lock unchanged), cdexp-stable at 39843d71 from the hash-locked install; doctor exit 0 (17
ok, 4 missing: postgres, az, aws, gcloud); after the owner's /mcp reconnect, server_info gave cdexp 39843d71 and
mcp_server {mcp-stable-20261204b, fb52ea0, dirty false}, and an export of one file was verified with both logs
written.
Linux ARM64 (ZGX, 2026-12-04): both tags' signatures good, mcp-stable at fb52ea0 with `uv sync --frozen`, cdexp-stable
at 39843d71; doctor exit 0 (22 ok, 2 missing: aws, gcloud); the registration unchanged, Connected; server_info gave
cdexp 39843d71 and mcp_server {mcp-stable-20261204b, fb52ea0, dirty false}. The old server and its cdexp gui had exited
at the owner's reconnect (stdin EOF), unlike the first deployment there.

| Platform | Tier | Suite | Time |
|---|---|---|---|
| macOS (arm64, Python 3.13) | 1 | 7,036 passed, 0 failed, 25 skipped, against cdexp pinned at 39843d71 (tests/pin-cdexp.sh) | 6 min 51 s |
| Windows 11 Pro x64 (build 26300, CPython 3.13.14, standard user) | 1 | 7,011 passed, 0 failed, 0 errors, 50 skipped (all platform: 14 POSIX shell, 1 O_APPEND, 25 POSIX/macOS private-root cases, 5 V1 platform cases, 5 Windows stand-ins), against a cdexp test checkout at stable-20261204b; same 7,061 collected | 15 min 20 s, alone |
| Windows 11 ARM64 (RTX, CPython 3.13.18, Developer Mode on) | 2 | 7,011 passed, 0 failed, 50 skipped (all platform), against a cdexp test checkout at stable-20261204b; peak 469 MiB commit over the whole tree | 20 min 24 s, beside the security review's agents |
| Linux ARM64 (ZGX, Ubuntu 24.04.5, Python 3.13.14, umask 0002) | 2 | 40 failed, 6,988 passed, 33 skipped: every export refused, the suite's roots group-writable under Ubuntu's umask 0002; nothing else wrong (115 passed under umask 022). Fixed after this build (9ca2d1e: the suite runs under umask 022; the refusal names the fix), passed there: 7,045 passed, 0 failed, 35 skipped | 7 min 33 s |

Has, since mcp-stable-20261204: V1's fix (verified by the security review at 515fb96; residuals: Popen outside the
deadline, the macOS memory poll's overshoot, the allowances as service targets), private export roots (H2/H3),
cdexp_export's folder identity check (custody_unproven on a swap: detection only), and the winfs fixes (a log made by
append is private by its own list; names counted in UTF-16 units). Open: H1 (to be evaluated), the H2/H3 cross-account
swap test (its runner under review; not run), and cdexp's held-folder export (export-output-identity), which this pair
does not use: cdexp's is on main after stable-20261204b.

### mcp-stable-20261204: ebfe3ff (named 2026-12-04)

cdexp: `stable-20261204` (9f61b4e685961e53d3c6e2b3a64af3e3c4f039f7), its signature verified with this repository's
`release/allowed_signers` before the run.

| Platform | Tier | Suite | Time |
|---|---|---|---|
| macOS (arm64, Python 3.13) | 1 | 6,939 passed, 0 failed, 16 skipped, against cdexp pinned at `stable-20261204` (tests/pin-cdexp.sh) | 5 min 48 s |
| Windows 11 x64 | 1 | 6,935 passed, 0 failed, 0 errors, 20 skipped (14 POSIX shell, 5 Windows stand-ins, 1 O_APPEND), against cdexp 9f61b4e6 | 16 min 42 s, alone |
| Windows 11 ARM64 (RTX, build 28000, MCP Python 3.13, cdexp python.org 3.13.17) | 2 | 6,935 passed, 0 failed, 0 errors, 20 skipped (14 POSIX shell, 5 Windows stand-ins, 1 O_APPEND), against a cdexp test checkout at `stable-20261204`; peak 423 MiB commit over the whole tree | 13 min 32 s, beside the security review's agents |
| Linux ARM64 (Ubuntu 24.04.5, aarch64, MCP Python 3.13, cdexp Python 3.14.6) | 2 | 6,939 passed, 0 failed, 16 skipped (Windows only), against cdexp `stable-20261204` | 6 min 30 s |

Open at this build (the security review of 2026-12-04; detail in its private repository, not here): V1 (a regex search
could run past max_seconds; fixed after this build, in 661fcdc and 5c2275d, not yet verified), H1 (evidence steering
an agent's consequential calls: to be evaluated), H2 and H3 (export-root identity: the owner decided shared roots are
not supported; the private-root check is not yet built). The earlier candidate 629b958 failed Windows x64's tier-1 run
on two test portability bugs, fixed in ebfe3ff.

Deployed (docs/deployment.md): Windows 11 x64, and Windows 11 ARM64 (RTX, 2026-12-04). On ARM64 both tags verified
against a trusted signers file kept outside the checkouts; `uv sync --frozen` and cdexp's doctor exit 0; registered by
the venv's `clouddiskexplorer-mcp.exe`, `claude mcp get` Connected; from a stdio client, cdexp_server_info gave cdexp
9f61b4e6 and mcp_server {version 0.1.0, commit ebfe3ff, tag mcp-stable-20261204, dirty false}, cdexp_list_disks its one
disk, and one export finished.

Linux ARM64 (ZGX, 2026-12-04): both tags verified, `uv sync --frozen`, cdexp's doctor exit 0 (22 ok, 2 missing: the
aws and gcloud CLIs), registered at local scope by the venv's entry point and Connected; server_info gave cdexp 9f61b4e6
and mcp_server {0.1.0, ebfe3ff, mcp-stable-20261204, dirty false}. Seen there: after /mcp reconnect the previous server
(`uv run`, its Python and its cdexp gui) was still running 26 h later, under the Claude process; stopped by hand. Not
diagnosed (whether the client closed the old server's stdin).

Not verified: the deployment on macOS; a long live MCP session against this pair.
