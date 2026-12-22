<!-- This pull request is public: no evidence, case names, SAS URLs, tokens or keys, in the text or the files.
     A fix for a security vulnerability that is not public yet: report it privately first, see SECURITY.md. -->

## What changes, and why

<!-- What an agent or an examiner sees differently. Link the issue, if there is one: Fixes #123 -->

## How you know it is right

<!-- The tests you added, and what a tool returned before and after. -->

- System the tests ran on:
- `cdexp --version` they ran with, and whether the change needs a newer cdexp:

## Checklist

<!-- Delete the lines that do not apply. -->

- [ ] `uv run pytest -q` passes, and a bug fix has a test that fails without it
- [ ] A result that is cut, partial or not looked at says so, and says how to go on
- [ ] Text from evidence is returned as data, never as the server's own advice
- [ ] Time, memory and the size of the result are bounded
- [ ] A tool that writes files or case records, or uses a secret, is off until a person turns it on
- [ ] No token, ticket, source URL or secret can reach a result, log or error
- [ ] The tool's description and the README say what it does now
- [ ] A renamed or changed tool, argument or field is in the README's "Changes that break older callers"

I have read [CONTRIBUTING.md](https://github.com/AtomicGaryBusey/CloudDiskExplorer-MCP/blob/main/CONTRIBUTING.md),
and I agree that my contribution is licensed under the MIT License.
