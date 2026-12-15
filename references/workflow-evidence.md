# 工程实践参考：从需求到验证证据

不增加强制文件。中型或高风险变更把关键信息写入现有 proposal、design、tasks 与验收结果；小改动可压成一行。已有变更无需补历史记录。

| 阶段 | 最少记录 | 不代表什么 |
|---|---|---|
| Propose | 关键需求的 ID、来源、可观察结果；重要决策的备选与取舍 | 产物齐全不等于获准实施 |
| Analyze | 指定变更的需求是否都有任务和可执行验收条件；失败和边界是否清楚 | 规格检查不等于产品测试 |
| Converge | 对每个必验证需求写交付版本、操作、实测结果；缺证据记 UNKNOWN | 勾选、代码存在和旧版本自测不等于本次通过 |
| Archive | 同步前检查 delta；重复编号或需求标题放错章节报错，预览也执行同一校验 | 预览无写入，不等于已归档 |

示例：R-import-002 ← 管理员确认 → T018 → 候选提交 abc1234，在隔离环境调用导入入口，完整追踪到审核结果。缺真实外部依赖则记 UNKNOWN/阻塞，不写 PASS。关键设计决策另记录不采用替代方案的理由，只有触发条件变化时复审。

## 参考与取舍

- [OpenSpec 命令文档](https://github.com/Fission-AI/OpenSpec/blob/main/docs/commands.md)与[发布记录](https://github.com/Fission-AI/OpenSpec/releases)：借鉴按单变更检查与错误 delta 在归档前拒绝的思路。不引入其流程 DSL、预设或另一个归档命令。
- [GitHub Spec Kit 快速上手](https://github.github.com/spec-kit/quickstart)：借鉴将规格检查和实施验证分开。不引入插件、自动钩子或新项目目录。
- [Gotel 与 Finkelstein，1994](https://discovery.ucl.ac.uk/id/eprint/749/)：研究区分规格形成前、后的可追溯性，并指出需求来源记录常缺失。对应做法是关键需求同时记来源与后续任务/验证；研究并未测试本技能。
- [van Heesch、Avgeriou 与 Hilliard，2012](https://research.rug.nl/en/publications/a-documentation-framework-for-architecture-decisions/)：框架有工业案例评估；本技能只吸收记录理由和复审条件，不照搬全部视图，也不声称能量化降低缺陷。
