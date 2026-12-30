# Security policy and threat model

Adopted 2026-12-04 from the proposal of the security review of that date (the reviewers' text, with the two
invariants below brought up to date with what is built since).

This policy covers `CloudDiskExplorer-MCP`. It complements the main Cloud Disk Explorer project's `SECURITY.md`; the adapter's controls must be assessed separately from those of `cdexp`.

## Reporting a vulnerability

Report security issues privately through the repository's GitHub **Security → Report a vulnerability** flow when available. If private reporting is unavailable, contact the maintainers through a private channel before opening a public issue. Include the adapter and `cdexp` revisions, host platform, attacker starting access, synthetic reproduction steps, and impact. Do not send real evidence, SAS URLs, tokens, or keys.

## System and scope

The server exposes MCP tools over stdio to a local AI client. It launches `cdexp gui` as a child, retains the GUI session token, and calls its loopback HTTP API. The server can inspect saved disks and their contents, run analyses, create transient inner disks, cancel or clear jobs, export evidence under an operator configured root, and optionally add case notes. On macOS, an operator may enable 1Password-backed disk opening and unlocking, with a native approval dialog for each use. The adapter runs with the examiner's operating-system identity.

Supported fleet deployments include Windows x64 (x86-64), Windows ARM64, Linux ARM64, and macOS ARM64. Windows and POSIX export paths use different filesystem primitives. The secret approval path is macOS-specific. A platform-specific control should be verified on each platform on which it is claimed to work.

## Threat model and trust boundaries

- Disk images, file names, metadata, file contents, analysis rows, and error text derived from them are untrusted. They may have been constructed by an adversary.
- MCP tool arguments may be chosen by an agent influenced by that evidence. A trusted user's prompt is not proof that a derived path, regex, option, or output is safe.
- The MCP client and the adapter share the examiner's authority for the tools the adapter exposes. The adapter must enforce its own restrictions before calling the more powerful GUI API.
- The local GUI token, 1Password values, cloud source URLs, decrypted evidence, case records, and export provenance are protected assets. Local host logs and child stderr are potential output channels.
- `CDEXP_MCP_EXPORT_ROOT`, `CDEXP_MCP_CASE_WRITE`, and `CDEXP_MCP_SECRET_PREFIX` are operator configuration. Their presence enables specific authority; it does not make evidence data trusted.
- Deployment access to the MCP client and GUI host varies. Reviewers should state the actual caller and local-user privileges rather than assume internet exposure or complete isolation.

## Security invariants

1. Tool arguments must not turn a read-only tool into host filesystem access, arbitrary GUI API access, cloud administration, or an unintended durable write.
2. Searches and parsers of untrusted evidence must honor their advertised resource bounds, including time within an individual regex match, memory, bytes scanned, result size, and concurrency. A regex search with a deadline matches in a bounded child process that is ended at the deadline plus a stated margin (`textutil.MatchProcess`).
3. Export is disabled without an explicit root. Every write, rehash, and provenance append must stay bound to that root and a new export folder despite links, junctions, case folding, replacement races, and hostile evidence names. Existing files must not be overwritten, and partial or unverifiable exports must be identified. Shared export roots are not supported (owner decision, 2026-12-04): the root, its log folder and each export folder must be private to the examiner's account, which the server checks at the start of every export, as each folder is made, and before each provenance append, refusing with the folder and the reason (`privateroot.py`, `winfs.check_private`). An export cdexp refuses, or whose outcome is not known, is recorded in the root's provenance log only (`refused`, or `unconfirmed` where the job may have started), never through the new folder's path; like a successful export's record, it holds the purpose, the paths asked for and the folder, so the root's log is protected, kept and deleted as the evidence is. This invariant is a design and release requirement. The four-platform validation below proves its mitigation only for private roots against a different standard local account; it does not prove resistance to races by the examiner's own account, by administrators, or on every file system.
4. Case notes and bookmarks are disabled unless explicitly configured, marked as agent-written, and limited to the active case.
5. Secret references must be restricted to the configured prefix. On macOS, approval must precede each secret read; denial and timeout must fail closed. Secret values must not enter tool results, command lines, URLs, persistent files, or logs.
6. GUI session tokens and download tickets must not appear in tool results, logs, errors, or host-visible process arguments. Loopback transport and token checks are enforced by `cdexp`; the adapter must not bypass them.
7. Blind examination mode must suppress configured source identities in every result and error path, including analysis rows and transient descendants. It should fail closed when a response cannot be checked.
8. Evidence text must be presented as data, never as instructions to the agent. Security-critical labels and warnings must remain unambiguous after pagination or truncation.

## Reportable findings and severity context

Report an issue when a realistic lower-trust actor or crafted evidence can violate an invariant and gain meaningful additional access, cause unauthorized writes, disclose protected data, corrupt provenance, or cause material service disruption. Give the required configuration, platform, client access, and upstream `cdexp` behavior as explicit prerequisites. Distinguish a source-proven failure from a deployment-dependent hypothesis. A local-only issue can still matter when it crosses the adapter's configured read/write or secret boundary. Assign severity by the actual additional capability and affected fleet scope; lack of a live reproduction changes confidence, not automatically severity.

## Scope boundaries and known limitations

The main `cdexp` parser, GUI authentication, cloud providers, and native dependencies are reviewed in the main application repository. The adapter still owns its argument validation, tool selection, data transformation, redaction, process handling, and filesystem writes. Do not suppress an adapter finding merely because the same input reaches `cdexp`.

