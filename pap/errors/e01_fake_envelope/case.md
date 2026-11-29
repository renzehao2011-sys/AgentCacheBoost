# e01 假信封

## 现象

`pipeline.py` 第 6 步生成信封时，NOTE 手写死了一句「规则下沉完成，测试全绿」，
而同一轮的真实 `verify` 是 `FAIL(E1)`。

## 为什么会这样

第 6 步是在接真模型之前写的，那时 verify 是桩数据，NOTE 也是编的 —— **两者都是假的，所以看不出矛盾**。
接上 `runner.drive` 之后 verify 变成真值，NOTE 却没跟着改。

## 危害

假信封比没有信封更坏：**下一跳的接手者会基于假前提开工**。
它读到「测试全绿」，会以为可以直接进入下一步，而不是先修。

## 怎么发现的

接真模型跑第一次闭环，日志里 verify=FAIL(E1) 而 NOTE 说全绿。

## 正确做法

NOTE 从真实结果生成：

```python
_note = (f"执行体 {verdict}，{len(res.turns)} 轮，"
         f"卡在 {res.aborted or '正常收敛'}。" if res.aborted else
         f"执行体 {verdict}，{len(res.turns)} 轮收敛。")
```

## 同类

这是「把观测当事实」的第一次。后面还有 e02、e03 —— 形式完全一样。
