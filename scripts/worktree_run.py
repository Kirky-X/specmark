#!/usr/bin/env python3
"""Freeze assigned worktree tasks, resume checkpoints, and audit integration."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

import specmark_plan as plan
from specmark_state import KEBAB_RE, StateError, acquire_lock, release_lock, plan_report

FORMAT = 1


def git(root, *args):
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True)
    if r.returncode:
        raise ValueError("Git 检查失败：" + args[0])
    return r.stdout.decode("utf-8", errors="surrogateescape").rstrip("\n")


def roots(where):
    root = Path(git(where, "rev-parse", "--show-toplevel")).resolve()
    local = Path(git(root, "rev-parse", "--absolute-git-dir")).resolve()
    common = (root / git(root, "rev-parse", "--git-common-dir")).resolve()
    return root, local, common


def checked_name(name):
    if not KEBAB_RE.fullmatch(name):
        raise ValueError("变更名和运行名只能用小写字母、数字与短横线")
    return name


def change_dir(root, change):
    folder = root / "specmark" / "changes" / checked_name(change)
    if not folder.is_dir():
        raise ValueError("未找到变更：" + change)
    return folder


def run_dir(local, run):
    return local / "specmark-runs" / checked_name(run)


def atomically(path, value):
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".state-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=True, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def read(directory, root, run):
    try:
        state = json.loads((directory / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"无法读取运行 {run} 的快照") from exc
    if (not isinstance(state, dict) or state.get("format") != FORMAT
            or state.get("worktree") != str(root) or state.get("run") != run):
        raise ValueError("运行快照版本或 worktree 不匹配")
    return state


def ancestor(root, older, newer):
    if not all(isinstance(x, str) and plan.SHA.fullmatch(x) for x in (older, newer)):
        return False
    return subprocess.run(["git", "-C", str(root), "merge-base", "--is-ancestor", older, newer],
                          capture_output=True).returncode == 0


def start(root, local, common, args):
    if local == common:
        raise ValueError("请在专用 Git worktree 内开始，不能用主工作区")
    folder = change_dir(root, args.change)
    report = plan_report(folder, root)
    chosen = args.task
    if len(set(chosen)) != len(chosen) or not any(
        set(chosen) <= set(group) for group in report.get("ready_now_groups", [])
    ):
        raise ValueError("任务必须来自 plan 当前同一个可执行分组，不可重复")
    lines = plan.TASK.findall((folder / "tasks.md").read_text(encoding="utf-8"))
    frozen = {tid: {"description": description, "fingerprint": report["fingerprints"][tid]}
              for _, tid, description in lines if tid in chosen}
    directory = run_dir(local, args.run)
    state = {"format": FORMAT, "run": args.run, "worktree": str(root), "change": args.change,
             "base_revision": git(root, "rev-parse", "HEAD"), "tasks": frozen, "checkpoints": {}}
    directory.mkdir(parents=True, exist_ok=False)
    try:
        atomically(directory / "state.json", state)
    except OSError:
        directory.rmdir()
        raise
    return summarize(state, report)


def summarize(state, report):
    fingerprints = report.get("fingerprints", {})
    drift = [tid for tid, info in state["tasks"].items()
             if fingerprints.get(tid) != info["fingerprint"]]
    done = [tid for tid, ev in state["checkpoints"].items() if ev["result"] == "pass"]
    return {"run": state["run"], "change": state["change"], "base_revision": state["base_revision"],
            "frozen_tasks": state["tasks"], "done": done,
            "pending": [tid for tid in state["tasks"] if tid not in done],
            "plan_drift": drift, "can_resume": not drift}


def dirty_code(root):
    return bool(git(root, "status", "--porcelain", "--untracked-files=normal",
                    "--", ".", ":(exclude)specmark/**"))


def record(root, directory, args):
    read(directory, root, args.run)
    fd = acquire_lock(directory / "write.lock")
    try:
        state = read(directory, root, args.run)
        view = summarize(state, plan_report(change_dir(root, state["change"]), root))
        if args.task not in state["tasks"] or args.task in view["plan_drift"]:
            raise ValueError("任务不属于此运行，或规格已漂移；保留旧记录并重新计划")
        if not args.command.strip() or not args.output.strip():
            raise ValueError("实际验证命令和结果不可为空")
        revision = git(root, "rev-parse", "HEAD")
        if args.result == "pass" and (not ancestor(root, state["base_revision"], revision)
                or dirty_code(root)):
            raise ValueError("通过记录需要基于启动版本的干净代码提交（允许规格目录有变更）")
        entry = {"result": args.result, "command": args.command, "output": args.output, "revision": revision}
        old = state["checkpoints"].get(args.task)
        if old and old["result"] == "pass" and entry != old:
            raise ValueError("已通过的检查点不可覆盖；有变化时新开运行")
        if old != entry:
            state["checkpoints"][args.task] = entry
            atomically(directory / "state.json", state)
        return summarize(state, plan_report(change_dir(root, state["change"]), root))
    finally:
        release_lock(fd)


def reconcile(root, common, args):
    report = plan_report(change_dir(root, args.change), root)
    head = git(root, "rev-parse", "HEAD")
    scope = set(args.expect_task)
    if len(scope) != len(args.expect_task) or scope - set(report.get("fingerprints", {})):
        raise ValueError("--expect-task 含重复或不存在的任务")
    ids, evidence, owners = Counter(), [], defaultdict(set)
    seen = set()
    for where, run in args.worker:
        worker, local, worker_common = roots(where)
        if worker == root or common != worker_common:
            raise ValueError("只接收同一仓库的其他 worktree 记录")
        key = (worker, run)
        if key in seen:
            raise ValueError("重复传入同一运行")
        seen.add(key)
        state = read(run_dir(local, run), worker, run)
        if state["change"] != args.change:
            raise ValueError("运行所属变更与对账目标不一致")
        for tid, frozen in state["tasks"].items():
            ids[tid] += 1
            entry = state["checkpoints"].get(tid)
            status = "pending"
            if report.get("fingerprints", {}).get(tid) != frozen["fingerprint"]:
                status = "stale_spec"
            elif entry and entry["result"] == "pass":
                rev = entry["revision"]
                status = "integrated" if ancestor(root, rev, head) else "not_integrated"
                if ancestor(root, state["base_revision"], rev):
                    files = git(root, "diff", "--name-only", "-z", state["base_revision"], rev, "--")
                    for path in filter(None, files.split("\0")):
                        owners[path].add(str(worker))
            elif entry:
                status = "failed"
            evidence.append({"task": tid, "run": run, "worktree": str(worker), "status": status,
                             "revision": entry["revision"] if entry else None})
    duplicates = sorted(t for t, count in ids.items() if count > 1)
    overlaps = {path: sorted(scopes) for path, scopes in sorted(owners.items()) if len(scopes) > 1}
    unknown_reviews = set(args.reviewed_overlap) - set(overlaps)
    if unknown_reviews:
        raise ValueError("传入了并非实际重叠的路径：" + ", ".join(sorted(unknown_reviews)))
    unresolved = sorted(set(overlaps) - set(args.reviewed_overlap))
    missing = sorted(scope - ids.keys())
    unexpected = sorted(ids.keys() - scope) if scope else []
    dirty = dirty_code(root)
    actions = {
        "integrated": "verify_on_integration_revision",
        "not_integrated": "integrate_worker_commit",
        "stale_spec": "replan_for_current_spec",
        "pending": "resume_worker",
        "failed": "fix_and_retest_worker",
    }
    checklist = [{"task": t["task"], "run": t["run"], "worker": t["worktree"],
                  "next": "resolve_duplicate_assignment" if t["task"] in duplicates
                  else "review_unexpected_assignment" if t["task"] in unexpected else actions[t["status"]]}
                 for t in evidence]
    checklist.extend({"task": task, "next": "collect_missing_worker_run"} for task in missing)
    if not scope:
        checklist.append({"next": "declare_expected_tasks"})
    ready = bool(scope and evidence) and not any((duplicates, unresolved, missing, unexpected, dirty)) and all(
        item["status"] == "integrated" for item in evidence
    )
    return {"change": args.change, "integration_revision": head, "ready_for_final_verification": ready,
            "tasks": evidence, "duplicate_tasks": duplicates, "overlapping_files": overlaps,
            "unresolved_overlaps": unresolved, "reviewed_overlaps": sorted(set(args.reviewed_overlap)),
            "scope_checked": bool(scope), "missing_tasks": missing, "unexpected_tasks": unexpected,
            "integration_dirty": dirty, "handoff": checklist}


def main():
    parser = argparse.ArgumentParser(description="SpecMark worktree 执行与对账")
    parser.add_argument("--root", default=".", help="目标仓库或 worktree 目录")
    sub = parser.add_subparsers(dest="action", required=True)
    start_cmd = sub.add_parser("start")
    start_cmd.add_argument("change")
    start_cmd.add_argument("run")
    start_cmd.add_argument("--task", action="append", required=True)
    sub.add_parser("resume").add_argument("run")
    rec = sub.add_parser("record")
    rec.add_argument("run")
    rec.add_argument("task")
    rec.add_argument("--result", choices=["pass", "fail"], required=True)
    rec.add_argument("--command", required=True)
    rec.add_argument("--output", required=True)
    audit = sub.add_parser("reconcile")
    audit.add_argument("change")
    audit.add_argument("--worker", nargs=2, metavar=("WORKTREE", "RUN"), action="append", required=True)
    audit.add_argument("--expect-task", action="append", default=[], metavar="TASK",
                       help="声明本批次应对账的任务，可重复传入不同任务 ID")
    audit.add_argument("--reviewed-overlap", action="append", default=[], metavar="PATH",
                       help="协调者审阅并解决后，明确标记一个真实重叠路径，仍须运行最终验收")
    args = parser.parse_args()
    try:
        root, local, common = roots(args.root)
        if args.action == "start":
            out = start(root, local, common, args)
        elif args.action == "reconcile":
            out = reconcile(root, common, args)
        else:
            directory = run_dir(local, args.run)
            if args.action == "record":
                out = record(root, directory, args)
            else:
                state = read(directory, root, args.run)
                out = summarize(state, plan_report(change_dir(root, state["change"]), root))
        print(json.dumps(out, ensure_ascii=True))
        return int((args.action == "resume" and not out["can_resume"])
                   or (args.action == "reconcile" and not out["ready_for_final_verification"]))
    except (OSError, ValueError, StateError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=True))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
