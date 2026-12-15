"""Read-only checks for optional structured SpecMark task metadata."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path, PurePosixPath

BLOCK = re.compile(r"(?m)^~~~specmark-plan[ \t]*\n(.*?)^~~~[ \t]*$", re.S | re.M)
TASK = re.compile(r"(?m)^- \[([ xX~])] \[(T\d{3,})]\s+([^\n]+)")
IDENT = re.compile(r"R-[A-Za-z0-9][A-Za-z0-9-]*-\d+")
SHA = re.compile(r"[a-f0-9]{40}|[a-f0-9]{64}")
DIGEST = re.compile(r"[a-f0-9]{64}")


class PlanError(ValueError):
    pass


def unique_object(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise PlanError(f"重复字段或任务 ID：{key}")
        out[key] = value
    return out


def strings(value, label):
    if not isinstance(value, list) or not all(isinstance(x, str) and x for x in value):
        raise PlanError(f"{label} 必须是非空字符串数组（数组可为空）")
    if len(value) != len(set(value)):
        raise PlanError(f"{label} 含重复项")
    return value


def safe_path(base, text):
    path = PurePosixPath(text)
    if (not path.parts or path.is_absolute() or ".." in path.parts
            or re.search(r"[\x00-\x1f\\*?\[\]]", text)):
        raise PlanError(f"不接受绝对路径、上级路径或通配符：{text}")
    full = (base / path).resolve()
    if not full.is_relative_to(base.resolve()):
        raise PlanError(f"路径离开允许目录：{text}")
    return full


def read_input(change, reference):
    name, sep, anchor = reference.partition("#")
    full = safe_path(change, name)
    if full.suffix != ".md" or full == change.resolve() / "tasks.md":
        raise PlanError(f"规格输入必须是 tasks.md 之外的 Markdown：{reference}")
    if not full.is_file():
        return None
    try:
        text = full.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise PlanError(f"无法读规格输入：{reference}") from exc
    if not sep:
        return text
    if not IDENT.fullmatch(anchor):
        raise PlanError(f"规格锚点不是需求 ID：{reference}")
    import merge_delta_spec as mds
    try:
        item = mds.parse_spec(full).requirements.get(anchor)
    except mds.SpecFormatError as exc:
        raise PlanError(str(exc)) from exc
    return item


def evaluate(change: Path, root: Path, head: str | None) -> dict:
    file = change / "tasks.md"
    disabled = {"enabled": False, "ready": True}
    if not file.is_file():
        return disabled
    text = file.read_text(encoding="utf-8")
    blocks = list(BLOCK.finditer(text))
    if not blocks and not re.search(r"(?m)^~~~specmark-plan\b", text):
        return disabled
    if len(blocks) != 1 or len(re.findall(r"(?m)^~~~specmark-plan\b", text)) != 1:
        raise PlanError("tasks.md 需要恰好一个完整的 specmark-plan 块")
    try:
        cfg = json.loads(blocks[0][1], object_pairs_hook=unique_object)
    except json.JSONDecodeError as exc:
        raise PlanError(f"specmark-plan JSON 无效：{exc.msg}") from exc
    if not isinstance(cfg, dict) or set(cfg) - {"candidate", "tasks"} or not isinstance(cfg.get("tasks"), dict):
        raise PlanError("specmark-plan 须包含 tasks 对象，可选 candidate；不接受其他字段")
    candidate = cfg.get("candidate")
    if candidate is not None and (not isinstance(candidate, str) or not SHA.fullmatch(candidate)):
        raise PlanError("candidate 必须是完整提交 SHA")
    rows = {}
    for mark, tid, description in TASK.findall(BLOCK.sub("", text)):
        if tid in rows:
            raise PlanError(f"重复任务：{tid}")
        rows[tid] = (mark.lower(), description.strip())
    task_config = cfg["tasks"]
    if not set(task_config) <= set(rows):
        raise PlanError("specmark-plan 引用了未在复选框中定义的任务")
    dependencies, write_scopes, fingerprints, evidence_status, facts = {}, {}, {}, {}, {}
    for tid in rows:
        spec = task_config.get(tid, {})
        if not isinstance(spec, dict) or set(spec) - {"depends_on", "writes", "inputs", "require_evidence", "evidence"}:
            raise PlanError(f"{tid} 元数据字段无效")
        deps = strings(spec.get("depends_on", []), f"{tid}.depends_on")
        if not set(deps) <= set(rows):
            raise PlanError(f"{tid} 有不存在的依赖")
        dependencies[tid] = deps
        if "writes" in spec:
            write_scopes[tid] = [safe_path(root, w) for w in strings(spec["writes"], f"{tid}.writes")]
        inputs = strings(spec.get("inputs", []), f"{tid}.inputs")
        required = spec.get("require_evidence", False)
        if not isinstance(required, bool) or "evidence" in spec and not required:
            raise PlanError(f"{tid} 的 evidence 只能用于 require_evidence: true")
        if required and not inputs:
            raise PlanError(f"{tid} 的验收门需要明确 inputs")
        values = {ref: read_input(change, ref) for ref in inputs}
        missing = any(value is None for value in values.values())
        ev = spec.get("evidence")
        keys = {"command", "output", "result", "revision", "fingerprint"}
        if ev is not None and (
            not isinstance(ev, dict) or set(ev) != keys
            or not all(isinstance(v, str) and v.strip() for v in ev.values())
            or ev["result"] not in {"pass", "fail"}
            or not SHA.fullmatch(ev["revision"]) or not DIGEST.fullmatch(ev["fingerprint"])
        ):
            raise PlanError(f"{tid} 的 evidence 格式不合法")
        facts[tid] = (values, missing, required, ev)

    queue = {tid: set(deps) for tid, deps in dependencies.items()}
    order = []
    while queue:
        batch = [tid for tid, pending in queue.items() if not pending]
        if not batch:
            raise PlanError(f"任务循环依赖：{', '.join(queue)}")
        order.extend(batch)
        for tid in batch:
            del queue[tid]
        for pending in queue.values():
            pending.difference_update(batch)

    for tid in order:
        values, missing, required, ev = facts[tid]
        parents = {dep: fingerprints[dep] for dep in dependencies[tid]}
        data = json.dumps([rows[tid][1], values, parents], sort_keys=True, ensure_ascii=False)
        fingerprint = hashlib.sha256(data.encode("utf-8")).hexdigest()
        fingerprints[tid] = fingerprint
        if required:
            status = ("missing_input" if missing else "missing" if not ev
                      else "stale_spec" if ev["fingerprint"] != fingerprint
                      else "wrong_revision" if not candidate or candidate != head or ev["revision"] != candidate
                      else "failed" if ev["result"] != "pass"
                      else "task_open" if rows[tid][0] != "x" else "pass")
            evidence_status[tid] = status
        elif missing:
            evidence_status[tid] = "missing_input"

    impacted = set()
    for tid in order:
        if evidence_status.get(tid) in {"stale_spec", "missing_input"} or impacted.intersection(dependencies[tid]):
            impacted.add(tid)
    blocked = {tid: state for tid, state in evidence_status.items() if state != "pass"}
    blocked.update({tid: "upstream_changed" for tid in impacted if tid not in blocked and rows[tid][0] == "x"})

    effective_done = set()
    for tid in order:
        if rows[tid][0] == "x" and tid not in blocked and set(dependencies[tid]) <= effective_done:
            effective_done.add(tid)
    ready = []
    waiting = {}
    for tid, (mark, _) in rows.items():
        if mark != " " and not (mark == "x" and tid in impacted):
            continue
        waits = [dep for dep in dependencies[tid] if dep not in effective_done]
        if waits or evidence_status.get(tid) == "missing_input":
            waiting[tid] = waits or ["missing_input"]
        elif tid in write_scopes:
            ready.append(tid)
    conflicts, groups = [], []
    for i, tid in enumerate(ready):
        for other in ready[i + 1:]:
            if any(x == y or x in y.parents or y in x.parents
                   for x in write_scopes[tid] for y in write_scopes[other]):
                conflicts.append([tid, other])
        for group in groups:
            if not any(tid in pair and any(other in pair for other in group) for pair in conflicts):
                group.append(tid)
                break
        else:
            groups.append([tid])
    return {"enabled": True, "ready": not blocked, "candidate": candidate,
            "fingerprints": fingerprints, "evidence": evidence_status, "blocked": blocked,
            "impacted": sorted(impacted), "ready_now_groups": groups, "conflicts": conflicts,
            "waiting": waiting, "manual_scope": [t for t in rows if rows[t][0] == " " and t not in write_scopes]}
