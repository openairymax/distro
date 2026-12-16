#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# comps_lint.py — AirymaxOS comps 包组定义静态校验
#
# 只依赖标准库。XML 结构由标准库解析，项目语义（组/环境标识、包名、
# 布尔字段、组引用与嵌套环、环境到组的引用、kickstart 选择）逐项复核；
# comps/comps.dtd 供 xmllint 的 valid 模式做 DTD 结构校验。规则编号
# C001~C015 与 tests/tools/test_comps.py 一一对应。C015 在无 xmllint
# 的机器上也能拦住注释里的双连字符：XML 注释体不允许出现「--」，
# 而 comps.dtd 只在具备 xmllint 时才会被真正解析（0.0.3 在 B50 上
# 首次跑到 DTD 校验时才暴露 comps.dtd 注释里的这一处）。
#
# C012~C014 锁住安装期事务的完整性：anaconda 在 %packages 未加
# --nocore 时隐式追加 @core，并在引导阶段无条件追加 grub2 与 grub2-tools
# 及时区 NTP 包。grub2 在上游是架构相关的虚拟 provide（x86_64 由
# grub2-pc 提供），kickstart 与 comps 都表达不了架构条件，由
# scripts/lib/closure.sh 的 cl_boot 随载荷按架构收割；comps 侧只约束
# 与架构无关的成员。载荷 comps 缺任一项，装机就会停在「是否继续」
# 问句，无头安装直接失败（0.0.3 首次 L2 装机即由此暴露）。
#
# 退出码：0 通过；1 存在问题；2 用法或读取错误。
#
# Author: Liren Wang <wangliren@spharx.cn>
# Version: 0.0.5
# ===========================================================================

from __future__ import annotations

import re
import sys
import xml.etree.ElementTree as ET
from operator import itemgetter
from pathlib import Path

from lint_common import Issue, dump, emit_all, emit_if, or_else, report

PUBLIC = "-//Airymax//DTD Comps 1.0//EN"
SYSTEM = "comps.dtd"
DOCTYPE = re.compile(
    r'<!DOCTYPE\s+comps\s+PUBLIC\s+"([^"]+)"\s+"([^"]+)"\s*>')
PKGNAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")
COMMENT = re.compile(r"<!--(.*?)-->", re.S)
TYPES = frozenset({"mandatory", "default", "optional", "conditional"})
BOOL = frozenset({"true", "false"})

# 上游身份包不得进入产品包组（C011）：上游 core 组的 mandatory 含 kernel，
# 并携带 openEuler-release 系列，与本产品 airymaxos-kernel /
# airymaxos-release 争用同一组文件路径和 system-release 能力，写进包组
# 会让 dnf 按求解顺序二选一（kickstart 侧的对应约束见 K014/K017）。
UPSTREAM = ("kernel", "openEuler-release", "openEuler-latest-release")

# 基础系统组及其必须携带的安装器隐式需求（C013/C014）
CORE = "airymax-core"
CORE_REF = "@" + CORE
CORE_NEEDS = ("grub2-tools", "chrony")
NOCORE = "--nocore"
BOOL_TAGS = ("default", "uservisible")
REF_TAGS = ("grouplist", "optionlist")


def text_of(node: ET.Element, tag: str) -> str:
    return or_else(node.findtext(tag), "").strip()


def find_line(lines: list[str], needle: str) -> int:
    """返回首个包含 needle 的行号；找不到退回第 1 行。"""
    for num, raw in enumerate(lines, 1):
        if needle in raw:
            return num
    return 1


def check_doctype(text: str, issues: list[Issue]) -> None:
    hit = DOCTYPE.search(text)
    if not hit:
        issues.append(Issue("C002", 1, "missing comps DOCTYPE"))
        return
    emit_all(issues, (
        (hit.group(1) != PUBLIC, "C002", 1,
         f"bad public id: {hit.group(1)}"),
        (hit.group(2) != SYSTEM, "C002", 1,
         f"bad system id: {hit.group(2)}"),
    ))


def comment_issue(text: str, hit: re.Match[str]) -> Issue | None:
    """注释体含 `--` 时生成 C015 问题，行号取注释起点所在行。"""
    if "--" not in hit.group(1):
        return None
    num = text.count("\n", 0, hit.start()) + 1
    return Issue("C015", num, "XML comment must not contain '--'")


def comment_issues(text: str) -> list[Issue]:
    """XML 注释体不允许出现双连字符，否则 XML 解析器直接拒绝整份文档。"""
    hits = COMMENT.finditer(text)
    return list(filter(None, map(lambda hit: comment_issue(text, hit), hits)))


