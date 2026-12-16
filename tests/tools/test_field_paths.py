#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# test_field_paths.py — 实机取证驱动的安装态路径形态回归
#
# ci/suites/distro/run-field.sh 按自身位置求采集器路径（${SELF_DIR}/tools/…），
# 而套件目录里没有 tools/ 这一层：采集器住在父仓 ci/tools。于是「能跑」这件事
# 只由安装清单的落盘形状决定——验收片段把它们装到 ci/run-field.sh 与
# ci/tools/*.sh，run-image-ci 再把四个源文件注入 /run/install/repo。三处任意
# 一处挪动层级，驱动都只会在目标机首启时以「缺少采集器」失败，而 CI 全绿。
#
# 本文件把三处声明对账：驱动里的相对路径、验收片段的落盘路径、注入清单的源
# 文件。四者只允许一种组合，且自启项必须指向驱动真正的落盘位置。
#
# Author: Liren Wang <wangliren@spharx.cn>
# Version: 0.0.5
# ===========================================================================

import posixpath
import re
import unittest
from pathlib import Path

DISTRO = Path(__file__).resolve().parents[2]
PARENT_CI = DISTRO.parent / "ci"
CI = PARENT_CI / "suites" / "distro"
KICK = CI / "kickstart" / "acceptance.part"
DRIVER = CI / "run-field.sh"
IMAGE = CI / "run-image-ci.sh"
ADDS = re.compile(r'ADDS\+=\("\$\{(SUITE_DIR|CI_ROOT)\}"?/([^"]+)"\)')

INSTALL = re.compile(
    r'install -m \d+ /run/install/repo/(\S+)[\s\\]+"\$\{root\}([^"]+)"')
COLLECT = re.compile(r'^COLLECT="\$\{SELF_DIR\}/([^"]+)"', re.MULTILINE)
AUTOSTART = re.compile(
    r"^Exec=(\S*run-field\.sh)$", re.MULTILINE)


def installed():
    """返回验收片段声明注入的源文件名到落盘路径的映射。"""
    return dict(INSTALL.findall(KICK.read_text(encoding="utf-8")))


def added():
    """返回 run-image-ci 注入清单里 ci/ 相关源文件的仓库内路径。"""
    roots = {"SUITE_DIR": CI, "CI_ROOT": PARENT_CI}
    text = IMAGE.read_text(encoding="utf-8")
    return {posixpath.normpath(str(roots[token] / rel))
            for token, rel in ADDS.findall(text)}


class FieldPathTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.map = installed()
        cls.root = posixpath.dirname(cls.map["run-field.sh"])

    def test_driver_collector(self):
        """驱动求出的采集器位置就是安装清单的落盘位置。"""
        rel = COLLECT.search(DRIVER.read_text(encoding="utf-8")).group(1)
        self.assertEqual(posixpath.join(self.root, rel),
                         self.map[posixpath.basename(rel)])

    def test_driver_audit(self):
        """直读面取证与采集器同目录：驱动按采集器目录找兄弟文件。"""
        rel = COLLECT.search(DRIVER.read_text(encoding="utf-8")).group(1)
        audit = posixpath.join(
            posixpath.dirname(self.map[posixpath.basename(rel)]),
            "tui_sys_audit.sh")
        self.assertEqual(audit, self.map["tui_sys_audit.sh"])

    def test_collector_lib(self):
        """两个采集器都按 ../lib/log.sh 找日志原语，落盘层级必须成立。"""
        for name in ("tui_field_collect.sh", "tui_sys_audit.sh"):
            src = PARENT_CI / "tools" / name
            if "../lib/log.sh" not in src.read_text(encoding="utf-8"):
                continue
            lib = posixpath.normpath(
                posixpath.join(posixpath.dirname(self.map[name]), "../lib/log.sh"))
            self.assertEqual(lib, self.map["log.sh"], name)

    def test_autostart_exec(self):
        """自启项指向驱动落盘位置，而不是仓库内路径。"""
        execs = AUTOSTART.findall(KICK.read_text(encoding="utf-8"))
        self.assertEqual([self.map["run-field.sh"]], execs)

    def test_added_sources(self):
        """注入清单覆盖四个源文件，且它们在仓库里真实存在。"""
        got = added()
        want = {
            f"{CI}/run-field.sh",
            f"{PARENT_CI}/tools/tui_field_collect.sh",
            f"{PARENT_CI}/tools/tui_sys_audit.sh",
            f"{PARENT_CI}/lib/log.sh",
        }
        self.assertTrue(want <= got, sorted(want - got))
        for path in want:
            self.assertTrue(Path(path).is_file(), path)

    def test_installed_sources(self):
        """落盘清单里的每个源文件名都能从注入清单找到对应文件。"""
        got = added()
        sources = {
            Path(p).name for p in got
        }
        for name in ("run-field.sh", "tui_field_collect.sh",
                     "tui_sys_audit.sh", "log.sh"):
            self.assertIn(name, sources)
            self.assertTrue(self.map[name].startswith(self.root + "/"), name)


if __name__ == "__main__":
    unittest.main()
