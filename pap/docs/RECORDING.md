# 记录规范（本项目执行版）

**规范原文**：[`error-dataset/SPEC.md`](../../error-dataset/SPEC.md)
**档案仓库**：[`error-dataset/`](../../error-dataset/)（独立 git 仓库）

## 以后就这么执行

| 触发 | 记到哪 | 一句话判据 |
|---|---|---|
| 有日志/commit 的错误 | `error-dataset/errors/ERR-NNN-*.md` | 有代码位置 |
| 「AI 说了某类话，我信了」 | `error-dataset/ai-patterns/AI-PAT-NNN-*.md` | 能写出触发词 |
| 选 A 不选 B 且代价不小 | `error-dataset/decisions/ADR-NNN-*.md` | 能写出放弃了什么 |
| 判据类金标 | `golden/cases/*.json` | 能写成断言 |
| 判据无法断言的 | `error-dataset/golden/GLD-NNN-*.md` | 这是写 md 的唯一理由 |

## 三条硬规矩

1. **现象必须贴原文**，不是我的总结。
2. **根因落在机制上**，不是「我粗心」。追到机制层就停，通常 2–3 层。
3. **预防必须是一条能立刻执行的动作**，不是「加强注意」。

## 一条项目级禁令

**不许用「能力不足 / 无法实现」解释失败。**

必须给出失败点的代码坐标。指不出具体哪一行导致做不到的，
结论就是「还没查清」，不是「做不到」。

> 依据：本项目四次「模型做不到」，四次都是链路上丢了信息。
> 见 `error-dataset/ai-patterns/AI-PAT-001-cannot-means-incapable.md`

## 为什么不按原来的七阶段 SOP

原 SOP 的七阶段里，本项目实际只跑了两个（定口径、可执行验证）。
没在跑的阶段不是流程，是文档债务。已压成三阶段：**定口径 → 生成+挑战（同一轮换 prompt）→ 终审发布**。
详见 `error-dataset/decisions/ADR-002-compress-four-templates.md`。
