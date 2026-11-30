#!/bin/sh
# 七道：自检 → 全链路 → 裁判体检 → 金标体检 → 数字口径 → 全量测试
set -e
python3 tests/snapshot_tool.py --check
python3 pipeline.py --demo
python3 gate_selfcheck.py
# 裁判假阳性：只验「能判」不够，还要验「判得准」。本地跑，无 API。实测 0/14 误报、0/5 漏报。
python3 experiments/audit_fp.py > /dev/null
# 金标体检：起始即通过的任务测的是运气不是能力（第一次跑抓出 3/20 条）。
python3 tools/check_base_state.py
# 数字口径：README 里的通过率/命中率必须带采样次数。防的是 e02/e03 那类错误第四次发生。
python3 tools/lint_numbers.py
python3 -m pytest tests -q
