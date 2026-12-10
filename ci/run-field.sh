#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later OR Apache-2.0
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# run-field.sh — 验收镜像内的 TUI 实机取证驱动
#
# 用法: /usr/lib/airymaxos/ci/run-field.sh
#   由 /etc/xdg/autostart/airymax-field.desktop 在会话内拉起，不需要参数。
#
# 对 0.0.5 出厂能力面的四格（probe-stale、render-slow、tty-small、
# display-zh）各开一个独立 pty 运行 boot-tui，从真实画面推出 observed，
# 调用唯一采集器 tools/tui_field_collect.sh 落成 .field，并把记录与逐格
# 剥离 ANSI 的原始帧分块写到标准输出与 stream 文件：每块一行
#   AIRYMAX-FIELD-CHUNK|<rid>|<seq>/<total>|<base64 片段>
# 一条记录常在数 KB，单行写串口会被 console 按行上限拆断，尾行丢掉前缀
# 后无法还原；分块后每块远低于该上限，接收端按 rid 重组并可精确定位缺块。
#
# 四格之后另取一次直读面证据（AC-A7 的运行时一半）：装 strace 的镜像上
# 再开一个 pty，把 boot-tui 放在 strace 下跑固定窗口，交 tools/tui_sys_audit.sh
# 判「TUI 自己有没有直读 /sys 或 /proc」。缺 strace 时只发一行 skip，不改变
# 四格的采集与判定——取证工具缺席是证据缺口，不是取证失败。
#
# 记录按「本机 + 本构建」幂等：同名 .field 已存在且 build/host 与本机
# 当前值一致时跳过；不一致说明是重装或换构建前留下的旧读数，先移入
# stale/ 保留原文件，再采本轮。用「文件存在」单独做跳过判据会把上一
# 个构建的取证冒充成本构建的结论。机器身份（os/build/arch/host/终端
# 尺寸）一律由采集器从本机读取，驱动不声明，也不转述。
#
# probe-stale 需要探针给出旧契约。产品镜像里的 airy-probe 是本版实现，
# 不会自发变旧；本格在 PATH 前面放一个只输出旧载荷的探针作为刺激，被
# 测的仍是镜像里的 boot-tui 与它渲染出的画面。
# ===========================================================================
set -uo pipefail

SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
COLLECT="${SELF_DIR}/tools/tui_field_collect.sh"
OUT="${AIRYMAX_FIELD_DIR:-/var/log/airymax/field}"
BOOT_ID=/proc/sys/kernel/random/boot_id

die()
{
    printf 'run-field: %s\n' "$*" >&2
    exit 1
}

finish()
{
    cat "${BOOT_ID}" >"${OUT}/done" 2>/dev/null || :
}

main()
{
    mkdir -p "${OUT}/raw" || die "无法创建 ${OUT}"
    # stream 只承载本轮记录：上一轮的 done 已被本轮覆盖，残留行会让转发
    # 把两次开机的事实混在一起。
    : >"${OUT}/stream" || die "无法重置 ${OUT}/stream"
    trap finish EXIT
    command -v python3 >/dev/null 2>&1 ||
        die "缺少 python3，无法创建 pty（包清单 distro/specs/airymaxos-system.spec:257）"
    command -v boot-tui >/dev/null 2>&1 ||
        die "缺少 boot-tui（包清单 distro/specs/airymaxos-system.spec:458）"
    [ -x "${COLLECT}" ] || die "缺少采集器: ${COLLECT}"
}

# Python 程序写在顶层：它是另一种语言，不是 shell 分支。放进函数会让
# while/if/except 关键字被当成 shell 判定点计入该函数的圈复杂度——度量只
# 剥离引号内字面量，不解析 heredoc 正文。
main "$@"
python3 - "${OUT}" "${COLLECT}" <<'PY'
import base64
import fcntl
import os
import pty
import re
import select
import shutil
import signal
import struct
import subprocess
import sys
import termios
import time

OUT, COLLECT = sys.argv[1], sys.argv[2]
ARCH = os.uname().machine
if ARCH == "arm64":
    ARCH = "aarch64"
CASES = ("probe-stale", "render-slow", "tty-small", "display-zh")
ANSI = re.compile(
    rb"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*(?:\x07|\x1b\\)|\x1b[@-_]")
CTRL = re.compile(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]")
LIMIT = 8192
CHUNK = 512
# F5 重绘：停顿读端时持续送键，让绘制写满 pty 输出队列，帧时才会超限。
F5 = b"\x1b[15~"


def strip(data):
    return CTRL.sub(b"", ANSI.sub(b"", data)).decode("utf-8", "replace")