def grp_id(grp: ET.Element, seen: set[str],
           lines: list[str], issues: list[Issue]) -> str:
    gid = text_of(grp, "id")
    if not gid:
        issues.append(Issue("C003", 1, "group without id"))
        return ""
    line = find_line(lines, f"<id>{gid}</id>")
    emit_all(issues, (
        (not PKGNAME.match(gid), "C003", line, f"bad group id: {gid}"),
        (gid in seen, "C003", line, f"duplicate group id: {gid}"),
    ))
    seen.add(gid)
    return gid


def grp_body(grp: ET.Element, gid: str,
             lines: list[str], issues: list[Issue]) -> None:
    line = find_line(lines, f"<id>{gid}</id>")
    pkglist = grp.find("packagelist")
    empty = pkglist is not None and pkglist.find("packagereq") is None
    emit_all(issues, (
        (grp.find("name") is None, "C005", line,
         f"group {gid}: missing name"),
        (pkglist is None, "C005", line,
         f"group {gid}: missing packagelist"),
        (empty, "C005", line, f"group {gid}: empty packagelist"),
    ))


def req_name(name: str, seen: set[str], gid: str,
             line: int, issues: list[Issue]) -> None:
    emit_all(issues, (
        (not PKGNAME.match(name), "C006", line,
         f"group {gid}: bad package {name!r}"),
        (name in seen, "C006", line,
         f"group {gid}: duplicate package {name}"),
    ))
    seen.add(name)


def req_kind(req: ET.Element, gid: str,
             line: int, issues: list[Issue]) -> None:
    kind = req.get("type", "default")
    emit_if(issues, kind not in TYPES, "C006", line,
            f"group {gid}: bad type {kind}")


def up_hit(name: str, item: str) -> bool:
    """包名等于上游身份包，或属于它的子包。"""
    return any((name == item, name.startswith(item + "-")))


def upstream_pkg(name: str) -> bool:
    return any(map(lambda item: up_hit(name, item), UPSTREAM))


def grp_pkgs(grp: ET.Element, gid: str,
             lines: list[str], issues: list[Issue]) -> None:
    seen: set[str] = set()
    for req in grp.findall("packagelist/packagereq"):
        name = or_else(req.text, "").strip()
        line = find_line(lines, f">{name}</packagereq>")
        req_name(name, seen, gid, line, issues)
        req_kind(req, gid, line, issues)
        emit_if(issues, upstream_pkg(name), "C011", line,
                f"group {gid}: upstream package {name}")


def bad_ref(name: str, gid: str, gids: set[str]) -> bool:
    """组引用既不能指向自身，也不能指向未定义的组。"""
    return any((name == gid, name not in gids))


def grp_refs(grp: ET.Element, gid: str, gids: set[str],
             lines: list[str], issues: list[Issue]) -> list[str]:
    edges: list[str] = []
    for tag in REF_TAGS:
        for ref in grp.findall(f"{tag}/groupid"):
            name = or_else(ref.text, "").strip()
            if bad_ref(name, gid, gids):
                issues.append(Issue(
                    "C007", find_line(lines, f"<groupid>{name}</groupid>"),
                    f"group {gid}: bad group ref {name}"))
                continue
            edges.append(name)
    return edges


def cycle_issue(path: list[str], nxt: str, lines: list[str]) -> Issue:
    """把回到 nxt 的环从路径里切出来，生成 C010 问题。"""
    cycle = path[path.index(nxt):] + [nxt]
    return Issue("C010", find_line(lines, f"<groupid>{nxt}</groupid>"),
                 f"group cycle: {' -> '.join(cycle)}")


def visit_edges(gid: str, edges: dict[str, list[str]],
                state: dict[str, int], path: list[str],
                lines: list[str], issues: list[Issue]) -> None:
    for nxt in edges.get(gid, []):
        mark = state.get(nxt, 0)
        if mark == 1:
            issues.append(cycle_issue(path, nxt, lines))
        elif mark == 0:
            walk_cycle(nxt, edges, state, path, lines, issues)


def walk_cycle(gid: str, edges: dict[str, list[str]], state: dict[str, int],
               path: list[str], lines: list[str], issues: list[Issue]) -> None:
    state[gid] = 1
    path.append(gid)
    visit_edges(gid, edges, state, path, lines, issues)
    path.pop()
    state[gid] = 2


def check_cycles(edges: dict[str, list[str]], lines: list[str],
                 issues: list[Issue]) -> None:
    state: dict[str, int] = {}
    for gid in edges:
        if state.get(gid, 0) == 0:
            walk_cycle(gid, edges, state, [], lines, issues)


def _core_kinds(grp: ET.Element) -> dict[str, str]:
    return {or_else(req.text, "").strip(): req.get("type", "default")
            for req in grp.findall("packagelist/packagereq")}


