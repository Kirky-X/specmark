# Apply — 实施某 specmark 变更的任务

实施某 specmark 变更的任务。

**输入**：可选指定变更名。若省略，检查能否从对话上下文推断。若模糊或歧义，**必须**提示用户选择可用变更。

**Flags**：

- `--auto-commit`：每完成一个任务（标记 `- [x]` 后）自动 `git commit`，消息形如 `feat(<change>): [T###] <任务描述简述>`，**只提交本任务改动的代码文件，不提交 `specmark/` 路径**（`tasks.md` 复选框翻转留在工作区——与「活动 changes 不入库、归档才保留」的约定兼容；`git add -f` 对抗用户 gitignore 意图，禁止）。**默认关闭**——不传时保持现有行为（不自动 commit，由用户自行决定提交节奏与粒度）。仅在仓库为 git 且当前可提交时生效；非 git 仓库静默跳过并告知用户。

仅在显式调用 `apply` 或用户已明确授权实施当前变更时运行；发现影响范围变化则停在授权边界。

**Steps**

1. **选择变更**

   若提供名字，用它。否则：
   - 用户提到某变更时从上下文推断
   - 只有一个活动变更时自动选
   - 若歧义，用 **Glob 工具**列 `specmark/changes/*/` 目录并用 **AskUserQuestion 工具**让用户选

   总是宣布："使用变更：<name>" 及如何覆盖（如 `/specmark apply <other>`）。

2. **检查状态以理解进度**

   读 `specmark/changes/<name>/tasks.md` 并检查复选框状态（`- [ ]` 未完成 / `- [x]` 完成 / `- [~]` 阻塞）以了解进度。

   同时**必须**调用确定性脚本获取精确任务计数（规则 3：确定性逻辑禁止交给模型）：

   ```bash
   bash $SKILL/scripts/check_phase.sh tasks <name>
   ```

   脚本输出 JSON，含 `total`、`completed`、`remaining`、`open`、`blocked`、`blocked_items`、`original_total`、`original_completed`、`convergence_total`、`convergence_completed`、`convergence_rounds`、`all_original_done`、`all_done`。用这些数值而非手动计数；脚本非 0 退出时按 `remedy` 字段行动。

   这告诉你：
   - 哪个产物含任务（恒为 `tasks.md`）
   - 精确的任务进度计数与阻塞清单（由脚本计算）

3. **读取 apply 上下文**

   读 `specmark/changes/<name>/` 下的产物 —— `proposal.md`、`design.md`、`tasks.md` —— 作为实施上下文。

   这给你：
   - `contextFiles`：变更目录中的产物文件（proposal/design/tasks，加 `specs/` 下的 delta spec 若存在）
   - 进度（`tasks.md` 中 `- [ ]` vs `- [x]` 计数：total/complete/remaining）
   - 带状态的任务列表
   - 当前状态指引

   **处理状态：**
   - 若产物缺失（如无 `tasks.md`）：显示消息，建议先用 `/specmark propose` 创建缺失产物
   - 若所有任务已 `- [x]`：祝贺，建议归档
   - 否则：继续实施

4. **读上下文文件**

   读 specmark 变更目录（`specmark/changes/<name>/`）中每个产物文件。
   文件取决于变更类型：
   - **长程变更**（有 specs/ 目录）：proposal、design、tasks、specs 下所有 delta spec
   - **短程变更**（无 specs/ 目录）：proposal、design、tasks

5. **显示当前进度**

   基于步骤 2 的 `check_phase.sh tasks` 输出显示：
   - 进度："N/M 任务完成"（用脚本的 `completed`/`total` 值）
   - 原始任务 vs 收敛任务进度与收敛轮数（用脚本的 `original_*`、`convergence_*`、`convergence_rounds` 值）
   - 阻塞任务清单（用脚本的 `blocked`/`blocked_items` 值）
   - 剩余任务概览
   - 当前状态指引（用脚本的 `all_original_done`/`all_done` 判断）
   - 若 `all_done=true`：所有任务已完成，建议归档

