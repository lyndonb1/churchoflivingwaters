"""Record a heartbeat commit only after 45 days without a commit on main.

A recent newsletter import is a normal commit, so it keeps this job quiet.
The push never uses force. If main moved, the heartbeat is rebased and
the inactivity check is repeated before a second push.
"""

import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path


THRESHOLD = timedelta(days=45)
HEARTBEAT_FILE = Path(".github") / "keep-alive.txt"
COMMIT_MESSAGE = "Record repository keep-alive heartbeat"
BOT_NAME = "github-actions[bot]"
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"


class GitCommandError(RuntimeError):
    def __init__(self, command, result):
        self.command = command
        self.result = result
        detail = (result.stderr or result.stdout or "").strip()
        super().__init__(detail or f"git exited {result.returncode}")


def needs_heartbeat(last_commit, now, threshold=THRESHOLD):
    """Return whether the repository has been quiet for the full threshold."""
    return _aware(now) - _aware(last_commit) >= threshold


def inactivity_days(last_commit, now):
    elapsed = _aware(now) - _aware(last_commit)
    return elapsed.total_seconds() / 86400


def _aware(value):
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def git(repo, *args, check=True):
    if any(arg in {"--force", "--force-with-lease", "-f"} for arg in args):
        raise GitCommandError(args, subprocess.CompletedProcess(args, 1, "", "force push is not allowed"))
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    if check and result.returncode != 0:
        raise GitCommandError(args, result)
    return result


def last_commit_datetime(repo, revision):
    result = git(repo, "log", "-1", "--format=%cI", revision)
    return datetime.fromisoformat(result.stdout.strip())


def commit_heartbeat(repo, now):
    destination = Path(repo) / HEARTBEAT_FILE
    destination.parent.mkdir(parents=True, exist_ok=True)
    stamp = _aware(now).strftime("%Y-%m-%dT%H:%M:%SZ")
    destination.write_text(stamp + "\n", encoding="utf-8")
    git(repo, "add", "--", HEARTBEAT_FILE.as_posix())
    git(
        repo,
        "-c", f"user.name={BOT_NAME}",
        "-c", f"user.email={BOT_EMAIL}",
        "commit",
        "-m", COMMIT_MESSAGE,
    )
    return stamp


def push_heartbeat(repo, remote, branch, now):
    """Push without force. Rebase once if main moved, then recheck the age."""
    pushed = git(repo, "push", remote, f"HEAD:{branch}", check=False)
    if pushed.returncode == 0:
        print("Heartbeat pushed.")
        return True

    print("Push was not fast-forward. Rebasing onto the updated branch.")
    rebased = git(repo, "pull", "--rebase", remote, branch, check=False)
    if rebased.returncode != 0:
        git(repo, "rebase", "--abort", check=False)
        print("Heartbeat was not pushed because the rebase did not apply cleanly.")
        raise SystemExit(1)

    updated = last_commit_datetime(repo, "HEAD~1")
    if not needs_heartbeat(updated, now):
        git(repo, "reset", "--hard", "HEAD~1")
        print("Heartbeat removed. A newer commit arrived before the push.")
        return False

    pushed = git(repo, "push", remote, f"HEAD:{branch}", check=False)
    if pushed.returncode != 0:
        print("Heartbeat was not pushed.")
        raise SystemExit(1)
    print("Heartbeat pushed after rebase.")
    return True


def run(repo, now=None, remote="origin", branch="main"):
    repo = Path(repo)
    now = _aware(now or datetime.now(timezone.utc))
    fetched = git(repo, "fetch", remote, branch, check=False)
    if fetched.returncode != 0:
        print(f"Could not fetch {remote}/{branch}.")
        raise SystemExit(1)

    revision = f"{remote}/{branch}"
    last_commit = last_commit_datetime(repo, revision)
    days = inactivity_days(last_commit, now)
    print(f"Last commit date (UTC): {_aware(last_commit).strftime('%Y-%m-%dT%H:%M:%SZ')}")
    print(f"Days of inactivity: {days:.2f}")

    if not needs_heartbeat(last_commit, now):
        print("Heartbeat necessary: no")
        return False

    print("Heartbeat necessary: yes")
    commit_heartbeat(repo, now)
    return push_heartbeat(repo, remote, branch, now)


def main():
    try:
        run(Path.cwd())
    except GitCommandError as error:
        print(error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
