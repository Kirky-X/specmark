"""End-to-end checks with real isolated Git worktrees."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/worktree_run.py"


class WorktreeRunTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "base"
        self.root.mkdir()
        self.git(self.root, "init", "-q")
        self.git(self.root, "commit", "--allow-empty", "-qm", "base")
        self.workers = [self.base / "a", self.base / "b"]
        for w in self.workers:
            self.git(self.root, "worktree", "add", "-qb", w.name, str(w))
        for w in [self.root, *self.workers]:
            d = w / "specmark/changes/demo"
            d.mkdir(parents=True)
            (d / "tasks.md").write_text(
                "- [ ] [T001] alpha\n- [ ] [T002] beta\n"
                '~~~specmark-plan\n{"tasks":{"T001":{"writes":["alpha"]},"T002":{"writes":["beta"]}}}\n~~~\n',
                encoding="utf-8",
            )

    def git(self, where, *args):
        return subprocess.check_output(
            ["git", "-C", str(where), "-c", "user.name=SpecMark Test", "-c", "user.email=test@example.test",
             "-c", "commit.gpgsign=false", *args],
            text=True, stderr=subprocess.PIPE,
        )

    def run_cli(self, where, *args, code=0):
        r = subprocess.run([os.environ.get("PYTHON", os.sys.executable), str(SCRIPT),
                            "--root", str(where), *args], text=True, capture_output=True, timeout=30)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return json.loads(r.stdout)

    def checkpoint(self, where, task, file):
        self.run_cli(where, "start", "demo", "run", "--task", task)
        (where / file).write_text(where.name, encoding="utf-8")
        self.git(where, "add", file)
        self.git(where, "commit", "-qm", "tested")
        self.run_cli(where, "record", "run", task, "--result", "pass",
                     "--command", "test command", "--output", "ok")

    def test_isolated_checkpoints_and_real_integration(self):
        a, b = self.workers
        self.checkpoint(a, "T001", "alpha")
        self.checkpoint(b, "T002", "beta")
        self.assertEqual(self.run_cli(a, "resume", "run")["done"], ["T001"])
        self.assertEqual(self.run_cli(b, "resume", "run")["done"], ["T002"])
        cmd = ("reconcile", "demo", "--worker", str(a), "run", "--worker", str(b), "run")
        report = self.run_cli(self.root, *cmd, code=1)
        self.assertEqual([x["status"] for x in report["tasks"]], ["not_integrated"] * 2)
        self.git(self.root, "merge", "-q", "--no-edit", "a", "b")
        incomplete = self.run_cli(self.root, *cmd, code=1)
        self.assertFalse(incomplete["scope_checked"])
        self.assertFalse(incomplete["ready_for_final_verification"])
        self.assertEqual(incomplete["handoff"][-1]["next"], "declare_expected_tasks")
        self.assertTrue(self.run_cli(self.root, *cmd, "--expect-task", "T001",
                                     "--expect-task", "T002")["ready_for_final_verification"])

    def test_handoff_catches_missing_workers_and_dirty_integration(self):
        a, b = self.workers
        self.checkpoint(a, "T001", "alpha")
        self.checkpoint(b, "T002", "beta")
        self.git(self.root, "merge", "-q", "--no-edit", "a", "b")
        cmd = ("reconcile", "demo", "--worker", str(a), "run")
        expected = ("--expect-task", "T001", "--expect-task", "T002")
        report = self.run_cli(self.root, *cmd, *expected, code=1)
        self.assertEqual(report["missing_tasks"], ["T002"])
        self.assertEqual([r["next"] for r in report["handoff"]],
                         ["verify_on_integration_revision", "collect_missing_worker_run"])
        full = (*cmd, "--worker", str(b), "run", *expected)
        self.assertTrue(self.run_cli(self.root, *full)["ready_for_final_verification"])
        (self.root / "alpha").write_text("uncommitted", encoding="utf-8")
        self.assertTrue(self.run_cli(self.root, *full, code=1)["integration_dirty"])

    def test_resume_refuses_drift_and_keeps_frozen_description(self):
        a, _ = self.workers
        self.run_cli(a, "start", "demo", "run", "--task", "T001")
        t = a / "specmark/changes/demo/tasks.md"
        t.write_text(t.read_text().replace("alpha\n", "alpha revised\n"), encoding="utf-8")
        report = self.run_cli(a, "resume", "run", code=1)
        self.assertEqual(report["plan_drift"], ["T001"])
        self.assertEqual(report["frozen_tasks"]["T001"]["description"], "alpha")

    def test_duplicate_assignment_and_actual_write_overlap(self):
        a, b = self.workers
        self.checkpoint(a, "T001", "shared")
        self.checkpoint(b, "T001", "shared")
        cmd = ("reconcile", "demo", "--worker", str(a), "run", "--worker", str(b), "run")
        report = self.run_cli(self.root, *cmd, code=1)
        self.assertEqual(report["duplicate_tasks"], ["T001"])
        self.assertEqual(sorted(report["overlapping_files"]), ["shared"])

    def test_rejects_dirty_pass_and_main_start(self):
        a, _ = self.workers
        self.run_cli(self.root, "start", "demo", "run", "--task", "T001", code=1)
        self.run_cli(a, "start", "demo", "run", "--task", "T001")
        (a / "uncommitted").write_text("dirty", encoding="utf-8")
        self.run_cli(a, "record", "run", "T001", "--result", "pass",
                     "--command", "test command", "--output", "ok", code=1)
        self.assertEqual(self.run_cli(a, "resume", "run")["pending"], ["T001"])
