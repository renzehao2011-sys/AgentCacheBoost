# experiments/ —— 每个脚本回答一个问题

这些不是产品代码，是**证据**。每个脚本回答一个具体问题，跑完把结果写进 `results/*.json`。
产品代码在上一级目录；这里的东西可以随时删，删了不会让主线塌（边界见根目录 `tests/test_layer_boundary.py`）。

## 它现在有多少是假的

`pipeline.run_once()` 用的是**确定性本地 patch**，不是真模型输出。
真模型实验全部在这里，凭 `PAP_API_KEY` 跑。所以「主线跑通」和「真模型验证过」是两件事，
别把这里的结论当成主线的能力声明。

## 一、成本结构

| 脚本 | 问题 | 结论 |
|---|---|---|
| `cache_probe.py` | 命中率由什么决定？ | 由「重复前缀占比」决定，不是协议质量。轻槽 0.496 / 富槽 0.763 |
| `bench_claims.py` | 证据缓存到底省多少？ | pytest 18 → 2 次（−89%），ROI 0.22 → 1.00 |
| `claims_audit.py` | 缓存会不会跳过该跑的？ | 漏降级 2/4 → 修后 1/4，剩的 1 例是环境漂移（原理性盲区） |
| `concurrency_check.py` | 并发/崩溃能扛吗？ | 40/40 无丢失、`kill -9` 可续写；顺带抓出 `bump()` 丢更新 |

## 二、为什么模型不出活（这是本目录的主线）

按时间顺序，每一个都在推翻前一个解释：

| 脚本 | 当时以为的原因 | 实际结论 |
|---|---|---|
| `probe_death.py` | 模型写不对代码 | 裸指令 15/15 全过；之前的 0/3 是装置 bug |
| `attribution.py` | 结构信号让模型收缩 | G1/G2/G3 全 3/3，修装置后无差异 |
| `ablation.py` | （2×2）system 还是 user 的锅 | **主因在 system**：协议 system 0/6，user 结构无损 6/6 |
| `fix_probe.py` | 逐段切除 | `# ENVELOPE` + `# TOOLS` 共 1.4KB，把 3/3 压到 0/3 |
| `granularity.py` | 任务粒度能否救 | 骨架 + 写死键名 25/30；只是「给骨架」9/30 |
| `grain_e.py` | 位置论还是脚手架论 | 各占一半：声明槽 +10 点、语义 +6 点、末尾禁令 −16 点 |
| `accept_probe.py` | 把键名写进 accept 能不能产品化 | 漂移归零但 PASS 9/30 → **否掉这条路** |
| `crossdomain.py` | 换域还成立吗 | 方向成立（3/6 vs 0/6），绝对水平不跨域 |
| `grain_pro.py` | 换更强的模型呢 | v4-pro 上全部截断，无法观测 |
| `probe_ceiling.py` | 抬预算能不能测 | 16K 下 B 收敛、ACCEPT 仍截断 → **这条链路不可测** |

## 三、实验装置本身

| 脚本 | 作用 |
|---|---|
| `gate_selfcheck.py`（在根目录） | 故障注入 10 条，验证「故意弄坏时测试一定红」 |
| `ab.py` | 真模型 A/B 与预算阶梯（`--mode floor/agentic/sweepB/selftest`） |

## 跑法

```sh
export PAP_API_KEY=... PAP_BASE_URL=https://api.deepseek.com/v1
python3 experiments/probe_death.py        # 不需要 key 的脚本也可直接跑
python3 experiments/bench_claims.py       # 本地，零成本
python3 gate_selfcheck.py                 # 装置自检，CI 里跑这条
```

结果落在 `results/*.json`，日志不保留（每次重跑覆盖）。

## 一条纪律

任何进结论的数字，必须能在这里找到对应的脚本和 `results/*.json`。
拿不出对照的改动不算完成（见根目录 `CHANGE_GATE.md`）。
