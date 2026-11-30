# 模块依赖图（自动生成）

由 `tools/gen_deps.py` 扫描仓内实际 `import` 生成，24 个模块。
不是设计意图 —— 谁 import 谁，就是谁依赖谁。

## 一、分层 × 反向索引（谁在用我）

```
[L0]
  build_system         ← audit, compiler, envelope, executor, llm, pipeline, regress, router, runner, runner_dual, step_run
  envelope             ← llm, pipeline, regress, router, runner, runner_dual, step_run

[L1]
  compiler             ← handoff, pipeline, regress, step_run
  router               ← pipeline, step_run
  session              ← （入口，无人依赖）

[L2]
  code_anchors         ← executor
  executor             ← pipeline, runner, runner_dual, step_run
  llm                  ← pipeline, regress
  runner               ← pipeline, runner_dual, step_run
  runner_dual          ← step_run

[L3]
  audit                ← pipeline, step_run
  claims               ← audit, ledger, pipeline, progress, router, session, step_run
  handoff              ← pipeline
  ledger               ← audit, compiler, handoff, notify, pipeline, router, step_run
  notify               ← handoff, pipeline
  progress             ← audit, pipeline, session, step_run
  store                ← audit, claims, handoff, ledger, notify, pipeline, router, step_run

[L4]
  reasoning_growth     ← （入口，无人依赖）
  select_tools         ← （入口，无人依赖）
  skel_quality         ← （入口，无人依赖）

[L5]
  gate_selfcheck       ← （入口，无人依赖）
  pipeline             ← （入口，无人依赖）
  regress              ← （入口，无人依赖）
  step_run             ← （入口，无人依赖）

```

## 二、依赖图

```mermaid
graph TD
    subgraph L0
        build_system[build_system]
        envelope[envelope]
    end
    subgraph L1
        compiler[compiler]
        router[router]
        session[session]
    end
    subgraph L2
        code_anchors[code_anchors]
        executor[executor]
        llm[llm]
        runner[runner]
        runner_dual[runner_dual]
    end
    subgraph L3
        audit[audit]
        claims[claims]
        handoff[handoff]
        ledger[ledger]
        notify[notify]
        progress[progress]
        store[store]
    end
    subgraph L4
        reasoning_growth[reasoning_growth]
        select_tools[select_tools]
        skel_quality[skel_quality]
    end
    subgraph L5
        gate_selfcheck[gate_selfcheck]
        pipeline[pipeline]
        regress[regress]
        step_run[step_run]
    end
    build_system --> audit
    claims --> audit
    ledger --> audit
    progress --> audit
    store --> audit
    store --> claims
    build_system --> compiler
    ledger --> compiler
    build_system --> envelope
    build_system --> executor
    code_anchors --> executor
    compiler --> handoff
    ledger --> handoff
    notify --> handoff
    store --> handoff
    claims --> ledger
    store --> ledger
    build_system --> llm
    envelope --> llm
    ledger --> notify
    store --> notify
    audit --> pipeline
    build_system --> pipeline
    claims --> pipeline
    compiler --> pipeline
    envelope --> pipeline
    executor --> pipeline
    handoff --> pipeline
    ledger --> pipeline
    llm --> pipeline
    notify --> pipeline
    progress --> pipeline
    router --> pipeline
    runner --> pipeline
    store --> pipeline
    claims --> progress
    build_system --> regress
    compiler --> regress
    envelope --> regress
    llm --> regress
    build_system --> router
    claims --> router
    envelope --> router
    ledger --> router
    store --> router
    build_system --> runner
    envelope --> runner
    executor --> runner
    build_system --> runner_dual
    envelope --> runner_dual
    executor --> runner_dual
    runner --> runner_dual
    claims --> session
    progress --> session
    audit --> step_run
    build_system --> step_run
    claims --> step_run
    compiler --> step_run
    envelope --> step_run
    executor --> step_run
    ledger --> step_run
    progress --> step_run
    router --> step_run
    runner --> step_run
    runner_dual --> step_run
    store --> step_run
```

## 三、层序检查

**发现未登记的越层依赖**（新增即回归）：

- compiler(L1) 依赖了更高层 ledger(L3)
- session(L1) 依赖了更高层 progress(L3)
- session(L1) 依赖了更高层 claims(L3)

### 刻意保留（不算债务）

- `router` → `claims`（L3）：Watchdog 判 drift 要读，刻意保留
- `router` → `ledger`（L3）：Watchdog 判 drift 要读，刻意保留
- `router` → `store`（L3）：Watchdog 判 drift 要读，刻意保留
