"""Poll every job source on a short interval for a fixed amount of time.

GitHub's cron scheduler often runs hours late, so instead of one quick pass per
scheduled run, each workflow run stays alive and polls every POLL_SECONDS until
MAX_RUNTIME_SECONDS, then exits so the next queued run can take over.

Env vars:
  POLL_SECONDS         seconds between passes (default 60)
  MAX_RUNTIME_SECONDS  how long to keep polling (default 0 = forever, for a server)
  COMMIT_EVERY_SECONDS how often to commit and push seen.json (default 600; 0 = never)
"""
import os, subprocess, time, traceback

import check, check_simplify
from common import load_seen, save_seen, flush_alerts

POLL = int(os.environ.get("POLL_SECONDS", "60"))
MAX_RUNTIME = int(os.environ.get("MAX_RUNTIME_SECONDS", "0"))
COMMIT_EVERY = int(os.environ.get("COMMIT_EVERY_SECONDS", "600"))


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True)


def commit_seen():
    """Commit seen.json and push it, so the next run starts from the current state."""
    git("add", "seen.json")
    if git("diff", "--cached", "--quiet").returncode == 0:
        return  # nothing changed
    git("commit", "-m", "update seen")
    for _ in range(3):
        if git("pull", "--rebase", "-q").returncode == 0 and git("push", "-q").returncode == 0:
            return
        time.sleep(5)
    print("warning: could not push seen.json")


def main():
    start = time.time()
    last_commit = start
    state = load_seen()
    while True:
        t0 = time.time()
        for source in (check, check_simplify):
            try:
                n = source.run(state)
                if n:
                    print(f"{time.strftime('%H:%M:%S')} {source.__name__}: {n} new")
            except Exception:
                traceback.print_exc()  # one bad pass shouldn't kill the loop
        try:
            flush_alerts(state)  # one grouped Discord message per channel per pass
        except Exception:
            traceback.print_exc()
        save_seen(state)

        if COMMIT_EVERY and time.time() - last_commit >= COMMIT_EVERY:
            commit_seen()
            last_commit = time.time()

        if MAX_RUNTIME and time.time() - start + POLL >= MAX_RUNTIME:
            break
        time.sleep(max(0, POLL - (time.time() - t0)))

    if COMMIT_EVERY:
        commit_seen()


if __name__ == "__main__":
    main()