def check_core(grp: ET.Element, gid: str,
               lines: list[str], issues: list[Issue]) -> None:
    kinds = _core_kinds(grp)
    line = find_line(lines, f"<id>{gid}</id>")
    for name in CORE_NEEDS:
        emit_if(issues, kinds.get(name, "optional") == "optional",
                "C014", line, f"group {gid}: {name} must be installed")


def _group_ids(root: ET.Element, gids: set[str], lines: list[str],
               issues: list[Issue]) -> None:
    for grp in root.findall("group"):
        grp_id(grp, gids, lines, issues)


def core_check(grp: ET.Element, gid: str, lines: list[str],
               issues: list[Issue]) -> None:
    """只有基础系统组需要核对安装器隐式需求。"""
    if gid == CORE:
        check_core(grp, gid, lines, issues)


def add_group(grp: ET.Element, gids: set[str], lines: list[str],
              issues: list[Issue],
              edges: dict[str, list[str]]) -> None:
    gid = text_of(grp, "id")
    if not gid:
        return
    grp_body(grp, gid, lines, issues)
    grp_pkgs(grp, gid, lines, issues)
    core_check(grp, gid, lines, issues)
    edges[gid] = grp_refs(grp, gid, gids, lines, issues)


def _group_edges(root: ET.Element, gids: set[str], lines: list[str],
                 issues: list[Issue]) -> dict[str, list[str]]:
    edges: dict[str, list[str]] = {}
    for grp in root.findall("group"):
        add_group(grp, gids, lines, issues, edges)
    return edges


def check_groups(root: ET.Element, lines: list[str],
                 issues: list[Issue]) -> set[str]:
    gids: set[str] = set()
    _group_ids(root, gids, lines, issues)
    edges = _group_edges(root, gids, lines, issues)
    check_cycles(edges, lines, issues)
    return gids


def env_id(env: ET.Element, gids: set[str], seen: set[str],
           lines: list[str], issues: list[Issue]) -> str:
    eid = text_of(env, "id")
    if not eid:
        issues.append(Issue("C004", 1, "environment without id"))
        return ""
    line = find_line(lines, f"<id>{eid}</id>")
    emit_all(issues, (
        (any((eid in seen, eid in gids)), "C004", line,
         f"duplicate environment id: {eid}"),
        (not PKGNAME.match(eid), "C004", line,
         f"bad environment id: {eid}"),
    ))
    seen.add(eid)
    return eid


def env_body(env: ET.Element, eid: str, gids: set[str],
             lines: list[str], issues: list[Issue]) -> None:
    line = find_line(lines, f"<id>{eid}</id>")
    emit_if(issues, env.find("grouplist") is None, "C007", line,
            f"environment {eid}: missing grouplist")
    refs = env.findall("grouplist/groupid")
    refs += env.findall("optionlist/groupid")
    for ref in refs:
        name = or_else(ref.text, "").strip()
        emit_if(issues, name not in gids, "C007",
                find_line(lines, f"<groupid>{name}</groupid>"),
                f"environment {eid}: undefined group {name}")


def check_envs(root: ET.Element, gids: set[str], lines: list[str],
               issues: list[Issue]) -> set[str]:
    eids: set[str] = set()
    for env in root.findall("environment"):
        eid = env_id(env, gids, eids, lines, issues)
        env_body(env, eid, gids, lines, issues)
    return eids


def check_bool(grp: ET.Element, gid: str, tag: str,
               lines: list[str], issues: list[Issue]) -> None:
    val = grp.findtext(tag)
    if val is None:
        return
    val = val.strip()
    emit_if(issues, val not in BOOL, "C008",
            find_line(lines, f"<{tag}>{val}</{tag}>"),
            f"group {gid}: {tag}={val}")


def grp_bools(grp: ET.Element, lines: list[str],
              issues: list[Issue]) -> None:
    gid = text_of(grp, "id")
    for tag in BOOL_TAGS:
        check_bool(grp, gid, tag, lines, issues)


def check_bools(root: ET.Element, lines: list[str],
                issues: list[Issue]) -> None:
    for grp in root.findall("group"):
        grp_bools(grp, lines, issues)


Sect = tuple[int, str, list[tuple[int, str]]]


def ks_sects(lines: list[str]) -> list[Sect]:
    sects: list[Sect] = []
    live = False
    head, opts, items = 1, "", []
    for num, raw in enumerate(lines, 1):
        line = raw.split("#", 1)[0].strip()
        if line.startswith("%packages"):
            live, head = True, num
            opts = line[len("%packages"):].strip()
            items = []
        elif all((live, line == "%end")):
            sects.append((head, opts, items))
            live = False
        elif all((live, line)):
            items.append((num, line))
    return sects


def check_env_ref(ref: str, num: int, eids: set[str],
                  issues: list[Issue]) -> None:
    emit_if(issues, ref not in eids, "C009", num,
            f"undefined environment @^{ref}")


