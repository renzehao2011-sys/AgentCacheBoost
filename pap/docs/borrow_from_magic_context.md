# 从 dsh-magic-context 借什么（2026-11-26）

本机 `@elvisw/dsh-magic-context` 已装在 web profile 里，是当前会话正在用的上下文管理器。
它的机制读完了，下面逐条对照 PAP，说清「哪个能拿、哪个拿了没用、为什么」。

## 一、magic-context 的七个概念，对照 PAP

| magic-context | 它解决什么 | PAP 里对应什么 | 能不能拿 |
|---|---|---|---|
| `§N§` 标签 | 模型按标签寻址，不重复读 | 无（PAP 只有 paths） | **能**，见 B1 |
| overlay / surface | 明确「发给模型的究竟是什么」 | `build_system` 的 system 字节 | 已有等价物 |
| reclaim band | 改写 surface 只在特定时刻发生，保护缓存前缀 | system 段完全冻结 | **能**，见 B3 |
| historian | 带外角色 replay 真实前缀、只写 store | 无 | 成本高，见 B5 |
| compartment / 四层摘要 p1–p4 | 一段历史按重要性和时间降级 | anchors 两阶段（anchor / detail） | **能**，见 B1 |
| protected window | 最新结果不回收 | 无（现在可能剪掉刚看的） | **能**，见 B2 |
| three-state none/pending/landed | 落地的三态 | claims 的 BACKED/STALE | 能，见 B4 |
| execute band 65% / force band 85% | 按压力分级处置 | 无（tokens_used 只上报） | 能，见 B6 |

## 二、值得拿的四条

### B1 观察的四层结构（替代现在的两阶段）

现在 PAP 的 `observe`：小于 40 行给全文，大于给 anchors；`detail=True` 第二次给全文。
只有两档，而且**要么全给要么给骨架**，中间没有「摘要」这一层。

借 p1–p4 的思路改成四层，按需展开：

```
L0  tag       §3§ src/coupon.py                 （出现在上下文里，只占一行）
L1  summary   src/coupon.py 65 行 5 函数，含 validate 缺负数校验
L2  anchors   linenum|kind|name|signature|...   （现在这套）
L3  full      全文
```

模型说 `need: observe §3§` 逐层展开。**好处**：现在模型要么看不到、要么看全文，
中间那层「知道有什么但不用读」是缺的 —— 这正是 C2 那条结论（observational data
works ONLY if expandable）的更细版本。

### B2 保护窗口

现在没有。模型刚 observe 完的内容，下一轮可能就被剪。加一条：**最近 N 条观察不剪**，
N 按 token 量算而不是按条数（magic-context 用 5% 窗口，clamp 8k–64k）。

### B3 回收带（改写排队）

PAP 现在的矛盾：system 必须字节稳定（缓存），但 claims 和信封会变。
现在的解法是把变化全塞进 user 段 —— 能用，但把 user 撑长了。

magic-context 的办法是**排队，等到 band 才落地**。PAP 可以：
把「想进 system 的内容」排进队列，**只在 mandate 边界**（新任务开始）才合并进 system。
同一个任务内 system 一个字节不动，跨任务才更新。

### B4 claims 加 pending 态

现在是 BACKED / STALE 两态。加 `pending`（已标记、未验证）—— 模型可以说
「这条我打算这么做但还没验证」，而不是要么不记要么记成已证实。

## 三、不拿的两条

### B5 historian（带外摘要角色）

好设计，但 PAP 现在没有「长会话」这个场景：单任务 6 轮就结束，闭环自己就收尾了。
带外进程要额外一次模型调用，成本比收益高。**等真出现跨任务的长会话再考虑。**

### B6 压力分级（65%/85%）

PAP 的 tokens_used 有上限（400/1600），根本到不了 85%。**没有压力就不需要泄压阀。**
记着，等单个任务真的撑爆上下文再说。

## 四、结论

**最值得先做的是 B1（四层观察）**，因为它直接对上 C2 已验证的结论，且不需要新机制 ——
`code_anchors.py` 已经在产 L2，缺的只是 L0 的 tag 和 L1 的一行摘要。

**B2 保护窗口最便宜**，两个常量的事。

**B3 回收带是架构级的**，改动面大，等 B1/B2 有数据再说。

**注意优先级**：这些都在解决「上下文管理」，而 PAP 当前瓶颈是**温度和失败归因**（3d/3e）。
B1/B2 只有在 3d 做完、基线可信之后才有意义 —— 否则改完也测不出效果，还会被波动淹没。
