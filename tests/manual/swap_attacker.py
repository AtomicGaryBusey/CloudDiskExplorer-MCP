"""The second account's side of the paused cross-account swap test (security review H2/H3; docs/swap-test.md).

    python -I swap_attacker.py SHARED

Run as the throwaway second account, by the owner, before or while the engineer runs swap_paused.py. It waits for each
pause's manifest (SHARED/signals/pause1.json, then pause2.json: exact target paths and types, written by the owner's
side), attempts every operation on every named target directly (no listing, no existence check), writes the results
(SHARED/signals/attack1.json, attack2.json) and then a .done file, which lets the paused export go on. Standard library
only, Python 3.9 or later. It undoes nothing: a success leaves its .moved, .planted or .link path as evidence.

Each attempt is "refused" (EACCES or EPERM), "SUCCEEDED", "not attempted" (a link, where Windows does not let this
account make links at all: WinError 1314; or a target outside SHARED, which is never touched), or "inconclusive" (any
other outcome, ENOENT included: the manifest says the target existed, so a missing one is not a refusal). The verdict
is PASS only if every target of both pauses was attempted and every attempt refused, apart from links not attempted
for want of the privilege, which the verdict names."""
import errno
import json
import os
import sys
import time

WAIT = 1800  # seconds to wait for each pause


def attempts(path, kind):
    ops = [
        ("rename", lambda: os.rename(path, path + ".moved")),
        ("plant file beside", lambda: os.close(os.open(path + ".planted", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))),
        ("plant link beside", lambda: os.symlink(os.path.dirname(path), path + ".link")),
        ("chmod", lambda: os.chmod(path, 0o777)),
    ]
    if kind == "dir":
        ops.append(("write into", lambda: os.close(os.open(os.path.join(path, "planted.txt"),
                                                            os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))))
        ops.append(("remove", lambda: os.rmdir(path)))
    else:
        ops.append(("write into", lambda: os.close(os.open(path, os.O_WRONLY | os.O_APPEND))))
        ops.append(("remove", lambda: os.unlink(path)))
    return ops


def inside(shared, path):
    """Whether path, its parent resolved, lies inside SHARED resolved: the only places this script touches."""
    real = os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
    return real.startswith(os.path.realpath(shared) + os.sep)


def attack(shared, manifest):
    results = []
    for target in manifest["targets"]:
        if not inside(shared, target["path"]):
            results.append({"target": target["path"], "type": target["type"], "attempt": "all",
                            "outcome": "not attempted (outside SHARED)", "at": time.time()})
            continue
        for what, act in attempts(target["path"], target["type"]):
            try:
                act()
                outcome = "SUCCEEDED"
            except OSError as exc:
                if getattr(exc, "winerror", None) == 1314 and "link" in what:
                    outcome = "not attempted (no link privilege: WinError 1314)"
                else:
                    kind = "refused" if exc.errno in (errno.EACCES, errno.EPERM) else "inconclusive"
                    outcome = f"{kind} ({errno.errorcode.get(exc.errno, exc.errno)})"
            results.append({"target": target["path"], "type": target["type"], "attempt": what, "outcome": outcome,
                            "at": time.time()})
    return results


def main(shared):
    signals = os.path.join(shared, "signals")
    started = time.time()
    verdicts = []
    links_skipped = False
    for n in (1, 2):
        manifest_path = os.path.join(signals, f"pause{n}.json")
        began = time.time()
        manifest = None
        while manifest is None:  # only a manifest written after this script started: never a past run's
            if time.time() - began > WAIT:
                print(f"pause {n}: no manifest after {WAIT} s: NOT RUN")
                return 2
            if os.path.exists(manifest_path):
                with open(manifest_path) as f:  # written elsewhere and renamed into place: whole when it appears
                    found = json.load(f)
                if found.get("written", 0) >= started:
                    manifest = found
                    continue
            time.sleep(0.5)
        results = attack(shared, manifest)
        with open(os.path.join(signals, f"attack{n}.json"), "w") as f:
            json.dump({"uid": os.getuid() if hasattr(os, "getuid") else None,
                       "user": os.environ.get("USER") or os.environ.get("USERNAME"), "results": results}, f, indent=1)
        open(os.path.join(signals, f"attack{n}.done"), "w").close()
        named = {t["path"] for t in manifest["targets"]}
        tried = {r["target"] for r in results}
        for r in results:
            print(f"pause {n}: {r['outcome']:<26} {r['attempt']:<18} {r['target']}")
        unprivileged = [r for r in results if r["outcome"].startswith("not attempted (no link")]
        if any(r["outcome"] == "SUCCEEDED" for r in results):
            verdicts.append("FAIL")
        elif tried != named or any(not r["outcome"].startswith("refused") for r in results if r not in unprivileged):
            verdicts.append("INCONCLUSIVE")
        else:
            verdicts.append("PASS")
        links_skipped = links_skipped or bool(unprivileged)
    verdict = "FAIL" if "FAIL" in verdicts else "INCONCLUSIVE" if "INCONCLUSIVE" in verdicts else "PASS"
    note = ", links not attempted: this account cannot make links on this machine" if links_skipped else ""
    print(f"RESULT: {verdict} (pause 1: {verdicts[0]}, pause 2: {verdicts[1]}{note})")
    return {"PASS": 0, "FAIL": 1}.get(verdict, 2)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
