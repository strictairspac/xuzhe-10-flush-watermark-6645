#!/usr/bin/env python3 -I
"""隔离模式入口：python3 -I run_restore.py --input ...（见 rubbing_restore.cli）。

-I 下 sys.path 不含脚本目录，这里显式加入本文件所在的可信工具目录；
数据文件一律通过 --input 的绝对路径传入，不依赖 cwd。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from rubbing_restore.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
