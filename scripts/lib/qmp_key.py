#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later OR Apache-2.0
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# qmp_key.py — 通过 QMP 向 guest 重发按键，直到会话选择落定
#
# 用法: qmp_key.py SOCK LOG KEYS DEADLINE
#   SOCK     QEMU 的 QMP unix 套接字
#   LOG      guest 串口日志（选择结论写在其中）
#   KEYS     逗号分隔的 QKeyCode，如 "t"
#   DEADLINE 绝对时间（epoch 秒），到点仍未见结论即退出
#
# 引导期选择器进入原始终端时会清空输入队列，早于它送达的按键会被丢弃，
# 因此每秒重发一次，直到串口出现 AIRYMAX-SESSION choice= 行。结论一出现
# 就停止发送：此后再按下的键会落到 tty1 上已经接管的会话。
#
# 退出码：0 见到结论；3 到点未见；1 连不上套接字；5 参数不合法。
# ===========================================================================

import json
import os
import socket
import sys
import time

MARK = "AIRYMAX-SESSION choice="
CONNECT_LIMIT = 30
RETRY = 1.0


def fail(code, msg):
    print(f"qmp_key: {msg}", file=sys.stderr)
    return code


def parse(argv):
    if len(argv) != 4:
        return None
    sock, log, keys, deadline = argv
    names = keys.split(",")
    if not all(len(k) == 1 and (k.isdigit() or k.islower() and k.isalpha())
               for k in names):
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


def chosen(log):
    try:
        with open(log, "r", encoding="utf-8", errors="replace") as fp:
            return MARK in fp.read()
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


def main(argv):
    parsed = parse(argv)
    if parsed is None:
        return fail(5, "参数不合法")
    path, log, names, until = parsed
    sock = connect(path, until)
    if sock is None:
        return fail(1, f"连不上 {path}")
    if not handshake(sock):
        return fail(1, f"QMP 握手失败: {path}")
    while True:
        if chosen(log):
            sock.close()
            return 0
        if time.time() >= until:
            sock.close()
            return fail(3, f"到点未见会话结论: {log}")
        for name in names:
            press(sock, name)
        time.sleep(RETRY)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
