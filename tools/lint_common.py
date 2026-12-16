#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# lint_common.py — 静态校验器共享类型与报告输出
#
# spec/comps/kickstart 三个校验器统一使用同一 Issue 结构与
# path:line: CODE message 输出格式，使 CI 日志可被同一套解析器消费。
#
# Author: Liren Wang <wangliren@spharx.cn>
# Version: 0.0.5
# ===========================================================================

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


@dataclass(frozen=True)
class Issue:
    code: str
    line: int
    msg: str


def dump(path: Path, issues: Iterable[Issue]) -> int:
    total = 0
    for issue in issues:
        print(f"{path}:{issue.line}: {issue.code} {issue.msg}")
        total += 1
    if not total:
        print(f"{path}: OK")
    return total


def line_head(raw: str) -> str:
    """非空非注释行的首词；空行与整行注释返回空串。"""
    text = raw.strip()
    if not text or text.startswith("#"):
        return ""
    return text.split(None, 1)[0]


def or_else(value, fallback):
    """空值回退到给定默认值，用于报告文案与缺省参数。"""
    return value or fallback


def require(ok: bool, msg: str) -> None:
    """不满足前置条件时以 ValueError 拒绝，供命令行工具统一守卫。"""
    if not ok:
        raise ValueError(msg)


def emit_if(issues: list[Issue], hit: bool, code: str,
            line: int, msg: str) -> None:
    """条件成立时登记一条问题，替代散落的 if+append 守卫。"""
    if hit:
        issues.append(Issue(code, line, msg))


def emit_all(issues: list[Issue],
             rows: Iterable[tuple[bool, str, int, str]]) -> None:
    """按 (条件, 编号, 行号, 文案) 规则表逐条登记成立的问题。"""
    for hit, code, line, msg in rows:
        emit_if(issues, hit, code, line, msg)


def match_lines(pattern, lines: Iterable[str], start: int = 1):
    """逐行匹配正则并产出 (行号, match)；行文本的清洗由调用方先行映射。"""
    for num, text in enumerate(lines, start):
        hit = pattern.match(text)
        if hit:
            yield num, hit


def report(name: str, total: int) -> int:
    if not total:
        return 0
    print(f"{name}: {total} issue(s)", file=sys.stderr)
    return 1
