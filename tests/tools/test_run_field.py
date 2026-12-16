#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# test_run_field.py — ci/suites/distro/run-field.sh 的静止等待与失败取证回归测试
#
# 驱动运行在已登录的图形会话里，CI 宿主没有该环境。这里把驱动与伪采集器
# 复制进临时目录（采集器路径按驱动自身位置求值），在 PATH 沙箱里提供伪
# boot-tui，并用一个 comm 为 dracut 的真实进程驱动「先等首启重活收尾」
# 这条路径——判据读的是 /proc，只有真进程能验证它。
#
# 三条用例分别对应实机踩到的三件事：首启重建 kdump 映像期间采样会量到
# 一台被占满的机器；探针格判负时只写「探针行缺失」无法区分采样窗口与
# 产品结论；每格耗时不写出来，卡住时看不出停在哪一格。
#
# Author: Liren Wang <wangliren@spharx.cn>
# Version: 0.0.5
# ===========================================================================

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

import fakes

DISTRO = Path(__file__).resolve().parents[2]
DRIVER = DISTRO.parent / "ci" / "suites" / "distro" / "run-field.sh"
CASES = ("probe-stale", "render-slow", "tty-small", "display-zh")
BASH = shutil.which("bash") or "/bin/bash"

# 伪 boot-tui 按 pty 尺寸决定版面：40x10 走单行下限提示，其余走完整版面。
# 探针行可由 FAKE_TUI_PROBE_ROW 覆盖，用来造「状态面落屏但结论不同」。
TUI = """\
#!/bin/sh
size=$(stty size 2>/dev/null) || size="24 85"
rows=${size% *}
cols=${size#* }
if [ "${rows}" -lt 12 ] || [ "${cols}" -lt 40 ]; then
    printf '终端过小：需要 40×12（当前 %sx%s）\\n' "${cols}" "${rows}"
    printf 'AirymaxOS 极境\\n'
    exit 0
fi
printf 'AirymaxOS 极境 OS\\n'
printf '探针  %s\\n' "${FAKE_TUI_PROBE_ROW-契约载荷不合规：探针输出不含必需字段}"
printf '实时  软实时 · 就绪 3/5 · 缺 2\\n'
printf '磁盘  单盘 · 盘 1 · 分区 2 · 安装 有记录 · 结论 一致\\n'
printf '服务  ready\\n'
printf 'render=slow\\n'
printf 'q 退出\\n'
"""

# 伪采集器只把驱动交给它的 observed/result 原样落成 .field：本模块判的是
# 驱动对画面的解读，采集器自身的契约另有 test_tui_field_collect 覆盖。
COLLECT = """\
#!/bin/sh
out=""; case=""; observed=""; result=""
while [ $# -gt 0 ]; do
    case "$1" in
    --out) shift; out=$1 ;;
    --case) shift; case=$1 ;;
    --observed) shift; observed=$1 ;;
    --result) shift; result=$1 ;;
    esac
    shift
done
arch=$(uname -m)
[ "$arch" = arm64 ] && arch=aarch64
{
    printf 'AIRYMAX-TUI-FIELD/1\\n'
    printf 'case=%s\\n' "$case"
    printf 'arch=%s\\n' "$arch"
    printf 'result=%s\\n' "$result"
    printf 'observed=%s\\n' "$observed"
    printf 'AIRYMAX-TUI-FIELD-END\\n'
} > "${out}/${arch}-${case}.field"
"""


class RunFieldTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.out = self.root / "field"
        self.arch = "aarch64" if os.uname().machine == "arm64" \
            else os.uname().machine
        fakes.link_tools(self.bin)
        stty = shutil.which("stty")
        if stty:
            (self.bin / "stty").symlink_to(stty)
        fakes.write(self.bin, "boot-tui", TUI)
        ci = self.root / "ci"
        (ci / "tools").mkdir(parents=True)
        shutil.copy(DRIVER, ci / "run-field.sh")
        fakes.write(ci / "tools", "tui_field_collect.sh", COLLECT)
        self.driver = ci / "run-field.sh"

    def tearDown(self):
        self._tmp.cleanup()

    def quiet_proc(self, seconds=3):
        """起一个 comm=dracut 的真实进程；判据读 /proc，只能由真进程驱动。

        本机的 coreutils 是多调用二进制，按文件名分派，复制成别的名字会
        直接报「unknown program」；comm 由进程自己写 /proc/self/comm 设置，
        写完再报就绪，避免与驱动的扫描抢时序。
        """
        code = ("import pathlib, time\n"
                "pathlib.Path('/proc/self/comm').write_text('dracut\\n')\n"
                "print('ready', flush=True)\n"
                f"time.sleep({seconds})\n")
        proc = subprocess.Popen([sys.executable, "-c", code],
                                stdout=subprocess.PIPE, text=True)
        self.assertEqual(proc.stdout.readline().strip(), "ready")
        proc.stdout.close()
        # 父进程必须及时回收：僵尸的 /proc/<pid>/comm 仍可读，驱动会把它
        # 当成「还在忙」而等满上限——那测的就不是退出后的过渡了。
        threading.Thread(target=proc.wait, daemon=True).start()
        return proc

    def drive(self, **extra):
        env = {"PATH": str(self.bin), "AIRYMAX_FIELD_DIR": str(self.out)}
        env.update(extra)
        return subprocess.run([BASH, str(self.driver)], env=env, text=True,
                              capture_output=True, timeout=120)

    def tokens(self, res, token):
        return [line for line in res.stdout.splitlines()
                if line.startswith(token)]

    def field(self, case):
        return (self.out / f"{self.arch}-{case}.field").read_text(
            encoding="utf-8")

    def test_first_boot_rebuild_is_waited_out(self):
        # 首启重建 kdump 映像期间机器被占满，此时采样量到的是抖动。驱动必须
        # 先等这条链退出，并把等了多久写进串口。
        proc = self.quiet_proc(3)
        try:
            res = self.drive()
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            waits = self.tokens(res, "AIRYMAX-FIELD-WAIT")
            self.assertTrue(waits, res.stdout)
            self.assertTrue(waits[0].startswith("AIRYMAX-FIELD-WAIT busy=dracut"),
                            waits[0])
            ready = self.tokens(res, "AIRYMAX-FIELD-READY")
            self.assertEqual(len(ready), 1, res.stdout)
            self.assertIn("quiescent=1", ready[0])
            waited = int(ready[0].split("waited=")[1].split()[0])
            self.assertGreaterEqual(waited, 10, ready[0])
        finally:
            proc.wait()

    def test_case_elapsed_and_field_land(self):
        res = self.drive()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        rows = self.tokens(res, "AIRYMAX-FIELD-CASE")
        self.assertEqual(len(rows), len(CASES), res.stdout)
        for row, case in zip(rows, CASES):
            self.assertIn(f"case={case}", row)
            self.assertIn("elapsed=", row)
            self.assertIn("result=pass", row)
            self.assertIn("result=pass", self.field(case))

    def test_missing_face_quotes_the_probe_row(self):
        row = "正常 · 事件 6/6 · 通道 3/4 · 见证是"
        res = self.drive(FAKE_TUI_PROBE_ROW=row)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        text = self.field("probe-stale")
        self.assertIn("result=fail", text)
        # 失败时把探针行原文写进 observed：现场据此区分采样窗口与产品结论。
        self.assertIn(f"observed=探针行=探针  {row}", text)
        # 首进程退出后画面已定，采集立即收尾而不是空等满窗口；崩溃与卡住
        # 因此从耗时上就能分开。
        elapsed = int(self.tokens(res, "AIRYMAX-FIELD-CASE")[0]
                      .split("elapsed=")[1])
        self.assertLess(elapsed, 10, res.stdout)


if __name__ == "__main__":
    unittest.main()
