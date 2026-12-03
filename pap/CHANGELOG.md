# 变更记录

## [v1.2.4] - 2026-12-04

### 三处静默缺陷全修，基线 60/60

前三版各自修了一处「信息在链路上丢失」，这版是第三处，也是最深的：

1. **bad_source_retry 原因不回填**（v1.2.2）— 模型盲猜 5 次
2. **写错函数名被当「新增」**（v1.2.3）— 静默追加进文件
3. **`ctx_delta["delta"] = list(expand)` 只传键不传值**（本版）—
   模型看不到任何 >40 行文件的正文，只能凭印象猜分支名

### Fixed
- `list(expand)` → `[expand[k] for k in expand]`（runner.py）
- `ctx` 过滤所有 `__` 开头的内部键（原来只排除 `__same__`，
  `__error__` / `__refuse__` 会漏进模型上下文）
- 新增 `tests/test_context_hygiene.py`（2 项）锁死这两类问题

### Result
- 基线 **60/60 = 100%**（n=60，20 条 × 3 次，872s），全部 `verify: PASS(1.000)`
- g12：0/3（9–16 轮）→ 3/3（3–4 轮）
- 全 20 条平均 2.85 轮
- 191 测试全绿

### Added
- `docs/FUTURE_PROJECTS.md`：`dsh-help-me-to-ask`（引导提问）、
  `dsh-agent-teams`（并行子 agent）的复用点、已知缺陷与适配约束

### 口径
n=60，单模型 `deepseek-flash`；3 次/条只能说明这批没掉，不是稳定 100%。

---

## [v1.2.3] - 2026-12-04

### Fixed
- `executor.replace_function` 函数名写错时被当成「新增函数」静默追加进文件，
  改为显式报 `wrong_func_name`，并把原因回填给模型

---

## [v1.2.2] - 2026-12-04

### Fixed
- `bad_source_retry` 的原因不回填，模型在同一个错误上重试 5 次。
  链路：`obs_ctx["__error__"]` → `ctx_delta["error"]` → `build_user` 渲染 `error=`

### Result
- 基线 29/60 = 48% → 54/60 = 90%（14 条改善，0 条退步）

---

## [v1.2.0] - 2026-12-03

### Added
- A/B 层边界：`L0` 为纯函数（`build_system`），不得 import 上层
- `tests/test_layer_boundary.py`、`tests/test_accept_boundary.py` 强制契约

### Changed
- `build_system()` 的 system 段字节冻结，`tests/snapshot_tool.py --check` 守门

---

## [v1.1.0] - 2026-12-03

### Added
- `observe` 同一目标硬上限 2 轮
- `unsupported` 细分（`no_code_block` / `no_target` / `bad_source`）
- `set_docstring` 与 `HINT` 简写
- `runner.guard_budget()`：含「参数/签名」的任务给 8 轮，其余 6 轮

### Result
- g16：0/3 → 5/5；g05/g11：0/3 → 2/3

---

## [v1.0.0] - 2026-12-03

### Added
- 20 条金标（`golden/`），五步记录（compile/route/assemble/execute/record）
- 重复度量 `golden/repeat.py`（21 次 = 7 组 × 3）
- 真模型驱动 `runner.drive()`，`pipeline --model` 委派
- `envelope.check_report()` 与 `literal_template` 信封模板

### Result
- 首轮 13/20 = 65%，五步记录 100%
