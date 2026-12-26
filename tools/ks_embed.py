#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# ks_embed.py — 把共享安装脚本展开进 kickstart 的脚本段
#
# 安装期的选盘规则必须同时出现在 %pre（生成分区片段）与 %post（落盘选盘
# 记录）里。installer 运行时没有可信的仓库挂载可以 source，复制两份又会让
# 规则在两处漂移；唯一稳的做法是构建期嵌入：源配方只写
# 「# %airy-embed: disk-select.sh」，本工具把它换成脚本正文，写出的配方
# 仍然是一份自足的 kickstart。选盘器依赖 install-lib.sh 的 airy_out 与
# airy_fail，同一脚本段里必须按 lib 在前、选盘器在后的顺序各展开一次。
#
# anaconda 只认字面指令，嵌入必须发生在脚本段内部；标记落在段外说明写错
# 了位置，anaconda 会把它当注释静默忽略，识别行为要到装机现场才暴露，
# 因此在展开与校验两条路径上都拒绝段外标记。
#
# 除脚本之外还嵌一类数据文件（如固件豁免台账）：它们不执行，展开成一段
# 写文件的 here-doc，路径由本工具定义的变量给出，配方只引用变量。
#
# 展开与校验读同一份段解析：lint 用 audit 报 K019，构建用 expand 出产物，
# 两者对「什么算脚本段」「哪些标记算数」只有一个口径。
#
# 退出码：0 成功；5 配方、标记或共享脚本不满足。
#
# Author: Liren Wang <wangliren@spharx.cn>
# Version: 0.0.5
# ===========================================================================

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from lint_common import line_head, or_else

EINVAL = 5
MARK = "# %airy-embed: "
SCRIPTS = frozenset({"pre", "post", "onerror", "traceback"})
SCRIPT_TAGS = frozenset({"%pre", "%post", "%onerror", "%traceback"})
SHARED = frozenset({"install-lib.sh", "disk-select.sh", "rtc-sync.sh",
                    "fw-flat.sh", "onerror-dump.sh"})
# 数据文件：不执行的静态清单，嵌入时折成 here-doc 落盘，正文不展开。
# fw-exempt.txt 是固件豁免台账，装机期 %pre 的补链与目标机 %posttrans 必须
# 读同一份内容；它的值是一个变量名，由本工具在展开处定义，配方只消费变量
# ——路径若在配方里再写一遍，早晚一处改一处没改。
DATA = {"fw-exempt.txt": "airy_fw_exempt"}
KNOWN = SHARED | frozenset(DATA)
PRELUDE = "install-lib.sh"
# 依赖 airy_out/airy_fail 的脚本：展开顺序是语义，lib 必须在它们之前。
USES_LIB = ("disk-select.sh", "rtc-sync.sh")
# 不在 kickstart 目录里的共享脚本：fw-flat.sh 同时是 airymaxos-firmware
# 的 Source（%%posttrans 与安装期 %pre 必须跑同一份实现），因此物理位置
# 在 distro/firmware，不能为嵌入再复制一份——复制即两处漂移。豁免台账与
# 它同目录，同一条理由。
ALT_DIR = {"fw-flat.sh": "firmware", "fw-exempt.txt": "firmware"}


class EmbedError(ValueError):
    """带行号的展开失败。"""

    def __init__(self, line: int, msg: str):
        super().__init__(msg)
        self.line = line


def need(ok: bool, line: int, msg: str) -> None:
    """带配方行号的前置校验，失败抛 EmbedError。"""
    if not ok:
        raise EmbedError(line, msg)


def _seg_tag(raw: str) -> str | None:
    head = line_head(raw)
    return head[1:] if head in SCRIPT_TAGS else None


def _seg_closed(raw: str) -> bool:
    return raw.strip() == "%end"


def _seg_tail(out: list[tuple[str, int, int]], kind: str | None,
              start: int, end: int) -> None:
    if kind is not None:
        out.append((kind, start, end))


def segments(lines: list[str]) -> list[tuple[str, int, int]]:
    """返回脚本段 (种类, 首行, 末行) —— 末行是 %end，不含下一行。"""
    out: list[tuple[str, int, int]] = []
    kind: str | None = None
    start = 0
    for num, raw in enumerate(lines):
        if kind is None:
            tag = _seg_tag(raw)
            if tag is None:
                continue
            kind, start = tag, num
            continue
        if not _seg_closed(raw):
            continue
        out.append((kind, start, num))
        kind = None
    _seg_tail(out, kind, start, len(lines))
    return out


def seg_kinds(lines: list[str]) -> dict[int, str]:
    kinds: dict[int, str] = {}
    for kind, first, last in segments(lines):
        kinds.update(dict.fromkeys(range(first, last), kind))
    return kinds


def with_eol(text: str) -> str:
    """保证文本以换行结尾。"""
    return text if text.endswith("\n") else text + "\n"


def data_body(name: str, text: str, line: int) -> str:
    """把数据文件折成「写文件」的一段 sh。

    裸表正文落进脚本段会被 sh 当命令执行，所以必须包在 here-doc 里，落到
    TMPDIR 下再由调用方按变量读取。终止符出现在正文里会让后续整段被吃进
    文件，症状要到装机现场才看得见，因此在展开时就拒绝。
    """
    var = DATA[name]
    end = "AIRYMAX_DATA_EOF"
    if end in map(str.strip, text.splitlines()):
        raise EmbedError(line, f"数据文件含 here-doc 终止符: {name}")
    return (var + '="${TMPDIR:-/tmp}/airymax-' + name + '"\n'
            + 'cat >"${' + var + '}" <<\'' + end + "'\n"
            + with_eol(text) + end + "\n")