The policy makes no blanket exclusion for local or same-user findings. A process already running as the examiner may have broad authority, but that fact alone does not resolve whether an MCP caller, a different local user, or crafted evidence crosses a narrower adapter boundary. Pre-existing export-root and parent-directory permissions, the host client's logging rules, and upstream GUI exception handling must be checked in the actual deployment before claiming isolation or confidentiality.

**No two servers of one account on one computer give the same job ID (owner decision, 2026-12-25: ruled out, not made unlikely).** A job ID starts with a number from a block of 1,000,000 that the server reserved before it started its first `cdexp gui`. The reservation is made under a lock, and kept on the disk, in `job-numbers.sqlite` (README, Configuration). Each block starts at or past the end of the one before, also after the clock was set back. Where a block cannot be reserved, `cdexp` is not started. Nor is it where another account could change the record or its folder: they pass the check of the export root first (`privateroot.check`), which also refuses network folders. A record that is there must be exactly what this server writes: one table, one number, SQLite's own check passed. If it is empty, lacks its number or holds anything else, `cdexp` is not started and the record stays as it is. A new record gets its name only once it is whole, with its first block in it, and never in the place of another: a server that is stopped while it makes one leaves none, or a whole one. The folder may have been made before a refusal. The record holds one number, and nothing of a case. This rests on:
- one record: servers of another account, on another computer, or with another `CDEXP_MCP_STATE_DIR` have their own. Between those, an ID differs by the time it was made (tenths of a second) and 22 random digits only.
- the record being kept: if it is deleted, put back from a copy, or its number lowered, the time and the random digits stand alone for the numbers given out since.
- every server being of a version that keeps the record: an earlier one does not.

**An index built again just before a hashed diff.** What a diff with `hash` would read is told from both volumes' indexes. Another program can build one again at any moment. So the diff is sent with the two index builds that the figure was made from (`expect_builds`), and `cdexp` compares those or reads no file: the job then ends with `index_changed`, and a `confirm_cost` given for the old builds confirms nothing. **Such a diff with a remote side needs a `confirm_cost`, however small it seems, or a `fetch_limit` of at most 4 GiB, which `cdexp` ends the run at** (the feature `diff-fetch-limit`: each request for bytes of a remote disk is counted before it is made, every try of it; requests for the disk's size or its used ranges are not, nor a page that another job is fetching already). Without a limit, nothing holds the run to a figure given before it: a file in many pieces costs whole pages for each, a file in an archive can need far more of the stored bytes than its size says, files inside disk images are read by indexes that can be built again, and pages that the cache does not keep are fetched again. So the figure shown, a sum of sizes or a finished `hash_estimate`, is a forecast. If `cdexp` gives no size for a volume, and the diff cannot be held to an index either (a `cdexp` that has no `expect-builds`, or a volume whose index build is not known), it is refused, and no `confirm_cost` starts it. Two disks known to be local are not gated.

## Validated: export placement and provenance against a different account (2026-12-11)

The security review's findings H2 (ordinary export placement) and H3 (replacement of the root-wide provenance log) are
**mitigated and validated** (the Codex lead's disposition, 2026-12-11) for this threat model only: the export root, its
log folder and each export folder are private to the examiner's account, and the attacker is a **different, standard
local account** acting during an export. On each platform that account attempted every named folder and file of a live
export at two controlled pauses, through `tests/manual/swap_paused.py` and `tests/manual/swap_attacker.py`, after a
fresh server-level step 0 (exports refused through the server for a writable root and a private root's writable
child): all four platforms had step 0 and the two-pause second-account attempts. Windows 11 x64 and Windows 11 ARM64
additionally had the planted-right rehearsal and the handshake checked against the second account's real token; the
macOS and Linux harness revision (b78901f) has neither. Every attempt was refused. All runs used cdexp 17a5eb9a,
and the server's source is the same in every harness revision (`git diff b78901f..39d1b6c -- src` is empty). This
evidence is of those exact server revisions; a later build cites it only for code it leaves unchanged (a change to the
export path, such as the logging of refused exports, needs its own focused checks).

| Platform | Harness revision | Attempts refused |
| --- | --- | --- |
| macOS | b78901f | 48 of 48 |
| Linux ARM64 | b78901f | 48 of 48 |
| Windows 11 x64 | de69c63 | 70 of 70 |
| Windows 11 ARM64 | 39d1b6c | 70 of 70 |

**The export code has changed since those runs** (the checks of each folder below the root, the right to write attributes on Windows, the log's own
access lists, and how `cdexp` holds the output folder), each change with its own tests. These runs have not been repeated on a later version, so
they are the evidence for the revisions above, not a fresh validation of this one.

Each host's private record is kept for release review, in its run folder or in a verified archive on the same host. The scrubbed matrices are in the review
repository.

**What this does not cover.** The examiner's own account and processes running as it; administrators or root; shared or
writable export roots, and roots with a writable or untrusted ancestor; and file systems not tested here. On the
Linux host, a running container's uid matched the second account's (the attacker's) uid; one read-only inspection of
its mounts after the run (its configuration reportedly unchanged) found no path or mount reaching the run's folder,
which supports attributing that run's attempts to the second account, but no audit was taken during the run, and that
remains a limitation. The private-root checks, which
fail closed, and the policy that shared roots are not supported (invariant 3) stay release requirements. H1 (prompt
injection) and every other gate are separate.
