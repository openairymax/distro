#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# gen_accept_ks.py — 生成验收 ISO 的 kickstart
#
# 产品配方与验收夹具必须分离：验收所需的行为（自动登录、会话内冒烟、
# 串口判定）只存在于 B 轮镜像，绝不能进入产品 ISO。本工具读取产品
# 配方，把 ci/suites/distro/kickstart/acceptance.part 插到最后一个收尾命令（reboot 等）
# 之前，输出到源码区之外的构建目录。夹具首行是幂等标记；重复插入
# 会被拒绝，避免夹具叠加改变判定语义。
#
# 夹具需要的额外软件包以「# AIRYMAX-ACCEPTANCE-PKG 包名」逐行声明，
# 由本工具注入产品配方的 %packages 区块，而不是在 %post 里另起事务：
# 装机事务阶段缺包会直接失败并点名，装完再补则把缺包留到运行期。
# 声明行本身不进入产物，产物里只有包名；产品配方与产品 ISO 不受影响。
#
# 退出码：0 成功；5 参数、内容或落点不满足。
#
# Author: Liren Wang <wangliren@spharx.cn>
# Version: 0.0.5
# ===========================================================================

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from lint_common import line_head, require

MARK = "# AIRYMAX-ACCEPTANCE-FIXTURE"
PKG = "# AIRYMAX-ACCEPTANCE-PKG"
PKG_RE = re.compile(r"[a-z0-9][a-z0-9._+-]*")
STOP = frozenset({"reboot", "poweroff", "halt", "shutdown"})
SECTION = frozenset({"%end", "%include"})
DISTRO = Path(__file__).resolve().parents[1]
EINVAL = 5


def stop_at(lines: list[str]) -> int | None:
    pos = None
    inside = False
    for num, raw in enumerate(lines):
        head = line_head(raw)
        if head.startswith("%"):
            # %include 没有主体，不改变所处区块：漏掉它会让 inside 永为
            # 真，收尾命令就永远找不到。
            inside = head not in SECTION
        elif not inside and head in STOP:
            pos = num
    return pos


def _pkg_mark(head: str, inside: bool, pos: int | None,
              line_no: int) -> tuple[bool, int | None]:
    if head.startswith("%packages"):
        return True, line_no
    if not inside:
        return False, pos
    if head.startswith("%"):
        return False, pos
    if head:
        return True, line_no
    return True, pos


def pkg_at(lines: list[str]) -> int | None:
    pos = None
    inside = False
    for num, raw in enumerate(lines):
        inside, pos = _pkg_mark(line_head(raw), inside, pos, num + 1)
    return pos


def check_pkg(text: str) -> str:
    """校验一条验收包声明并返回包名，非法声明立即拒绝。"""
    name = text[len(PKG):].strip()
    require(bool(PKG_RE.fullmatch(name)), f"验收包名非法: {text}")
    return name


def pkgs(overlay: str) -> list[str]:
    names = []
    for line in overlay.splitlines():
        text = line.strip()
        if not text.startswith(PKG):
            continue
        names.append(check_pkg(text))
    return names


def check(base: str, overlay: str) -> None:
    require(MARK not in base, "基础配方已包含验收夹具")
    require(overlay.startswith(MARK), f"夹具缺少幂等标记: {MARK}")


def inject(lines: list[str], names: list[str]) -> None:
    if not names:
        return
    at = pkg_at(lines)
    require(at is not None, "基础配方缺少 %packages 区块")
    lines[at:at] = [f"{name}\n" for name in names]


def overlay_part(overlay: str) -> list[str]:
    """夹具正文（去掉包声明行），并保证末行带换行。"""
    part = [line for line in overlay.splitlines(keepends=True)
            if not line.strip().startswith(PKG)]
    require(bool(part), "夹具为空")
    if not part[-1].endswith("\n"):
        part[-1] += "\n"
    return part


def compose(base: str, overlay: str) -> str:
    check(base, overlay)
    part = overlay_part(overlay)
    lines = base.splitlines(keepends=True)
    inject(lines, pkgs(overlay))
    pos = stop_at(lines)
    require(pos is not None, "基础配方缺少收尾命令")
    lines[pos:pos] = part
    return "".join(lines)


def in_tree(path: Path) -> bool:
    try:
        path.resolve().relative_to(DISTRO)
    except ValueError:
        return False
    return True


def parse(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        prog="gen_accept_ks.py", description="生成验收 kickstart")
    ap.add_argument("--base", required=True, type=Path)
    ap.add_argument("--overlay", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    return ap.parse_args(argv)


def write_result(args: argparse.Namespace) -> None:
    """校验落点后写出派生配方，产物不得落在源码区。"""
    require(not in_tree(args.out), f"产物不得落在源码区: {args.out}")
    text = compose(args.base.read_text(encoding="utf-8"),
                   args.overlay.read_text(encoding="utf-8"))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")


def main(argv: list[str]) -> int:
    args = parse(argv)
    try:
        write_result(args)
    except (OSError, ValueError) as err:
        print(f"gen_accept_ks: {err}", file=sys.stderr)
        return EINVAL
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
