#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later OR Apache-2.0
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# qmp_key.py — 通过 QMP 向 guest 重发按键，直到会话选择落定
#
# 用法: qmp_key.py SOCK LOG KEYS DEADLINE
#   SOCK     QEMU 的 QMP unix 套接字
#   LOG      guest 串口日志（等待行与选择结论都写在其中）
#   KEYS     逗号分隔的 QKeyCode，如 "t"
#   DEADLINE 绝对时间（epoch 秒），到点仍未见结论即退出
#
# 发键必须等 guest 的会话选择器进原始终端之后：串口出现
# `AIRYMAX-SESSION-PICK wait=` 即为其就绪信号。早到的按键不会丢在无人读的
# 队列里，而是先被固件菜单接走——GRUB 倒计时一旦收到任意键就停在菜单上
# 等回车，整台机器因此静默停滞，串口里连一行内核日志都没有。
# 就绪之后每秒重发一次，直到串口出现 AIRYMAX-SESSION choice= 行。
#
# 退出码：0 见到结论；3 到点未见；1 连不上套接字；5 参数不合法。
# ===========================================================================

import json
import os
import socket
import sys
import time

MARK = "AIRYMAX-SESSION choice="
READY = "AIRYMAX-SESSION-PICK wait="
CONNECT_LIMIT = 30
RETRY = 1.0


def fail(code, msg):
    print(f"qmp_key: {msg}", file=sys.stderr)
    return code


def _key_ok(key: str) -> bool:
    return len(key) == 1 and (key.isdigit() or key.islower() and key.isalpha())


def parse(argv):
    if len(argv) != 4:
        return None
    sock, log, keys, deadline = argv
    names = keys.split(",")
    if not all(_key_ok(key) for key in names):
        return None
    try:
        until = float(deadline)
    except ValueError:
        return None
    return sock, log, names, until


def connect(path, until):
    stop = min(until, time.time() + CONNECT_LIMIT)
    while True:
        try:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.settimeout(1.0)
            sock.connect(path)
            return sock
        except OSError:
            if time.time() >= stop:
                return None
            time.sleep(0.2)


def recv(sock):
    data = b""
    while not data.endswith(b"\n"):
        chunk = sock.recv(4096)
        if not chunk:
            return None
        data += chunk
    return data


def handshake(sock):
    try:
        if recv(sock) is None:
            return False
        sock.sendall(b'{"execute": "qmp_capabilities"}\n')
        reply = recv(sock)
    except OSError:
        return False
    return reply is not None and b"return" in reply


def seen(log, mark):
    try:
        with open(log, "r", encoding="utf-8", errors="replace") as fp:
            return mark in fp.read()
    except OSError:
        return False


def press(sock, name):
    cmd = {"execute": "send-key",
           "arguments": {"keys": [{"type": "qcode", "data": name}]}}
    try:
        sock.sendall((json.dumps(cmd) + "\n").encode())
        recv(sock)
    except OSError:
        return


def outcome(log, until):
    if seen(log, MARK):
        return 0
    if time.time() >= until:
        return 3
    return None


def step(sock, log, names, until):
    rc = outcome(log, until)
    if rc is None:
        if seen(log, READY):
            for name in names:
                press(sock, name)
        return None
    if rc == 3:
        fail(rc, f"到点未见会话结论: {log}")
    return rc


def _open(path, until):
    sock = connect(path, until)
    if sock is None:
        return None, f"连不上 {path}"
    if not handshake(sock):
        sock.close()
        return None, f"QMP 握手失败: {path}"
    return sock, None


def _loop(sock, log, names, until):
    while True:
        rc = step(sock, log, names, until)
        if rc is not None:
            sock.close()
            return rc
        time.sleep(RETRY)


def main(argv):
    parsed = parse(argv)
    if parsed is None:
        return fail(5, "参数不合法")
    path, log, names, until = parsed
    sock, err = _open(path, until)
    if sock is None:
        return fail(1, err)
    return _loop(sock, log, names, until)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
