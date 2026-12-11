import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import keep_alive


ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)


def git(repo, *args, env=None):
    command_env = os.environ.copy()
    command_env["GIT_AUTHOR_NAME"] = "Test User"
    command_env["GIT_AUTHOR_EMAIL"] = "test@example.com"
    command_env["GIT_COMMITTER_NAME"] = "Test User"
    command_env["GIT_COMMITTER_EMAIL"] = "test@example.com"
    if env:
        command_env.update(env)
    subprocess.run(
        ["git", "-c", "user.name=Test User", "-c", "user.email=test@example.com", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
        env=command_env,
    )


def commit_at(repo, filename, when, message):
    path = Path(repo) / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(message + "\n", encoding="utf-8")
    git(repo, "add", "--", filename)
    stamp = when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    git(repo, "commit", "-m", message, env={"GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp})


class KeepAliveCalculationTests(unittest.TestCase):
    def test_inactivity_thresholds(self):
        cases = {
            0: False,
            44: False,
            45: True,
            46: True,
            60: True,
        }
        for days, expected in cases.items():
            last = NOW - timedelta(days=days)
            self.assertEqual(keep_alive.needs_heartbeat(last, NOW), expected, days)
            self.assertAlmostEqual(keep_alive.inactivity_days(last, NOW), days)

    def test_just_under_forty_five_days_does_not_heartbeat(self):
        last = NOW - timedelta(days=45) + timedelta(seconds=1)
        self.assertFalse(keep_alive.needs_heartbeat(last, NOW))

    def test_force_push_is_rejected_before_git_runs(self):
        with self.assertRaises(keep_alive.GitCommandError):
            keep_alive.git(Path("."), "push", "--force")


class KeepAliveRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.origin = Path(self.temp.name) / "origin.git"
        git(self.temp.name, "init", "--bare", "-b", "main", str(self.origin))
        self.repo = Path(self.temp.name) / "checkout"
        git(self.temp.name, "clone", str(self.origin), str(self.repo))
        commit_at(self.repo, "README.md", NOW - timedelta(days=50), "Initial newsletter archive")
        git(self.repo, "push", "origin", "HEAD:main")

    def tearDown(self):
        self.temp.cleanup()

    def test_recent_newsletter_commit_prevents_a_heartbeat(self):
        commit_at(
            self.repo,
            "newsletters/index.json",
            NOW - timedelta(days=2),
            "Add newsletter issues from the mailbox",
        )
        git(self.repo, "push", "origin", "HEAD:main")
        self.assertFalse(keep_alive.run(self.repo, now=NOW))
        self.assertFalse((self.repo / ".github" / "keep-alive.txt").exists())
        log = subprocess.run(
            ["git", "log", "--format=%s"],
            cwd=self.repo,
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertNotIn(keep_alive.COMMIT_MESSAGE, log.stdout)

    def test_quiet_repository_pushes_one_heartbeat(self):
        self.assertTrue(keep_alive.run(self.repo, now=NOW))
        recorded = (self.repo / ".github" / "keep-alive.txt").read_text(encoding="utf-8")
        self.assertEqual(recorded, "2026-12-11T12:00:00Z\n")
        remote = subprocess.run(
            ["git", "log", "-1", "--format=%an %ae %s"],
            cwd=self.origin,
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertIn("github-actions[bot]", remote.stdout)
        self.assertIn(keep_alive.COMMIT_MESSAGE, remote.stdout)

    def test_concurrent_commit_is_kept_and_not_overwritten(self):
        other = Path(self.temp.name) / "other"
        git(self.temp.name, "clone", str(self.origin), str(other))
        commit_at(other, "newsletters/new.md", NOW - timedelta(hours=1), "Add newsletter issues from the mailbox")
        git(other, "push", "origin", "HEAD:main")

        # This checkout last fetched the 50-day-old commit. The script fetches,
        # sees that main is now recent, and must not replace that commit.
        self.assertFalse(keep_alive.run(self.repo, now=NOW))
        remote = subprocess.run(
            ["git", "log", "--format=%s"],
            cwd=self.origin,
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertIn("Add newsletter issues from the mailbox", remote.stdout)
        self.assertNotIn(keep_alive.COMMIT_MESSAGE, remote.stdout)

    def test_commit_arriving_during_push_is_rebased_and_not_overwritten(self):
        keep_alive.commit_heartbeat(self.repo, NOW)
        other = Path(self.temp.name) / "other"
        git(self.temp.name, "clone", str(self.origin), str(other))
        commit_at(other, "notes.txt", NOW - timedelta(days=50), "Historical note")
        git(other, "push", "origin", "HEAD:main")
        self.assertTrue(keep_alive.push_heartbeat(self.repo, "origin", "main", NOW))
        remote = subprocess.run(
            ["git", "log", "--format=%s"],
            cwd=self.origin,
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertEqual(
            remote.stdout.splitlines()[:2],
            [keep_alive.COMMIT_MESSAGE, "Historical note"],
        )

    def test_recent_commit_arriving_during_push_cancels_the_heartbeat(self):
        keep_alive.commit_heartbeat(self.repo, NOW)
        other = Path(self.temp.name) / "later"
        git(self.temp.name, "clone", str(self.origin), str(other))
        commit_at(other, "newsletters/new.md", NOW - timedelta(hours=2), "Add newsletter issues from the mailbox")
        git(other, "push", "origin", "HEAD:main")
        self.assertFalse(keep_alive.push_heartbeat(self.repo, "origin", "main", NOW))
        remote = subprocess.run(
            ["git", "log", "--format=%s"],
            cwd=self.origin,
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertIn("Add newsletter issues from the mailbox", remote.stdout)
        self.assertNotIn(keep_alive.COMMIT_MESSAGE, remote.stdout)

    def test_rejected_push_leaves_main_unchanged(self):
        hook = self.origin / "hooks" / "pre-receive"
        hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        hook.chmod(0o755)
        with self.assertRaises(SystemExit) as caught:
            keep_alive.run(self.repo, now=NOW)
        self.assertEqual(caught.exception.code, 1)
        remote = subprocess.run(
            ["git", "log", "--format=%s"],
            cwd=self.origin,
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertNotIn(keep_alive.COMMIT_MESSAGE, remote.stdout)

    def test_workflow_is_daily_and_cannot_dispatch_the_site_publish(self):
        workflow = (ROOT / ".github" / "workflows" / "keep-alive.yml").read_text(encoding="utf-8")
        self.assertIn('cron: "30 7 * * *"', workflow)
        self.assertNotIn("15 * * * *", workflow)
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("ubuntu-latest", workflow)
        self.assertIn("contents: write", workflow)
        self.assertNotIn("actions: write", workflow)
        self.assertNotIn("pages.yml", workflow)
        self.assertNotIn("--force", workflow)
        self.assertIn("python3 scripts/keep_alive.py", workflow)
        script = (ROOT / "scripts" / "keep_alive.py").read_text(encoding="utf-8")
        self.assertNotIn("git config", script)
        self.assertIn('arg in {"--force", "--force-with-lease", "-f"}', script)
        self.assertNotIn('"push", "--force"', script)
        self.assertNotIn("push --force", script)


if __name__ == "__main__":
    unittest.main()