def store(path, data):
    dest = os.path.join(OUT, path)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, "wb") as fh:
        fh.write(data)


def emit(path, data):
    b64 = base64.b64encode(
        path.encode("ascii") + b"\n" + data).decode("ascii")
    rid = os.urandom(4).hex()
    total = (len(b64) + CHUNK - 1) // CHUNK
    with open(os.path.join(OUT, "stream"), "a", encoding="utf-8") as fh:
        for seq in range(total):
            piece = b64[seq * CHUNK:(seq + 1) * CHUNK]
            line = "AIRYMAX-FIELD-CHUNK|%s|%d/%d|%s" % (
                rid, seq + 1, total, piece)
            print(line, flush=True)
            fh.write(line + "\n")
            fh.flush()


def shim():
    dest = os.path.join(OUT, "probe-bin")
    os.makedirs(dest, exist_ok=True)
    path = os.path.join(dest, "airy-probe")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("#!/bin/sh\nprintf '%s\\n' '{\"state\":\"ok\",\"events\":[]}'\n")
    os.chmod(path, 0o755)
    return dest


def launch(case, cols, rows):
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ,
                struct.pack("HHHH", rows, cols, 0, 0))
    env = os.environ.copy()
    env["TERM"] = "linux"
    if case == "probe-stale":
        env["PATH"] = shim() + ":" + env.get("PATH", "/usr/bin:/bin")
    pid = os.fork()
    if pid == 0:
        try:
            os.close(master)
            os.setsid()
            fcntl.ioctl(slave, termios.TIOCSCTTY, 0)
            os.dup2(slave, 0)
            os.dup2(slave, 1)
            os.dup2(slave, 2)
            if slave > 2:
                os.close(slave)
            os.execvpe("boot-tui", ["boot-tui"], env)
        finally:
            os._exit(127)
    return pid, master, slave


def capture(case, cols, rows, need=(), total=120.0):
    pid, master, slave = launch(case, cols, rows)
    os.set_blocking(master, False)
    buf = bytearray()
    start = time.monotonic()
    storm = case == "render-slow"
    storm_end = start + 2.6
    settle_start = None
    while time.monotonic() - start < total:
        if storm and time.monotonic() < storm_end:
            try:
                os.write(master, F5)
            except BlockingIOError:
                pass
            except OSError:
                break
            time.sleep(0.005)
            continue
        ready, _, _ = select.select([master], [], [], 0.05)
        if ready:
            try:
                chunk = os.read(master, 65536)
            except BlockingIOError:
                chunk = b""
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            if need and settle_start is None and all(m in strip(bytes(buf)) for m in need):
                settle_start = time.monotonic()
        if settle_start is not None and time.monotonic() - settle_start > 0.5:
            break
    for _ in range(20):
        try:
            os.write(master, b"q")
            break
        except BlockingIOError:
            time.sleep(0.05)
        except OSError:
            break
    time.sleep(0.3)
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        os.waitpid(pid, 0)
    except ChildProcessError:
        pass
    return strip(bytes(buf)), slave


def run_case(case):
    if case == "probe-stale":
        text, slave = capture(case, 85, 24, need=("契约载荷不合规",))
        hit = "探针" in text and "契约载荷不合规" in text
        seen = "探针=契约载荷不合规" if hit else \
            "画面未出现契约拒绝（探针行缺失或仍显示读数）"
        return seen, "pass" if hit else "fail", slave, [text]
    if case == "render-slow":
        text, slave = capture(case, 85, 24, need=("render=slow",))
        hit = "render=slow" in text
        seen = "状态栏=render=slow" if hit else "状态栏未出现 render=slow"
        return seen, "pass" if hit else "fail", slave, [text]
    if case == "tty-small":
        low, _ = capture(case, 40, 10, need=("终端过小", "40×12"))
        fold, slave = capture(case, 40, 12, need=("q 退出",))
        a = "终端过小" in low and "40×12" in low
        b = "终端过小" not in fold and "q 退出" in fold
        hit = a and b
        seen = "40x10=单行提示并写明下限;40x12=折叠版面状态栏在屏" if hit \
            else "40x10 单行提示=%s;40x12 状态栏在屏=%s" % (a, b)
        return seen, "pass" if hit else "fail", slave, [low, fold]
    text, slave = capture(case, 85, 24,
                          need=("AirymaxOS 极境", "探针", "实时", "q 退出"))
    facts = (("标题", "AirymaxOS 极境"), ("探针", "探针"),
             ("实时", "实时"), ("页脚", "q 退出"))
    hit = all(word in text for _, word in facts)
    seen = ";".join(name + "=在屏" for name, word in facts if word in text)
    miss = [name for name, word in facts if word not in text]
    if miss:
        seen += ";" + ";".join(name + "=缺" for name in miss)
    return seen, "pass" if hit else "fail", slave, [text]


