#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# test_shell_libs.py — distro shell 脚本重复函数定义静态检查
#
# bash 后定义的同名函数会静默覆盖前一个实现，调用点的参数契约随之失效，
# 直到运行时在 set -u 下报未绑定变量才暴露。这里对 distro 内全部 shell
# 文件逐份扫描，同一文件内不得出现重名函数定义。
#
# Author: Liren Wang <wangliren@spharx.cn>
# Version: 0.0.5
# ===========================================================================

import re
import unittest
from collections import defaultdict
from pathlib import Path

DISTRO = Path(__file__).resolve().parents[2]
DEF = re.compile(r"^(?:function\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*\(\s*\)")


def dup_funcs(path):
    """返回 {函数名: [定义行号...]}，仅保留定义次数大于一的项。"""
    seen = defaultdict(list)
    for no, line in enumerate(
            path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        hit = DEF.match(line)
        if hit:
            seen[hit.group(1)].append(no)
    return {name: nos for name, nos in seen.items() if len(nos) > 1}


class ShellLibTest(unittest.TestCase):
    def test_no_dup_funcs(self):
        bad = []
        for path in sorted(DISTRO.rglob("*.sh")):
            for name, nos in dup_funcs(path).items():
                bad.append(f"{path.relative_to(DISTRO)}:{name} {nos}")
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
