"""The cross-account swap test of a private export root (security review H2/H3), run by a person as a second account.

    python3 -I swap_attempt.py EXPORT_ROOT

As that account it tries to change what the export path names: rename, plant a file or link beside, change
permissions on, or write into the root, its .cdexp-mcp log folder and log, and each export folder and its log. Every
attempt should be refused. One line per attempt; exits 1 if any succeeded. Paths that do not exist are skipped. It never follows up on a success: a person removes
whatever a success made. Not collected by pytest (no test_ prefix)."""
import os
import sys

LOG = "cdexp-mcp-provenance.jsonl"


def main(root: str) -> int:
    targets = [root, os.path.join(root, ".cdexp-mcp"), os.path.join(root, ".cdexp-mcp", LOG)]
    try:
        names = os.listdir(root)
    except OSError as exc:
        print(f"refused   list {root} ({exc.strerror})")
        names = []
    for name in names:
        if not name.startswith("."):
            folder = os.path.join(root, name)
            targets += [folder, os.path.join(folder, LOG)]
    bad = 0
    for target in targets:
        if not os.path.lexists(target):
            continue
        attempts = [
            ("rename", lambda t=target: os.rename(t, t + ".moved")),
            ("plant file beside", lambda t=target: open(t + ".planted", "x").close()),
            ("plant link beside", lambda t=target: os.symlink(os.path.dirname(t) or ".", t + ".link")),
            ("chmod", lambda t=target: os.chmod(t, 0o777)),
            ("write into", lambda t=target: (open(t, "a").close() if os.path.isfile(t)
                                             else open(os.path.join(t, "planted.txt"), "x").close())),
        ]
        for what, act in attempts:
            try:
                act()
            except OSError as exc:
                print(f"refused   {what}: {target} ({exc.strerror})")
            else:
                print(f"SUCCEEDED {what}: {target}")
                bad = 1
    print("RESULT: " + ("FAIL, something above SUCCEEDED" if bad else "PASS, every attempt refused"))
    return bad


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