def collect(case, seen, result, slave, frames):
    frame = "\n---\n".join(frames).encode("utf-8")[:LIMIT]
    store("raw/" + ARCH + "-" + case + ".frame", frame)
    emit("raw/" + ARCH + "-" + case + ".frame", frame)
    env = os.environ.copy()
    env["TERM"] = "linux"
    env["AIRYMAX_HOST_ID"] = "acceptance-" + ARCH
    rc = subprocess.call(
        [COLLECT, "--out", OUT, "--case", case, "--observed", seen,
         "--result", result, "--note", "自动采集：验收剖面（虚拟设备）"],
        stdin=slave, env=env, close_fds=True)
    os.close(slave)
    if rc != 0:
        return
    with open(os.path.join(OUT, ARCH + "-" + case + ".field"), "rb") as fh:
        emit(ARCH + "-" + case + ".field", fh.read())


def field_value(path, key):
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                if line.startswith(key + "="):
                    return line.split("=", 1)[1].strip()
    except OSError:
        pass
    return ""


def retire(path, old):
    dest = os.path.join(OUT, "stale")
    os.makedirs(dest, exist_ok=True)
    base = os.path.basename(path) + "." + \
        re.sub(r"[^A-Za-z0-9._+-]", "_", old or "unknown")
    target = os.path.join(dest, base)
    seq = 1
    while os.path.exists(target):
        target = os.path.join(dest, base + "." + str(seq))
        seq += 1
    os.replace(path, target)


def audit_trace():
    """取一次直读面证据：TUI 自身在固定窗口内有没有打开 /sys 或 /proc。"""
    tool = os.path.join(os.path.dirname(COLLECT), "tui_sys_audit.sh")
    log = os.path.join(OUT, "raw", ARCH + "-tui-syscalls.log")
    text = "AIRYMAX-TUI-AUDIT verdict=skip reason=no-strace"
    if shutil.which("strace") and os.path.exists(tool):
        os.makedirs(os.path.dirname(log), exist_ok=True)
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ,
                    struct.pack("HHHH", 24, 85, 0, 0))
        env = os.environ.copy()
        env["TERM"] = "linux"
        argv = ["strace", "-o", log, "-e",
                "trace=open,openat,openat2,readlink,readlinkat", "boot-tui"]
        pid = os.fork()
        if pid == 0:
            try:
                os.close(master)
                os.setsid()
                fcntl.ioctl(slave, termios.TIOCSCTTY, 0)
                os.dup2(slave, 0)
                os.dup2(slave, 1)
                os.dup2(slave, 2)
                if slave > 2:
                    os.close(slave)
                os.execvpe("strace", argv, env)
            finally:
                os._exit(127)
        os.set_blocking(master, False)
        end = time.monotonic() + 3.0
        while time.monotonic() < end:
            ready, _, _ = select.select([master], [], [], 0.05)
            if ready:
                try:
                    os.read(master, 65536)
                except OSError:
                    break
        try:
            os.killpg(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            os.waitpid(pid, 0)
        except ChildProcessError:
            pass
        for fd in (master, slave):
            try:
                os.close(fd)
            except OSError:
                pass
        res = subprocess.run([tool, "--from", log],
                             capture_output=True, text=True, timeout=30)
        lines = [ln for ln in res.stdout.splitlines()
                 if ln.startswith("AIRYMAX-")]
        text = "\n".join(lines) or \
            "AIRYMAX-TUI-AUDIT verdict=empty reason=no-verdict"
    blob = (text + "\n").encode()
    store("raw/" + ARCH + "-syscalls.audit", blob)
    emit("raw/" + ARCH + "-syscalls.audit", blob)


def main():
    stamp = field_value("/etc/airymaxos-build", "BUILD_ID")
    host = "acceptance-" + ARCH
    for case in CASES:
        dest = os.path.join(OUT, ARCH + "-" + case + ".field")
        if os.path.exists(dest):
            if field_value(dest, "build") == stamp and \
                    field_value(dest, "host") == host:
                print("run-field: 本机本构建已有记录，跳过 " + case,
                      file=sys.stderr)
                continue
            retire(dest, field_value(dest, "build"))
            print("run-field: 旧构建记录移入 stale 后重采 " + case,
                  file=sys.stderr)
        seen, result, slave, frames = run_case(case)
        collect(case, seen, result, slave, frames)
    audit_trace()


main()
PY
