#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# test_desktop_ready.py — 桌面登录链就绪探针契约回归测试
#
# 探针的职责是把「桌面能进」转换成宿主机可判定的串口标记与退出码。
# 用伪 loginctl/systemctl 精确控制 lightdm 单元状态、会话类别与状态，
# 每个用例只破坏一个前提，验证成功标记、失败标记与有界轮询。
#
# Author: Liren Wang <wangliren@spharx.cn>
# Version: 0.0.5
# ===========================================================================

import configparser
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

import fakes

BASE = Path(__file__).resolve().parents[2]
SCRIPT = BASE / "desktop" / "desktop_ready.sh"
UNIT = BASE / "desktop" / "airymax-desktop-ready.service"
UI = BASE.parent / "system" / "scripts" / "ui.sh"
CON = BASE.parent / "system" / "scripts" / "con.sh"
BASH = shutil.which("bash") or "/bin/bash"
READY = "AIRYMAX-DESKTOP-READY"
FAIL = "AIRYMAX-DESKTOP-FAIL"
DIAG = "AIRYMAX-DESKTOP-DIAG"
SESSION = """\
[Desktop Entry]
Name=UKUI
Comment=UKUI session
Exec=ukui-session
Type=Application
"""


class DesktopReadyTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.bin = self.root / "bin"
        self.xs = self.root / "xsessions"
        self.logs = self.root / "lightdm"
        self.bin.mkdir()
        self.xs.mkdir()
        self.logs.mkdir()
        fakes.link_tools(self.bin)
        fakes.write(self.bin, "loginctl", fakes.LOGINCTL)
        fakes.write(self.bin, "systemctl", fakes.SYSTEMCTL)
        fakes.write(self.bin, "journalctl", fakes.JOURNALCTL)
        fakes.write(self.bin, "ukui-session", "#!/bin/sh\nexit 0\n")
        self.write_session(SESSION)
        self.setup_screen()

    def setup_screen(self, active="tty0 ttyS0", vt="tty1"):
        self.vt_dir = self.root / "dev"
        self.vt_dir.mkdir(exist_ok=True)
        self.console_active = self.root / "console-active"
        self.console_active.write_text(f"{active}\n", encoding="utf-8")
        self.vt_active = self.root / "vt-active"
        self.vt_active.write_text(f"{vt}\n", encoding="utf-8")
        (self.vt_dir / vt).write_text("", encoding="utf-8")

    def screen(self, vt="tty1"):
        return (self.vt_dir / vt).read_text(encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def write_session(self, body):
        (self.xs / "ukui.desktop").write_text(body, encoding="utf-8")

    def journal(self, logs):
        log_dir = self.root / "journal"
        log_dir.mkdir(exist_ok=True)
        for unit, body in logs.items():
            (log_dir / unit).write_text(body, encoding="utf-8")
        return {"FAKE_JOURNAL_DIR": str(log_dir)}

    def run_probe(self, *args, **extra):
        self.serial = self.root / "ttyS0"
        self.serial.write_text("", encoding="utf-8")
        env = {"PATH": str(self.bin), "HOME": str(self.root),
               "AIRYMAX_READY_WAIT": "0", "AIRYMAX_READY_POLL": "1",
               "AIRYMAX_XSESSIONS_DIR": str(self.xs),
               "AIRYMAX_LIGHTDM_LOG": str(self.logs),
               "AIRYMAX_CONSOLE_ACTIVE": str(self.console_active),
               "AIRYMAX_VT_ACTIVE": str(self.vt_active),
               "AIRYMAX_UI_LIB": str(UI),
               "AIRYMAX_CON_LIB": str(CON),
               "AIRY_CON_SERIAL": str(self.serial),
               "UI_CONSOLE": str(self.root / "console"),
               "AIRYMAX_VT_DIR": str(self.vt_dir)}
        env.update(extra)
        return subprocess.run([BASH, str(SCRIPT), *args], env=env,
                              text=True, capture_output=True)

    def serial_text(self):
        return self.serial.read_text(encoding="utf-8")

    def test_ready(self):
        res = self.run_probe()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("AIRYMAX-BOOT-HEALTH failed=0", res.stdout)
        self.assertIn(
            f"{READY} unit=lightdm class=greeter type=x11", res.stdout)
        self.assertNotIn(FAIL, res.stdout)
        self.assertNotIn("AIRYMAX-UNIT-STATE|", res.stdout)
        self.assertIn("[ 8/9 ] desktop         ok   unit=lightdm "
                      "class=greeter session=1", res.stdout)

    def test_marker_reaches_the_serial_console(self):
        """单元的 stdout 只进 journal，宿主机读的是串口：标记必须自己走通道。"""
        res = self.run_probe()
        self.assertEqual(res.returncode, 0, res.stderr)
        serial = self.serial_text()
        self.assertIn(f"{READY} unit=lightdm", serial)
        self.assertIn("AIRYMAX-BOOT-HEALTH failed=0", serial)
        self.assertIn("[ 8/9 ] desktop", serial)

    def test_evidence_reaches_the_serial_console(self):
        res = self.run_probe(FAKE_LIGHTDM="inactive",
                             FAKE_ACTIVE_STATE="inactive",
                             FAKE_SUB_STATE="dead")
        self.assertEqual(res.returncode, 1)
        serial = self.serial_text()
        self.assertIn(f"{DIAG} unit ActiveState=inactive", serial)
        self.assertIn(f"{FAIL} unit=lightdm", serial)

    def test_stage_line_follows_the_verdict(self):
        res = self.run_probe(FAKE_FAILED_UNITS="sssd.service")
        self.assertEqual(res.returncode, 1)
        self.assertIn("[ 8/9 ] desktop         FAIL reason=boot", res.stdout)

    def test_degraded_units(self):
        res = self.run_probe(FAKE_FAILED_UNITS="sssd.service upower.service")
        self.assertEqual(res.returncode, 1)
        self.assertIn("AIRYMAX-BOOT-DEGRADED failed=2 "
                      "units=sssd.service,upower.service", res.stdout)
        self.assertNotIn(READY, res.stdout)

    def test_degraded_reports_evidence(self):
        res = self.run_probe(FAKE_FAILED_UNITS="upower.service",
                             **self.journal({"upower.service":
                                             "upowerd: exit 1\n"}))
        self.assertEqual(res.returncode, 1)
        self.assertIn("AIRYMAX-UNIT-STATE|upower.service|ActiveState=active",
                      res.stdout)
        self.assertIn("AIRYMAX-UNIT-JOURNAL|upower.service|upowerd: exit 1",
                      res.stdout)
        self.assertIn("AIRYMAX-BOOT-DEGRADED failed=1 units=upower.service",
                      res.stdout)
        self.assertNotIn(READY, res.stdout)

    def test_evidence_folds_non_ascii(self):
        res = self.run_probe(FAKE_FAILED_UNITS="upower.service",
                             **self.journal({"upower.service":
                                             "电池服务异常退出\n"}))
        self.assertEqual(res.returncode, 1)
        self.assertIn("AIRYMAX-UNIT-JOURNAL|upower.service|", res.stdout)
        for line in res.stdout.splitlines():
            self.assertTrue(line.isascii(), line)

    def test_evidence_is_bounded(self):
        body = "".join(f"line{n}\n" for n in range(40))
        res = self.run_probe(FAKE_FAILED_UNITS="upower.service",
                             AIRYMAX_UNIT_LOG="3",
                             **self.journal({"upower.service": body}))
        self.assertEqual(res.returncode, 1)
        logs = [ln for ln in res.stdout.splitlines()
                if ln.startswith("AIRYMAX-UNIT-JOURNAL|")]
        self.assertEqual(len(logs), 3)

    def test_boot_state_missing(self):
        res = self.run_probe(AIRYMAX_BOOT_STATE=str(self.root / "absent.sh"))
        self.assertEqual(res.returncode, 1)
        self.assertIn(f"{FAIL} reason=boot-state", res.stdout)
        self.assertNotIn(READY, res.stdout)

    def test_online_session_is_ready(self):
        res = self.run_probe(FAKE_STATE="online")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn(READY, res.stdout)

    def test_greeter_service_family(self):
        res = self.run_probe(FAKE_SERVICE="lightdm-greeter")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn(READY, res.stdout)

    def test_foreign_session_service(self):
        res = self.run_probe(FAKE_SERVICE="gdm")
        self.assertEqual(res.returncode, 1)
        self.assertIn(FAIL, res.stdout)

    def test_lightdm_inactive(self):
        res = self.run_probe(FAKE_LIGHTDM="inactive")
        self.assertEqual(res.returncode, 1)
        self.assertIn(FAIL, res.stdout)
        self.assertNotIn(READY, res.stdout)

    def test_no_session(self):
        res = self.run_probe(FAKE_SESSIONS_ON="0")
        self.assertEqual(res.returncode, 1)
        self.assertIn(FAIL, res.stdout)

    def test_autologin_session_is_ready(self):
        res = self.run_probe(FAKE_SERVICE="lightdm-autologin",
                             FAKE_CLASS="user")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn(f"{READY} unit=lightdm class=user type=x11", res.stdout)
        self.assertNotIn(DIAG, res.stdout)

    def test_foreign_class_rejected(self):
        res = self.run_probe(FAKE_CLASS="manager")
        self.assertEqual(res.returncode, 1)
        self.assertIn(FAIL, res.stdout)

    def test_not_x11(self):
        res = self.run_probe(FAKE_TYPE="tty")
        self.assertEqual(res.returncode, 1)
        self.assertIn(FAIL, res.stdout)

    def test_closing_session(self):
        res = self.run_probe(FAKE_STATE="closing")
        self.assertEqual(res.returncode, 1)
        self.assertIn(FAIL, res.stdout)

    def test_session_missing(self):
        (self.xs / "ukui.desktop").unlink()
        res = self.run_probe()
        self.assertEqual(res.returncode, 1)
        self.assertIn("reason=session", res.stdout)
        self.assertNotIn(READY, res.stdout)

    def test_session_without_exec(self):
        self.write_session("[Desktop Entry]\nName=UKUI\nType=Application\n")
        res = self.run_probe()
        self.assertEqual(res.returncode, 1)
        self.assertIn("reason=session", res.stdout)

    def test_session_exec_unresolved(self):
        self.write_session("[Desktop Entry]\nExec=ukui-session-missing\n")
        res = self.run_probe()
        self.assertEqual(res.returncode, 1)
        self.assertIn("reason=session", res.stdout)

    def test_session_exec_missing_file(self):
        self.write_session("[Desktop Entry]\nExec=/nonexistent/ukui-session\n")
        res = self.run_probe()
        self.assertEqual(res.returncode, 1)
        self.assertIn("reason=session", res.stdout)

    def test_session_fails_before_wait(self):
        (self.xs / "ukui.desktop").unlink()
        started = time.monotonic()
        res = self.run_probe(AIRYMAX_READY_WAIT="30")
        elapsed = time.monotonic() - started
        self.assertEqual(res.returncode, 1)
        self.assertLess(elapsed, 10)

    def test_wait_is_bounded(self):
        started = time.monotonic()
        res = self.run_probe(AIRYMAX_READY_WAIT="2",
                             FAKE_LIGHTDM="inactive")
        elapsed = time.monotonic() - started
        self.assertEqual(res.returncode, 1)
        self.assertLess(elapsed, 10)
        self.assertIn("wait=2s", res.stdout)

    def test_wait_emits_heartbeat(self):
        res = self.run_probe(AIRYMAX_READY_WAIT="3", AIRYMAX_READY_BEAT="1",
                             FAKE_LIGHTDM="inactive")
        self.assertEqual(res.returncode, 1)
        self.assertIn(
            "AIRYMAX-DESKTOP-WAIT elapsed=1s max=3s unit=lightdm", res.stdout)

    def test_short_wait_has_no_heartbeat(self):
        res = self.run_probe(AIRYMAX_READY_WAIT="2", AIRYMAX_READY_BEAT="6",
                             FAKE_LIGHTDM="inactive")
        self.assertEqual(res.returncode, 1)
        self.assertNotIn("AIRYMAX-DESKTOP-WAIT", res.stdout)

    def test_fail_advises_next_step(self):
        res = self.run_probe(FAKE_LIGHTDM="inactive")
        self.assertEqual(res.returncode, 1)
        self.assertIn("AIRYMAX-DESKTOP-HINT console=tty2", res.stdout)
        self.assertTrue(res.stdout.rstrip().splitlines()[-1].startswith(FAIL))

    def test_boot_degraded_advises_next_step(self):
        res = self.run_probe(FAKE_FAILED_UNITS="upower.service")
        self.assertEqual(res.returncode, 1)
        self.assertIn(
            'AIRYMAX-DESKTOP-HINT console=tty2 cmd="systemctl --failed',
            res.stdout)
        self.assertRegex(res.stdout.rstrip().splitlines()[-1],
                         rf"^{FAIL} reason=boot rc=\d+ step=health$")

    def test_markers_mirror_to_screen(self):
        res = self.run_probe(FAKE_LIGHTDM="inactive")
        self.assertEqual(res.returncode, 1)
        screen = self.screen()
        for marker in ("AIRYMAX-BOOT-HEALTH failed=0",
                       "AIRYMAX-DESKTOP-HINT console=tty2",
                       f"{FAIL} unit=lightdm"):
            self.assertIn(marker, screen)
        self.assertNotIn(DIAG, screen)

    def test_mirror_skipped_when_console_is_screen(self):
        self.setup_screen(active="ttyS0 tty1")
        res = self.run_probe(FAKE_LIGHTDM="inactive")
        self.assertEqual(res.returncode, 1)
        self.assertIn(f"{FAIL} unit=lightdm", res.stdout)
        self.assertEqual(self.screen(), "")

    def test_fail_reports_unit(self):
        res = self.run_probe(FAKE_LIGHTDM="inactive",
                             FAKE_ACTIVE_STATE="activating",
                             FAKE_SUB_STATE="start",
                             FAKE_RESULT="timeout")
        self.assertEqual(res.returncode, 1)
        self.assertIn(f"{DIAG} unit ActiveState=activating", res.stdout)
        self.assertIn(f"{DIAG} unit SubState=start", res.stdout)
        self.assertIn(f"{DIAG} unit Result=timeout", res.stdout)
        last = res.stdout.rstrip().splitlines()[-1]
        self.assertTrue(last.startswith(FAIL))

    def test_fail_reports_logs(self):
        (self.logs / "lightdm.log").write_text("seat0: waiting\n",
                                               encoding="utf-8")
        (self.logs / "seat0-greeter.log").write_text("greeter: no display\n",
                                                     encoding="utf-8")
        (self.logs / "x-0.log").write_text("Xorg: no screens found\n",
                                           encoding="utf-8")
        res = self.run_probe(FAKE_LIGHTDM="inactive")
        self.assertEqual(res.returncode, 1)
        self.assertIn(f"{DIAG} file=lightdm seat0: waiting", res.stdout)
        self.assertIn(f"{DIAG} file=greeter greeter: no display", res.stdout)
        self.assertIn(f"{DIAG} file=xorg Xorg: no screens found", res.stdout)

    def test_fail_reports_sessions(self):
        res = self.run_probe(FAKE_LIGHTDM="inactive", FAKE_TYPE="tty")
        self.assertEqual(res.returncode, 1)
        self.assertIn(f"{DIAG} session session=1 lightdm|greeter|tty|active",
                      res.stdout)

    def test_diag_is_bounded(self):
        body = "".join(f"line{i}\n" for i in range(100))
        (self.logs / "lightdm.log").write_text(body, encoding="utf-8")
        res = self.run_probe(FAKE_LIGHTDM="inactive", AIRYMAX_DIAG_LINES="3")
        self.assertEqual(res.returncode, 1)
        files = [ln for ln in res.stdout.splitlines()
                 if ln.startswith(f"{DIAG} file=lightdm")]
        self.assertEqual(len(files), 3)

    def test_session_fail_reports_diag(self):
        (self.xs / "ukui.desktop").unlink()
        res = self.run_probe()
        self.assertEqual(res.returncode, 1)
        self.assertIn(f"{DIAG} unit", res.stdout)
        self.assertIn("reason=session", res.stdout)

    def test_ready_has_no_diag(self):
        res = self.run_probe()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertNotIn(DIAG, res.stdout)

    def test_unit_contract(self):
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        parser.optionxform = str
        parser.read_string(UNIT.read_text(encoding="utf-8"))
        unit = parser["Unit"]
        service = parser["Service"]
        install = parser["Install"]
        self.assertEqual(unit["After"], "lightdm.service")
        self.assertEqual(unit["Wants"], "lightdm.service")
        self.assertEqual(unit["ConditionFileIsExecutable"], "/usr/sbin/lightdm")
        self.assertEqual(service["Type"], "oneshot")
        self.assertEqual(service["ExecStart"],
                         "/usr/lib/airymaxos/desktop/desktop_ready.sh")
        self.assertEqual(service["StandardOutput"], "journal")
        self.assertEqual(service["StandardError"], "journal+console")
        self.assertEqual(service["TimeoutStartSec"], "180")
        self.assertEqual(install["WantedBy"], "graphical.target")
        self.assertNotIn("User", service)


if __name__ == "__main__":
    unittest.main()