def alt_path(name: str, base: Path) -> Path | None:
    """旁路目录里的同名共享文件路径；不在 ALT_DIR 时返回 None。"""
    dirname = ALT_DIR.get(name)
    return base.parent / dirname / name if dirname else None


def locate(name: str, base: Path) -> Path:
    """共享文件的实际路径：kickstart 目录优先，缺省回落到 ALT_DIR 旁路目录。"""
    path = base / name
    alt = alt_path(name, base)
    if alt is None or path.is_file():
        return path
    return alt if alt.is_file() else path


def read_shared(path: Path, line: int) -> str:
    """读取共享文件；失败时带上配方行号转为 EmbedError。"""
    try:
        return path.read_text(encoding="utf-8")
    except OSError as err:
        raise EmbedError(line, f"共享脚本读取失败: {err}") from err


def body(name: str, base: Path, line: int) -> str:
    need(name in KNOWN, line, f"未知的共享脚本: {or_else(name, '(空)')}")
    path = locate(name, base)
    text = read_shared(path, line)
    need(MARK not in text, line, f"共享脚本不得再嵌入: {name}")
    if name in DATA:
        return data_body(name, text, line)
    return with_eol(text)


def expand(text: str, base: Path) -> str:
    """把段内标记换成共享脚本正文；段外标记视为配方错误。"""
    lines = text.splitlines(keepends=True)
    kinds = seg_kinds(lines)
    out: list[str] = []
    for num, raw in enumerate(lines):
        word = raw.strip()
        if not word.startswith(MARK):
            out.append(raw)
            continue
        need(num in kinds, num + 1, "嵌入标记不在脚本段内")
        out.append(body(word[len(MARK):].strip(), base, num + 1))
    return "".join(out)


def seg_marks(lines: list[str], first: int, last: int) -> list[tuple[int, str]]:
    """段内嵌入标记 → [(行号, 脚本名)]，行号从 1 起。"""
    return [(num + 1, lines[num].strip()[len(MARK):].strip())
            for num in range(first, last)
            if lines[num].strip().startswith(MARK)]


def is_stray(raw: str, num: int, kinds: dict[int, str]) -> bool:
    """该行的标记是否落在脚本段之外。"""
    return raw.strip().startswith(MARK) and num not in kinds


def stray_issues(lines: list[str],
                 kinds: dict[int, str]) -> list[tuple[int, str]]:
    """段外标记：anaconda 会当注释静默忽略，只有静态检查能发现。"""
    return [(num + 1, "嵌入标记不在脚本段内")
            for num, raw in enumerate(lines)
            if is_stray(raw, num, kinds)]


def includes(lines: list[str]) -> list[str]:
    """%include 的路径表，供 %pre 判据判断该段是否在生成存储片段。"""
    return [row.split(None, 1)[1].strip()
            for row in lines if row.strip().startswith("%include ")]


def mark_names(marks: list[tuple[int, str]]) -> list[str]:
    """从段内标记表提取脚本名序列，保持展开顺序。"""
    return [name for _, name in marks]


def order_issues(kind: str, marks: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """先展开 install-lib.sh，再展开依赖它的脚本：顺序即语义。"""
    names = mark_names(marks)
    issues: list[tuple[int, str]] = []
    for dep in USES_LIB:
        if dep not in names:
            continue
        at = names.index(dep)
        if PRELUDE not in names[:at]:
            issues.append((marks[at][0], f"%{kind} 段展开 {dep} "
                           "但此前未展开 install-lib.sh"))
    return issues


def has_include(block: str, incs: list[str]) -> bool:
    """段落正文是否引用了任一 %include 片段。"""
    return any(path in block for path in incs)


def pre_issues(lines: list[str], first: int, last: int,
               names: list[str], incs: list[str]) -> list[tuple[int, str]]:
    """%pre 生成存储片段却未嵌入选盘器：选盘规则分叉的形态。"""
    block = "\n".join(lines[first:last])
    if not has_include(block, incs) or "disk-select.sh" in names:
        return []
    return [(first + 1, "%pre 生成存储片段但未嵌入选盘器")]


def audit(text: str) -> list[tuple[int, str]]:
    """静态检查嵌入标记，返回 (行号, 说明)。

    除段外标记外，还拒绝「存储片段由 %pre 生成却未嵌入选盘器」的配方：
    那正是 D-33 收尾时手抄第二份选盘规则会走回来的形态，规则一旦分叉，
    装机布局就取决于哪一份先被改。
    """
    lines = text.splitlines()
    kinds = seg_kinds(lines)
    issues = stray_issues(lines, kinds)
    incs = includes(lines)
    for kind, first, last in segments(lines):
        marks = seg_marks(lines, first, last)
        issues.extend(order_issues(kind, marks))
        if kind == "pre":
            issues.extend(
                pre_issues(lines, first, last, mark_names(marks), incs))
    return sorted(issues)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        prog="ks_embed.py", description="展开 kickstart 中的共享脚本")
    ap.add_argument("src", type=Path)
    ap.add_argument("dst", type=Path)
    ap.add_argument("--include-dir", type=Path, default=None,
                    help="共享脚本目录，缺省取 src 所在目录")
    args = ap.parse_args(argv)
    base = or_else(args.include_dir, args.src.parent)
    try:
        text = args.src.read_text(encoding="utf-8")
        out = expand(text, base)
        args.dst.parent.mkdir(parents=True, exist_ok=True)
        args.dst.write_text(out, encoding="utf-8")
    except EmbedError as err:
        print(f"ks_embed: {args.src}:{err.line}: {err}", file=sys.stderr)
        return EINVAL
    except (OSError, ValueError) as err:
        print(f"ks_embed: {err}", file=sys.stderr)
        return EINVAL
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