6. **实施任务（循环直到完成或阻塞）**

   **严格顺序 —— 不跳过。** 按 `tasks.md` 中出现的精确顺序处理任务。任务 N+1 仅在任务 N 标记 `- [x]` 后才能开始。当较早任务仍 `- [ ]` 时绝不跳到更晚任务 —— 即使更晚任务看起来更易、能解锁他人、或更有趣。离开任务 `- [ ]` 的唯一允许理由是真正的阻塞，此时你 PAUSE（见下）—— 不跳过。

   按顺序对每个任务：
   - 显示正在做哪个任务（如 "任务 3/7：<描述>"）
   - **根据 domain 执行**（从 proposal.md 的 `<!-- domain: <type> -->` 读取，默认 `code`）：
     - `code`：做所需代码改动
     - `doc`：撰写/编辑文档内容
     - `event`：执行行动项并记录结果
     - `design`：创建设计产出
     - `research`：执行分析并记录结论
     - `general`：执行任务描述中的行动
   - 保持改动最小且聚焦于那一项任务
   - **立即**在任务文件中标记完成：`- [ ]` → `- [x]`
   - **若传了 `--auto-commit`（仅 `code` 域生效）**：立即提交，**只 add 本任务改动的代码文件**（`tasks.md` 翻转不入提交，与「活动 changes 不入库」约定兼容）：
     ```bash
     git add <本任务改动的文件>
     git commit -m "feat(<name>): [T###] <任务简述>"
     ```
     仅 git 仓库生效；非 git 跳过并告知。提交失败（如 pre-commit 钩子拒绝）→ 暂停循环，报告错误，不跳过。
     非 `code` 域传入 `--auto-commit` 时静默跳过并告知用户：“auto-commit 仅 code 域生效”。
   - 然后才前进到下一个任务

   **暂停条件：**
   - 任务不清 → 请求澄清。判定"不清"的启发式（满足任一即暂停）：
     - `code` 域：任务描述无交付物标识（文件路径）—— 无处下手
     - 非 `code` 域：任务描述无可验证交付物（无 `→ <标识>` 且无具体产出描述）
     - 任务描述含禁用短语（见 propose.md §2 定义的禁用短语清单）
     - 任务描述 <10 字（规格不足）
     - 任务描述无可验证的完成标准（"做完了"无法判定）
   - 实施暴露设计问题 → 建议更新产物
   - 遇错误或阻塞 → 报告并等待指引
   - 用户打断

   **暂停标记约定：** PAUSE 时把当前任务标记为阻塞态 `- [~]`，行尾附原因（`- [~] [T003] [P2] <描述> — blocked: <原因>`）；恢复实施时改回 `- [ ]`。`[~]` 在 `check_phase.sh tasks` 与 `status.sh` 计数中显性暴露（`blocked`/`blocked_items` 字段），归档门禁把阻塞任务计为未完成。

7. **完成或暂停时显示状态**

   显示：
   - 本次会话完成的任务
   - 总体进度："N/M 任务完成"
   - 若全部完成：建议归档
   - 若暂停：解释原因并等待指引

**实施中输出**

```
## 实施中：<change-name>

正在做任务 3/7：<任务描述>
[...实施中...]
✓ 任务完成

正在做任务 4/7：<任务描述>
[...实施中...]
✓ 任务完成
```

**完成时输出**

```
## 实施完成

**变更：** <change-name>
**进度：** 7/7 任务完成 ✓

### 本次会话完成
- [x] 任务 1
- [x] 任务 2
...

所有任务完成！可归档此变更。
```

**暂停时输出（遇问题）**

```
## 实施暂停

**变更：** <change-name>
**进度：** 4/7 任务完成

### 遇到问题
<问题描述>

**选项：**
1. <选项 1>
2. <选项 2>
3. 其他方法

你想怎么做？
```

**Guardrails**

- **不跳过任务** —— 按 `tasks.md` 顺序执行；任务仅在前一个 `- [x]` 后才能开始。若更晚任务看起来诱人或似能解锁他人，先完成当前。留任务未完成去前进绝不允许 —— 只有真正阻塞才暂停（见下）
- 持续推进任务直到完成或阻塞
- 开始前总读上下文文件（来自 apply 指令输出）
- 若任务歧义，实施前暂停并问
- 若实施暴露问题，暂停并建议产物更新
- 保持代码改动最小且限定于每项任务
- 完成每个任务后立即更新复选框
- 遇错误、阻塞或不清需求时暂停 —— 不猜
- 用 specmark 变更目录的 contextFiles，不假设特定文件名

---

## 实施前关键审查

**🔴 CHECKPOINT · 🛑 STOP：进入实施循环（步骤 6）前必须完成本节 4 项检查。任一项失败则停在 apply、不进入循环，先建议修复。这是 30 秒 sanity check，在写任何代码前廉价地捕获问题。**