def check_grp_ref(ref: str, num: int, gids: set[str], eids: set[str],
                  issues: list[Issue]) -> None:
    emit_if(issues, ref in eids, "C009", num,
            f"use @^{ref} for environment")
    emit_if(issues, all((ref.startswith("airymax-"), ref not in gids,
                         ref not in eids)), "C009", num,
            f"undefined group @{ref}")


def check_ref(line: str, num: int, gids: set[str], eids: set[str],
              issues: list[Issue]) -> None:
    if line.startswith("-"):
        return
    if line.startswith("@^"):
        check_env_ref(line[2:].strip(), num, eids, issues)
    elif line.startswith("@"):
        check_grp_ref(line[1:].strip(), num, gids, eids, issues)


def check_base(name: str, sect: Sect, gids: set[str],
               issues: list[Issue]) -> None:
    head, opts, items = sect
    nocore = NOCORE in opts.split()
    specs = tuple(map(itemgetter(1), items))
    emit_all(issues, (
        (all((nocore, CORE_REF not in specs)), "C013", head,
         f"{name}: %packages {NOCORE} without {CORE_REF}"),
        (all((not nocore, "core" not in gids)), "C012", head,
         f"{name}: implicit @core undefined in comps"),
    ))


def walk_sect(name: str, sect: Sect, gids: set[str], eids: set[str],
              issues: list[Issue]) -> None:
    check_base(name, sect, gids, issues)
    for num, line in sect[2]:
        check_ref(line, num, gids, eids, issues)


def _walk_file(path: Path, gids: set[str], eids: set[str],
               issues: list[Issue]) -> None:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as err:
        issues.append(Issue("C009", 1, f"cannot read {path.name}: {err}"))
        return
    for sect in ks_sects(lines):
        walk_sect(path.name, sect, gids, eids, issues)


def walk_ks(base: Path, gids: set[str], eids: set[str],
            issues: list[Issue]) -> None:
    for path in sorted((base / "kickstart").glob("*.ks")):
        _walk_file(path, gids, eids, issues)


def parse_comps(text: str, issues: list[Issue]) -> ET.Element | None:
    """解析 XML 并核对根元素；失败时登记 C001 并返回 None。"""
    try:
        root = ET.fromstring(text)
    except ET.ParseError as err:
        issues.append(Issue("C001", err.position[0],
                            f"XML parse error: {err}"))
        return None
    if root.tag != "comps":
        issues.append(Issue("C001", 1, f"root is {root.tag}, want comps"))
        return None
    return root


def lint_text(text: str, base: Path) -> list[Issue]:
    lines = text.splitlines()
    issues: list[Issue] = []
    check_doctype(text, issues)
    issues.extend(comment_issues(text))
    root = parse_comps(text, issues)
    if root is None:
        return issues
    gids = check_groups(root, lines, issues)
    eids = check_envs(root, gids, lines, issues)
    check_bools(root, lines, issues)
    walk_ks(base, gids, eids, issues)
    return sorted(issues, key=lambda item: (item.line, item.code))


def lint_comps(path: Path, base: Path) -> list[Issue]:
    return lint_text(path.read_text(encoding="utf-8"), base)


def _lint_all(targets: list[Path], base: Path) -> int | None:
    total = 0
    for path in targets:
        try:
            issues = lint_comps(path, base)
        except OSError as err:
            print(f"comps_lint: {err}", file=sys.stderr)
            return None
        total += dump(path, issues)
    return total


def _dtd_total(base: Path) -> int | None:
    dtd = base / "comps" / SYSTEM
    if not dtd.is_file():
        return 0
    try:
        dtd_issues = comment_issues(dtd.read_text(encoding="utf-8"))
    except OSError as err:
        print(f"comps_lint: {err}", file=sys.stderr)
        return None
    return dump(dtd, dtd_issues)


def get_targets(argv: list[str], base: Path) -> list[Path]:
    """命令行给出的目标文件；未给出时取 comps 目录下全部 XML。"""
    targets = [Path(arg) for arg in argv[1:]]
    if targets:
        return targets
    return sorted((base / "comps").glob("*.xml"))


def lint_total(targets: list[Path], base: Path) -> int | None:
    """汇总目标与 DTD 的问题数；任一步读取失败返回 None。"""
    total = _lint_all(targets, base)
    if total is None:
        return None
    extra = _dtd_total(base)
    if extra is None:
        return None
    return total + extra


def main(argv: list[str]) -> int:
    base = Path(__file__).resolve().parent.parent
    targets = get_targets(argv, base)
    if not targets:
        print("comps_lint: no comps file found", file=sys.stderr)
        return 2
    total = lint_total(targets, base)
    if total is None:
        return 2
    return report("comps_lint", total)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
