#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# test_field_report.py — ci/suites/distro/fixtures/airymax-field-report.sh 契约回归测试
#
# 该脚本负责把会话内 run-field.sh 的取证行在冒烟结论之前送上串口。它运行
# 于已登录的图形会话，CI 宿主机没有该环境；这里用 PATH 沙箱提供伪
# loginctl，用 done/stream 与 boot_id 控制输入，逐项验证原文转发、跨开机
# 文件不认、以及两段等待（会话、驱动）各自的诊断行。
#
# Author: Liren Wang <wangliren@spharx.cn>
# Version: 0.0.5
# ===========================================================================

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import fakes

SCRIPT = (Path(__file__).resolve().parents[3] / "ci" / "suites" / "distro" /
          "fixtures" / "airymax-field-report.sh")
BOOT_STATE = Path(__file__).resolve().parents[2] / "desktop" / "boot_state.sh"
CON = Path(__file__).resolve().parents[2].parent / "system" / "scripts" / "con.sh"
BASH = shutil.which("bash") or "/bin/bash"

BOOT_ID = "test-boot"
LINES = ("AIRYMAX-FIELD|brand|AirymaxOS\n"
         "AIRYMAX-FIELD|stage|desktop\n")


class FieldReportTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.dir = self.root / "field"
        self.dir.mkdir()
        self.boot = self.root / "boot_id"
        self.boot.write_text(f"{BOOT_ID}\n", encoding="utf-8")
        (self.root / "ttyS0").touch()
        (self.root / "console").touch()
        self.active = self.root / "console_active"
        self.active.write_text("tty0 tty1\n", encoding="utf-8")
        fakes.link_tools(self.bin)
        fakes.report_tools(self.bin)

    def tearDown(self):
        self._tmp.cleanup()

    def report(self, done=None, stream=LINES, **extra):
        if done is not None:
            (self.dir / "done").write_text(done, encoding="utf-8")
        if stream is not None:
            (self.dir / "stream").write_text(stream, encoding="utf-8")
        env = {
            "PATH": str(self.bin),
            "AIRYMAX_FIELD_DIR": str(self.dir),
            "AIRYMAX_FIELD_WAIT": "0",
            "AIRYMAX_SESSION_WAIT": "0",
            "AIRYMAX_BOOT_ID_FILE": str(self.boot),
            "AIRYMAX_BOOT_STATE": str(BOOT_STATE),
            "AIRYMAX_CON_LIB": str(CON),
            "AIRY_CON_ACTIVE": str(self.active),
            "AIRYMAX_CONSOLE": str(self.root / "console"),
            "AIRY_CON_SERIAL": str(self.root / "ttyS0"),
        }
        env.update(extra)
        return subprocess.run([BASH, str(SCRIPT)], env=env, text=True,
                              capture_output=True)

    def lines(self, res, token):
        return [line for line in res.stdout.splitlines()
                if line.startswith(token)]

    def test_forwards_stream_verbatim(self):
        res = self.report(done=BOOT_ID)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(self.lines(res, "AIRYMAX-FIELD|"),
                         LINES.splitlines())

    def test_stale_done_is_not_evidence(self):
        res = self.report(done="previous-boot")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(self.lines(res, "AIRYMAX-FIELD|"), [])
        self.assertEqual(self.lines(res, "AIRYMAX-FIELD-REPORT"),
                         [f"AIRYMAX-FIELD-REPORT reason=timeout "
                          f"cap=0 dir={self.dir}"])

    def test_missing_done_reports_timeout(self):
        res = self.report()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(self.lines(res, "AIRYMAX-FIELD-REPORT"),
                         [f"AIRYMAX-FIELD-REPORT reason=timeout "
                          f"cap=0 dir={self.dir}"])

    def test_session_absent_reports_reason(self):
        # 驱动是会话自启拉起的；会话不出现时等待不会产出 done，结论点名
        # no-session 而不是笼统的 timeout，现场可直接判断卡在会话链。
        res = self.report(done=BOOT_ID, FAKE_USER_STATE="absent")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(self.lines(res, "AIRYMAX-FIELD|"), [])
        self.assertEqual(self.lines(res, "AIRYMAX-FIELD-REPORT"),
                         ["AIRYMAX-FIELD-REPORT reason=no-session "
                          "user=amuser cap=0"])

    def test_done_without_stream_is_silent(self):
        res = self.report(done=BOOT_ID, stream=None)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(self.lines(res, "AIRYMAX-FIELD|"), [])
        self.assertEqual(self.lines(res, "AIRYMAX-FIELD-REPORT"), [])

    def test_serial_mirrors_stdout(self):
        self.report(done=BOOT_ID)
        serial = (self.root / "ttyS0").read_text(encoding="utf-8")
        self.assertEqual(serial.splitlines(), LINES.splitlines())


if __name__ == "__main__":
    unittest.main()