在步骤 5（显示当前进度）之后、步骤 6（实施任务循环）**之前**，对 `tasks.md` 做关键审查。

**检查（进入循环前全部必须通过）：**

1. **占位符扫描** —— 由确定性脚本承载：跑 `python3 $SKILL/scripts/check_refs.py --project <project-root> --change <name>`，`placeholder` ERROR 必须为零（propose.md §2 禁用短语清单）。
2. **文件路径存在性** —— 同一脚本输出的 `path-missing` WARN 逐条确认：路径应由更早任务创建的可放行，否则规格不足。
3. **隐藏依赖检查** —— 对每个任务 N，验证任务 N+1 所需确实由任务 N（或更早）产出。顺序执行意味着缺失依赖阻塞整条链。（语义判断，由 agent 承载。）
4. **NEEDS CLARIFICATION 扫描** —— 同一脚本输出的 `needs-clarification` INFO 列出条目。若任一项影响早期任务，**现在**暴露给用户，在开始前，而非实施中途停滞。

**失败时：**

- 脚本 ERROR 非零 → 建议 `/specmark propose` 修 `tasks.md` 后再 apply。不静默自己修任务；那是 propose 的职责。
- 若发现隐藏依赖 → 建议通过 `/specmark propose` 重排或拆分任务。
- 若 NEEDS CLARIFICATION 项阻塞 → 提示用户解决（或接受记录的默认值）后进入循环。

**成功时：** 宣布"关键审查通过"并前进到步骤 6。

## Git Worktree 隔离（非平凡变更推荐）

并行前按 [任务计划和验收门](task-plan.md) 运行只读 plan；同一时刻只选一个未冲突的组。同组任务分配独立 worktree，协调者负责合并与统一验收，不让多个执行者同时更新同一份 tasks.md。使用 [独立进度与断点续跑](worktree-run.md) 将每个执行者的检查点保存在自己的 Git 元数据中。

对触及 **≥3 个文件**或跨多次会话的变更，考虑在步骤 6 前用 git worktree 隔离实施：

```bash
git worktree add ../<change-name>-worktree
cd ../<change-name>-worktree
```

**为什么：**

- 保持主工作树干净，便于并行做其他变更
- 实施走偏时易整体丢弃（`git worktree remove`）
- `tasks.md` 复选框与任何进行中 commit 与其他分支隔离
- 自然配对 `propose.md` §3 的 TDD 每任务一 commit 纪律

**跳过条件（明确判定）：** 满足以下任一即跳过 worktree 创建：

- 单文件改动
- 用户已在 dedicated branch 上工作（用 `git branch --show-current` 检查；分支名非 `main`/`master` 即视为 dedicated）
- 变更预计单次会话内完成

满足跳过条件时不创建 worktree，直接在当前分支实施。

## 完成：自动 Converge

当步骤 7 报告"全部完成"（每个任务 `- [x]`），自动进入 `converge` 对账代码与 spec，不等待用户确认。

**为什么自动 converge：** archive 把变更目录移入 `archive/` 且难以干净撤销。Converge 在漂移还廉价可修时捕获常见失败模式（实施偏离 spec：缺失边界 case、部分覆盖、静默矛盾）。跳过 converge 意味着归档一个代码未完全匹配 spec 的变更 —— 这会损坏 spec 作为未来变更真相来源的地位。

**converge 完成后：**

1. 无追加任务 → 展示收敛结果，自动衔接下一步
2. 有追加任务 → 展示追加的任务 → 自动回到 `apply` 关闭它们 → 再次 converge → 循环上限由脚本计数强制：每轮 converge 后跑 `bash $SKILL/scripts/check_phase.sh tasks <name>` 读 `convergence_rounds`，**> 3** 由 converge 强制停止并展示 3 轮摘要（与 converge.md、SKILL.md「自动链失败模式」表一致）

**converge 彻底完成后：** 汇报验证结果和未完成项。没有待决事项则直接收尾，不自动归档。

**更新后的完成输出：**

```
## 实施完成

**变更：** <change-name>
**进度：** N/N 任务完成 ✓

自动进入 converge 对账…
```

**Fluid Workflow Integration**

本子命令支持"对变更操作"模型：

- **可随时调用**：产物未全完成前（若任务存在）、部分实施后、与其他操作交错
- **允许产物更新**：若实施暴露设计问题，建议更新产物 —— 非阶段锁定，灵活工作
- **完成后自动衔接 converge**：所有任务 `- [x]` 后自动对账，不等待用户确认
