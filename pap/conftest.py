import pathlib
import sys

# 项目根（本文件所在目录）
ROOT = pathlib.Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 实验脚本住在 experiments/，测试仍按模块名 import（ab / granularity / ...）
_exp = ROOT / "experiments"
if str(_exp) not in sys.path:
    sys.path.insert(0, str(_exp))
