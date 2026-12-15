# 独立进度与断点续跑

仅在用户已经授权实施和并行时使用。先让各 worktree 持有同一版变更产物，运行 plan 选择无冲突的就绪任务，每个执行者只接自己的任务。规划工具不创建分支、不派 Agent。

## 在每个 worktree 中

```bash
python3 "$SKILL/scripts/worktree_run.py" start <change> <run> --task T001
python3 "$SKILL/scripts/worktree_run.py" resume <run>
python3 "$SKILL/scripts/worktree_run.py" record <run> T001 --result pass --command '<实际验证命令>' --output '<结果或证据位置>'
```

- start 冻结任务说明、规格指纹和起始 Git 提交；同名运行不覆盖。每个 worktree 的快照不进项目 Git 提交，也不会被别的执行者写入。
- resume 返回原始任务、已完成和待办。相关规格漂移时仍保留旧快照，但停止续跑，按新计划建新的运行；不会替你重跑任何命令。
- record 只保存实测结果，不执行命令。通过须对应干净的已提交代码；未通过可以再测。已经通过的检查点不可覆盖。记录保留在当前 worktree，完成对账前不要移除该 worktree。

## 协调者在合并工作区统一对账

```bash
python3 "$SKILL/scripts/worktree_run.py" reconcile <change> --expect-task T001 --expect-task T002 --worker ../worker-a <run-a> --worker ../worker-b <run-b>
```

合并前可以先看待合并提交、重复任务、真实改动文件交叠和规格漂移。协调者自己合并与解决冲突；工具不执行 Git 合并、不更改任务复选框。合并后在同一提交再运行对账；只有各提交都在当前历史里，且没有重复任务、规格漂移或未处理交叠，才列为可做最终验收。手工审阅并解决确切的重叠路径后，可逐项加 `--reviewed-overlap <path>`；该标记不是证据门，也不代替合并后的回归。

`--expect-task` 写明本批次应收的全部任务；少报或多报执行者都会阻止放行。不传则仍列出实际提供的记录，但就绪标志为 false，并以非零状态退出；补齐本批范围后再做最终复验。对账输出的 `handoff` 按任务列出下一步；合并区如果还有未提交的代码，先固定候选版本。就绪仅指可开始最终复验，不是验收通过。

检测依据是提交祖先关系；squash、rebase 和 cherry-pick 改写提交 ID 时不会把旧检查点误算为已集成。在合并后的版本重新记录验证，不强行复用旧 SHA。最后依任务证据规则更新主清单和候选版本，再进入收敛与归档。
