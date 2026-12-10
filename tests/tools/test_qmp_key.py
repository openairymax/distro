#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# test_qmp_key.py — 按键注入助手的协议回归
#
# 助手只做一件事：连上 QMP、握手、等到选择器就绪后按秒重发，直到串口
# 出现会话结论。这里用一个只讲 QMP 的本地套接字驱动它，断言握手与
# send-key 的真实报文，而不是假定 QEMU 会接受任何拼接；另有一条用例把
# 就绪行拿掉，断言就绪之前一个键都不发——早到的键会停在固件菜单上。
#
# Author: Liren Wang <wangliren@spharx.cn>
# Version: 0.0.5
# ===========================================================================

import json
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

HELPER = Path(__file__).resolve().parents[2] / "scripts" / "lib" / "qmp_key.py"
PYTHON = shutil.which("python3") or "/usr/bin/python3"
READY = "AIRYMAX-SESSION-PICK wait=120\n"
MARK = "AIRYMAX-SESSION choice=tui"


class Server(threading.Thread):
    """最小 QMP 服务端：握手后应答 send-key，并据此在日志里落结论。"""

    def __init__(self, path, log):
        super().__init__(daemon=True)
        self.path = path
        self.log = log
        self.seen = []
        self.ready = threading.Event()

    def run(self):
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(self.path))
        srv.listen(1)
        srv.settimeout(5)
        self.ready.set()
        try:
            conn, _ = srv.accept()
        except OSError:
            srv.close()
            return
        conn.settimeout(5)
        conn.sendall(b'{"QMP": {"version": {"qemu": {}}}}\n')
        buf = b""
        while True:
            try:
                chunk = conn.recv(4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                self.seen.append(json.loads(line))
                conn.sendall(b'{"return": {}}\n')
                if self.seen[-1].get("execute") == "send-key":
                    with open(self.log, "a", encoding="utf-8") as fp:
                        fp.write(MARK + "\n")
        conn.close()
        srv.close()


class QmpKeyTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.sock = self.root / "q.sock"
        self.log = self.root / "boot.log"
        self.log.write_text("booting\n", encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def run_helper(self, *args):
        return subprocess.run([PYTHON, str(HELPER), *args],
                              text=True, capture_output=True, timeout=30)

    def test_sends_until_marker(self):
        self.log.write_text("booting\n" + READY, encoding="utf-8")
        srv = Server(self.sock, self.log)
        srv.start()
        self.assertTrue(srv.ready.wait(5))
        res = self.run_helper(str(self.sock), str(self.log), "t",
                              str(time.time() + 10))
        srv.join(5)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(srv.seen[0]["execute"], "qmp_capabilities")
        keys = [c["arguments"]["keys"][0]["data"]
                for c in srv.seen if c.get("execute") == "send-key"]
        self.assertEqual(keys, ["t"])

    def test_waits_for_pick_ready(self):
        srv = Server(self.sock, self.log)
        srv.start()
        self.assertTrue(srv.ready.wait(5))
        res = self.run_helper(str(self.sock), str(self.log), "t",
                              str(time.time() + 2))
        srv.join(5)
        self.assertEqual(res.returncode, 3, res.stderr)
        self.assertFalse([c for c in srv.seen
                          if c.get("execute") == "send-key"])

    def test_bad_key_rejected(self):
        res = self.run_helper(str(self.sock), str(self.log), "ctrl-alt",
                              str(time.time() + 10))
        self.assertEqual(res.returncode, 5)

    def test_missing_socket(self):
        res = self.run_helper(str(self.root / "gone.sock"), str(self.log),
                              "t", str(time.time() + 1))
        self.assertEqual(res.returncode, 1)


if __name__ == "__main__":
    unittest.main()
