#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# test_install_lib.py — 安装期打印与失败标记共享库的回归测试
#
# 库以 source 方式被 kickstart 嵌入，行为完全由环境与调用顺序决定；用例
# 用 bash 直接 source，AIRY_CONSOLE 指向临时文件，避免触碰真实 /dev。
# 覆盖阶段行格式与 AIRY_STEP、失败行的 family/reason/step/note 与退出码，
# 以及 EXIT 陷阱在 set -e 中止时补发 rc 失败行。
#
# Author: Liren Wang <wangliren@spharx.cn>
# Version: 0.0.5
# ===========================================================================

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[2] / "kickstart" / "install-lib.sh"
BASH = shutil.which("bash") or "/bin/bash"


class InstallLibTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.console = self.dir / "console"
        self.console.write_text("", encoding="utf-8")
        self.env = {"PATH": os.environ.get("PATH", ""),
                    "AIRY_CONSOLE": str(self.console)}

    def tearDown(self):
        self._tmp.cleanup()

    def sh(self, snippet, **extra):
        env = dict(self.env)
        env.update({key: str(val) for key, val in extra.items()})
        return subprocess.run([BASH, "-c", 'set -eu\n. "$1"\n' + snippet,
                               "bash", str(LIB)], env=env, text=True,
                              capture_output=True)

    def console_lines(self):
        return self.console.read_text(encoding="utf-8").splitlines()

    def test_out_writes_stdout_and_console(self):
        res = self.sh('airy_out "hello"')
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, "hello\n")
        self.assertEqual(self.console_lines(), ["hello"])

    def test_step_prints_and_records(self):
        res = self.sh('airy_step 3 7 disk\nprintf "STEP=%s\\n" "${AIRY_STEP}"')
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("AIRYMAX-INSTALL-STEP 3/7 disk", res.stdout)
        self.assertIn("STEP=3/7 disk", res.stdout)
        self.assertEqual(self.console_lines(),
                         ["AIRYMAX-INSTALL-STEP 3/7 disk"])

    def test_wait_beats_while_command_runs(self):
        """心跳必须出现，且 t= 是真实走过的秒数：负载下 sleep 会超时返回，
        条数与具体读数都不该被钉死，断言的是格式、单调性与「只走控制台」。"""
        res = self.sh('airy_step 8 10 grub\n'
                      'airy_wait grub2-mkconfig sleep 2', AIRY_BEAT=1)
        self.assertEqual(res.returncode, 0, res.stderr)
        lines = [ln for ln in self.console_lines()
                 if ln.startswith("AIRYMAX-INSTALL-WAIT")]
        self.assertTrue(lines, self.console_lines())
        pattern = (r"^AIRYMAX-INSTALL-WAIT step=8/10 grub "
                   r"name=grub2-mkconfig t=(\d+)s$")
        stamps = []
        for line in lines:
            hit = re.match(pattern, line)
            self.assertIsNotNone(hit, line)
            stamps.append(int(hit.group(1)))
        self.assertGreaterEqual(stamps[0], 1)
        self.assertEqual(stamps, sorted(stamps))
        self.assertNotIn("AIRYMAX-INSTALL-WAIT", res.stdout)

    def test_wait_passes_rc_and_quiet_output(self):
        res = self.sh('rc=0\n'
                      'airy_wait -q noisy sh -c "echo noise; exit 3" || rc=$?\n'
                      'printf "rc=%s\\n" "${rc}"', AIRY_BEAT=5)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertNotIn("noise", res.stdout)
        self.assertIn("rc=3", res.stdout)
        self.assertNotIn("AIRYMAX-INSTALL-WAIT", "".join(self.console_lines()))

    def test_wait_silent_for_fast_command(self):
        res = self.sh('airy_step 1 8 release\nairy_wait rpm true', AIRY_BEAT=1)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertNotIn("AIRYMAX-INSTALL-WAIT", "".join(self.console_lines()))

    def test_fail_reports_step_and_note(self):
        res = self.sh('airy_step 2 7 system\n'
                      'airy_fail DISK too-small "bytes=1"')
        self.assertEqual(res.returncode, 1)
        line = "AIRYMAX-DISK-FAIL reason=too-small step=2/7 system"
        self.assertIn(line + " note=bytes=1", res.stdout)
        self.assertEqual(self.console_lines(), [line + " note=bytes=1"])

    def test_fail_without_step_is_unknown(self):
        res = self.sh('airy_fail INSTALL release-pkg')
        self.assertEqual(res.returncode, 1)
        self.assertIn("AIRYMAX-INSTALL-FAIL reason=release-pkg "
                      "step=unknown", res.stdout)
        self.assertNotIn("note=", res.stdout)

    def test_trap_reports_rc(self):
        res = self.sh('airy_trap INSTALL\nfalse')
        self.assertEqual(res.returncode, 1)
        self.assertIn("AIRYMAX-INSTALL-FAIL reason=rc step=unknown "
                      "note=rc=1", res.stdout)

    def test_trap_silent_on_success(self):
        res = self.sh('airy_trap INSTALL\ntrue')
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertNotIn("FAIL", res.stdout)

    def test_out_survives_unwritable_console(self):
        res = self.sh('set +e\nairy_out hi\nprintf "rc=%s\\n" "$?"',
                      AIRY_CONSOLE=str(self.dir))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, "hi\nrc=0\n")


class InstallChannelTest(unittest.TestCase):
    """通道判定：串口优先，/dev/console 只在落点不是该串口时补写。

    产品命令行是 console=<串口> console=tty0，/dev/console 归本地屏；只写
    /dev/console 会让无头验收的 install.log 读不到阶段行与完成标记（run
    48243448192 三条装机腿即此形态）。三个注入点分别顶替串口设备、活动
    控制台表与本地屏，判定逻辑与真实 /dev 无关。
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.ser = self.dir / "ser"
        self.ui = self.dir / "ui"
        self.act = self.dir / "active"
        self.ser.write_text("", encoding="utf-8")
        self.ui.write_text("", encoding="utf-8")
        self.env = {"PATH": os.environ.get("PATH", ""),
                    "AIRY_SERIAL": str(self.ser),
                    "AIRY_ACTIVE": str(self.act),
                    "AIRY_UI": str(self.ui)}

    def tearDown(self):
        self._tmp.cleanup()

    def sh(self, snippet):
        return subprocess.run([BASH, "-c", 'set -eu\n. "$1"\n' + snippet,
                               "bash", str(LIB)], env=self.env, text=True,
                              capture_output=True)

    def test_vt_last_mirrors_to_screen(self):
        self.act.write_text("ser tty0\n", encoding="utf-8")
        res = self.sh('airy_beat "step 3"')
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.ser.read_text(encoding="utf-8"), "step 3\n")
        self.assertEqual(self.ui.read_text(encoding="utf-8"), "step 3\n")

    def test_serial_last_skips_screen(self):
        self.act.write_text("tty0 ser\n", encoding="utf-8")
        res = self.sh('airy_beat "step 4"')
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.ser.read_text(encoding="utf-8"), "step 4\n")
        self.assertEqual(self.ui.read_text(encoding="utf-8"), "")

    def test_missing_serial_falls_back_to_screen(self):
        self.act.write_text("tty0\n", encoding="utf-8")
        self.env["AIRY_SERIAL"] = str(self.dir / "absent")
        res = self.sh('airy_beat "step 5"')
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.ui.read_text(encoding="utf-8"), "step 5\n")


if __name__ == "__main__":
    sys.exit(unittest.main())
