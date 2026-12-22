# Accessibility

People should be able to set up and use this server whatever tools they use to read, type or point. It has almost no
interface of its own, so most of what you meet comes from your AI client. This page says which parts are ours, what we
know about them, and how to tell us about a barrier.

## What we aim for

- Results are structured text that a client can present in any form. No meaning depends on colour, layout or an image.
- Times, sizes and warnings are in words and numbers, with their units and time zone.
- The documentation is plain text with real headings, lists and tables.

No conformance with a standard is claimed, and no accessibility audit of this server has been done.

## The parts that are ours

| Part | What to expect |
|---|---|
| Tool results | JSON text. How it is shown or spoken is your client's choice |
| Setup and configuration | Commands in a terminal and environment variables; no graphical step |
| Approval of a secret (macOS only, off by default) | A standard macOS dialog with buttons. We have not tested it with VoiceOver |
| Documentation | Markdown files |

Your AI client, such as Claude Code, has its own accessibility support; please report its barriers to its makers. The
graphical interface of Cloud Disk Explorer has
[its own statement](https://github.com/AtomicGaryBusey/CloudDiskExplorer/blob/main/ACCESSIBILITY.md).

## Known limitations

- **The approval dialog closes after two minutes,** and no answer counts as a refusal. The limit protects your secrets and
  cannot be changed in the settings today. If it is too short for you, wait half a minute (no new dialog
  opens until then), ask the agent to try again, and tell us.
- **The approval dialog can hold a long text:** what is asked for, and why, in the agent's words.
- **Large results** come in pages of up to about 40 KB of text, which is a lot to listen to. Ask the agent for a summary,
  a count or a narrower search. The plain-text form of an analysis can be longer when the agent asks for more at once.
- **Some tables in the README are long and dense,** above all "Tools" and "cdexp versions".

## Reporting a barrier

If something stops you or slows you down,
[open an accessibility report](https://github.com/AtomicGaryBusey/CloudDiskExplorer-MCP/issues/new?template=accessibility.yml).
What helps us most:

- what you were trying to do, and what happened;
- your operating system, browser or terminal, and assistive technology, with versions if you know them.

You do not have to say anything about yourself or a disability. The report is public, so leave out case names, evidence
and secrets.

We treat a barrier as a bug. One that stops a task comes before one with a way around it. We will say in the issue what
we found and any way around it, and ask you, if you are willing, whether the fix works for you. This is a small project,
so we do not promise a date.

## For contributors

- Say things in words. A warning must not depend on an emoji, a symbol or the place where it stands.
- Give a field a name that makes sense when read aloud by itself.
- Anything that waits for a person needs a time limit they can live with, and must say what happens when it ends.
- In the documentation, use real headings and lists, link text that says where it leads, and a text alternative for
  any image.
