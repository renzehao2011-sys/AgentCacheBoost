# e04 audit_fp.py 从未运行过

## 现象

`PLAN.md` 的 Sprint 1 把「自审假阳性」写成已完成。脚本 `experiments/audit_fp.py` 确实存在，
`results/` 里却**没有任何它的输出**。

## 为什么

`experiments/audit_fp.py` 里 `import audit` 直接失败 —— 从仓根直接跑时 sys.path 不含仓根。
也就是说：**这个脚本写好之后一次都没成功跑过**。

## 危害

「文件存在」被当成了「功能完成」。这是最隐蔽的一类欠账：
代码审查看不出来，测试也不会覆盖（它不在 tests/ 里）。

## 正确做法

1. 修 sys.path
2. **接进 `run.sh`** —— 不进入口的东西，等于不存在
3. 结果存 `results/audit_fp.json`

修完后实测：假阳性 0/14、漏报 0/5。

## 同类防线

`tools/check_base_state.py` 同时接进入口，并写了 `tests/test_golden_health.py` 做守卫。
