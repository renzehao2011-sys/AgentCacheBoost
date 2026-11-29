# PAP 架构与文件关系

生成于 2026-11-27。依据是仓内实际 import 关系，不是设计意图。

## 一、分层

| 层 | 职责 | 文件 |
|---|---|---|
| L0 契约层（字节冻结） | — | build_system.py, envelope.py |
| L1 编译与路由 | — | compiler.py, router.py, session.py |
| L2 执行闭环 | — | runner.py, executor.py, code_anchors.py, llm.py, runner_dual.py |
| L3 状态与证据 | — | store.py, claims.py, ledger.py, progress.py, audit.py, handoff.py, notify.py |
| L4 工具与质检 | — | select_tools.py, skel_quality.py, reasoning_growth.py |
| L5 入口 | — | pipeline.py, regress.py, gate_selfcheck.py, step_run.py |

## 二、模块清单

### L0 契约层（字节冻结）

| 文件 | 行数 | 能做什么 | 依赖 |
|---|---|---|---|
| `build_system.py` | 188 | build_system() —— 字节级冻结的前缀构造器。 | — |
| `envelope.py` | 237 | 三区信封：META（机器区，定长前置） / DELTA（交接区，只发增量） / NOTE（人区，≤120 字）。 | build_system |

### L1 编译与路由

| 文件 | 行数 | 能做什么 | 依赖 |
|---|---|---|---|
| `compiler.py` | 154 | compiler.py —— 自然语言 → IR。编译器要笨而稳：用 MiMo / ERNIE 档，不用主档。 | build_system, ledger |
| `router.py` | 219 | router.py —— 两级事件过滤 / 订阅直通 / Watchdog。约 300 行，无 daemon。 | build_system, claims, envelope, ledger, pipeline, store |
| `session.py` | 44 | session.py —— 上下文 > 70% 强制「状态导出 + 开新 session」。 | claims, progress |

### L2 执行闭环

| 文件 | 行数 | 能做什么 | 依赖 |
|---|---|---|---|
| `runner.py` | 373 | runner.py —— 把「模型 + 执行体 + 信封」真正串成闭环（协议 §3 那条线）。 | build_system, envelope, executor |
| `executor.py` | 208 | executor.py —— Worker 只有 observe / act / verify 三原语 + 一张 all | build_system, code_anchors |
| `code_anchors.py` | 83 | code_anchors.py —— 代码的锚点化。ui_prune 的同构，但多一样东西：调用关系。 | — |
| `llm.py` | 126 | llm.py —— 每模型一个 adapter，业务逻辑零 branch。 | build_system, envelope |
| `runner_dual.py` | 170 | runner_dual.py —— 双通道：动作走原生 tool_call，信封只管交接。 | build_system, envelope, executor, runner |

### L3 状态与证据

| 文件 | 行数 | 能做什么 | 依赖 |
|---|---|---|---|
| `store.py` | 79 | 一个 app.db，一张 runs 表，不做日志系统、不做监控告警。 | — |
| `claims.py` | 191 | claims.py —— 把「我觉得做完了」变成可赖账的欠条。 | store |
| `ledger.py` | 142 | 成本账 + 认知卫生四项。不做日志系统，就这几张表。 | claims, store |
| `progress.py` | 169 | PROGRESS.md —— 下一个 session 的启动寄存器，不是日报。 | claims |
| `audit.py` | 153 | audit.py —— 七问裁判。换 hats：只看三文件 + diff --stat，禁止读 chat history | build_system, claims, ledger, progress, store |
| `handoff.py` | 54 | handoff.py —— 把人建模成一个会拖期的子 Agent（agent_human）。 | compiler, ledger, notify, store |
| `notify.py` | 92 | notify.py —— 出声资格白名单。主动性不是勇气问题，是「什么情况下才有资格出声」没定义。 | ledger, store |

### L4 工具与质检

| 文件 | 行数 | 能做什么 | 依赖 |
|---|---|---|---|
| `select_tools.py` | 51 | select_tools.py —— 按任务选工具子集，别把整个工具库塞进上下文。 | — |
| `skel_quality.py` | 42 | skel_quality.py —— 骨架质量的分级判据（将来 compiler 的验收器）。 | — |
| `reasoning_growth.py` | 37 | reasoning_growth.py —— 思考膨胀的度量。 | — |

### L5 入口

| 文件 | 行数 | 能做什么 | 依赖 |
|---|---|---|---|
| `pipeline.py` | 231 | pipeline.py —— 离线全链路：编译器 → 执行体 → 信封 → verify → 账本 → 自审 → 出声判 | audit, build_system, claims, compiler, envelope, executor, handoff, ledger, llm, notify, progress, router, runner, store |
| `regress.py` | 95 | regress.py —— 金标 20 条 × 4 模型离线回归。失败即 block merge。 | build_system, compiler, envelope, llm |
| `gate_selfcheck.py` | 127 | gate_selfcheck.py —— 故障注入：证明测试真的能抓到已知的错。 | — |
| `step_run.py` | 164 | step_run.py —— 真模型 3 步长任务：验证「运行期无人盯」到底成不成立。 | audit, build_system, claims, compiler, envelope, executor, ledger, progress, router, runner, runner_dual, store |

## 三、依赖图（只画跨层依赖）

```mermaid
graph TD
    build_sys --> envelope
    build_sys --> compiler
    led --> compiler
    build_sys --> router
    cla --> router
    envel --> router
    led --> router
    pipel --> router
    st --> router
    cla --> session
    progr --> session
    build_sys --> runner
    envel --> runner
    execu --> runner
    build_sys --> executor
    code_anch --> executor
    build_sys --> llm
    envel --> llm
    build_sys --> runner_dual
    envel --> runner_dual
    execu --> runner_dual
    run --> runner_dual
    st --> claims
    cla --> ledger
    st --> ledger
    cla --> progress
    build_sys --> audit
    cla --> audit
    led --> audit
    progr --> audit
    st --> audit
    compi --> handoff
    led --> handoff
    not --> handoff
    st --> handoff
    led --> notify
    st --> notify
    au --> pipeline
    build_sys --> pipeline
    cla --> pipeline
    compi --> pipeline
    envel --> pipeline
    execu --> pipeline
    hand --> pipeline
    led --> pipeline
     --> pipeline
    not --> pipeline
    progr --> pipeline
    rou --> pipeline
    run --> pipeline
    st --> pipeline
    build_sys --> regress
    compi --> regress
    envel --> regress
     --> regress
    au --> step_run
    build_sys --> step_run
    cla --> step_run
    compi --> step_run
    envel --> step_run
    execu --> step_run
    led --> step_run
    progr --> step_run
    rou --> step_run
    run --> step_run
    runner_d --> step_run
    st --> step_run
```

## 四、一条任务的实际路径

```
自然语言任务
  → compiler.py        编成 IR（意图 / 允许路径 / 预算）
  → router.py          两跳内直通或展开 mandate
  → build_system.py    拼字节冻结的 system + user
  → llm.py             调模型，拿到三区信封
  → envelope.py        解析 META / DELTA / NOTE
  → executor.py        observe / act / verify（act 默认 dry_run）
  → claims.py          记下「做完了」的欠条
  → audit.py           七问裁判复核
  → progress.py        写 PROGRESS.md，下一个 session 的启动寄存器
```
