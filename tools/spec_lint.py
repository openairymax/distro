#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# spec_lint.py — AirymaxOS RPM 配方静态校验
#
# 只依赖标准库，供 ci/suites/distro 在无 rpmbuild 的构建机上做前置门禁。规则来源：
# docs-linux/190-distribution/01-rpm-packaging.md 与
# docs-linux/50-engineering-standards。规则编号 E001~E021 与测试一一对应。
#
# E015 检查注释中的裸 % 宏：rpm 在剥离注释前展开宏，若宏体带续行反斜杠
# （如 openEuler 的 %install），续行会吞掉后续 preamble，报 Name 等字段缺失。
# 注释中的宏必须写成 %%。
# 例外是 spec-lint 自己的元数据行：它们先被本工具展开，只允许标量宏。
#
# E021 检查 %changelog 正文中的裸 % 宏：rpm 在变更记录里照样展开宏，
# `%global` 这类要带参数的宏直接报 "Macro % has illegal name"，而这条错
# 直到组装阶段 rpmspec 解析配方才暴露。0.0.5-22 抬基线的记录就漏写成
# 裸 `%global`，kernel build 因此失败、整轮 ISO 装配作废。记录里的宏与
# 注释同口径，必须写成 %%。
#
# 源码包由构建驱动现场生成的配方（如内核 tarball）可在文件头注释中声明
#   # spec-lint: generated-source <文件名>
# 该声明只豁免 E010 的存在性与唯一性检查，文件名形式与去重仍然校验。文件名
# 可含本配方的 % 宏（如 %{kernel_version}），比较前按同一张宏表展开——否则
# 抬基线时声明与 Source 会各写一遍版本号，成为第二个真相源。
#
# Source 位于本仓库其它子树（如 system/units）的配方可声明额外的搜索根：
#   # spec-lint: source-root <相对配方目录的路径>
# 校验时与 distro 根一并建立索引；根不存在本身即按 E010 报告。
#
# 整目录交付（Python 包等）用归档 Source：
#   # spec-lint: source-bundle <相对配方目录的路径>
# 归档名由目录名与配方 Version 拼成（<目录名>-<Version>.tar.gz），必须被某个
# Source 引用；目录由构建驱动在 staging 时代为归档，因此不得以同名文件入库。
#
# 源目录与源根的判定只在完整树上成立：组装链读到哪些子树，就由取子模块
# 的门禁把哪些子树放到树上，二者是同一份清单。缺输入时本工具不提供降级
# 模式——跳过存在性只会把缺件推迟到构建阶段，代价是整轮组装白跑。
#
# 上游 tarball 用 URL 取源：
#   # spec-lint: source-url <文件名> <https URL> <sha256>
# 文件名必须被某个 Source 引用，且不得以同名文件入库——摘要就是唯一事实源，
# 仓库里再放一份副本会形成第二个真相源。URL 必须是字面 https 地址，不接受
# % 宏：宏展开后的地址无法在评审时复算，摘要也就失去了锚点。
#
# 退出码：0 通过；1 存在问题；2 用法或读取错误。
#
# Author: Liren Wang <wangliren@spharx.cn>
# Version: 0.0.5
# ===========================================================================

from __future__ import annotations

import datetime
import hashlib
import re
import sys
from pathlib import Path

from lint_common import Issue, dump, emit_all, emit_if, match_lines, report

REQUIRED = ("Name", "Version", "Release", "Summary", "License",
            "URL", "Source0")
ARCH = frozenset(("BuildArch", "ExclusiveArch"))
MUST = ("description", "prep", "install", "check", "files",
        "changelog")
SPDX = frozenset({
    "AGPL-3.0-or-later", "Apache-2.0", "BSD-3-Clause",
    "GPL-2.0-only", "GPL-3.0-only",
    "GPL-2.0-only OR AGPL-3.0-or-later",
    "GPL-2.0-only OR GPL-3.0-only", "LGPL-2.1-or-later", "MIT",
})
SECTION = ("description", "package", "prep", "build", "install",
           "check", "files", "changelog", "pre", "post", "preun",
           "postun", "posttrans", "clean", "conf", "triggerin", "triggerun",
           "triggerpostun")
TAG = re.compile(r"^(Name|Version|Release|Summary|License|URL|Epoch|"
                 r"BuildArch|ExclusiveArch|Source\d+|Patch\d+|"
                 r"BuildRequires|Requires|Provides|Obsoletes|"
                 r"Conflicts|Group):\s*(.*)$")
SEC = re.compile(r"^%(" + "|".join(SECTION) + r")(?:\s+(.*))?$")
LOG = re.compile(r"^\*\s+[A-Z][a-z]{2}\s+[A-Z][a-z]{2}\s+\d{1,2}\s+"
                 r"\d{4}\s+.+<[^<>]+>\s+-\s+\S+$")
CHG = re.compile(r"^\*\s+([A-Z][a-z]{2})\s+([A-Z][a-z]{2})\s+(\d{1,2})"
                 r"\s+(\d{4})\s")
DOW = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MACRO = re.compile(r"^%(?:global|define)\s+(\w+)\s+(.+)$")
BAD = re.compile(r"\b(TODO|FIXME|XXX)\b")
SRC = re.compile(r"^Source\d+$")
# 摘要比对看的是「配方声明的全部取源项」，Patch 与 Source 同权。
SRC_PATCH = re.compile(r"^(?:Source\d+|Patch\d+)$")
# 校验器自己的元数据行，由本工具读取，rpm 只当作普通注释。
DIRECTIVE = "spec-lint:"
GEN = re.compile(rf"^#\s*{DIRECTIVE}\s*generated-source\s+(\S+)$")
ROOT = re.compile(rf"^#\s*{DIRECTIVE}\s*source-root\s+(\S+)$")
BUNDLE = re.compile(rf"^#\s*{DIRECTIVE}\s*source-bundle\s+(\S+)$")
URL = re.compile(rf"^#\s*{DIRECTIVE}\s*source-url\s+(\S+)\s+(\S+)\s+"
                 r"([0-9a-f]{64})$")
RPM = re.compile(rf"^#\s*{DIRECTIVE}\s*source-rpm\s+(\S+)\s+(\S+)\s+"
                 r"([0-9a-f]{64})$")
DIRECTIVE_LINE = re.compile(rf"^\s*#\s*{DIRECTIVE}")
CMT = re.compile(r"^\s*#")
CMT_MACRO = re.compile(r"(?<!%)%(?:\{|\w)")
# 变更记录里常有「覆盖率 95%」这类字面百分号，`\w` 会把紧随其后的汉字当宏名，
# 故记录侧只认 ASCII 宏名形态（%{…} 或 %[A-Za-z_]）。
LOG_MACRO = re.compile(r"(?<!%)%(?:\{|[A-Za-z_])")
COMMENT_HIT = re.compile(rf"^\s*#(?!\s*{DIRECTIVE}).*?"
                         r"(?P<mac>(?<!%)%(?:\{|\w))")
DEFINE = re.compile(r"^%(?:define|undefine)\b")
BUILDROOT = re.compile(r"^BuildRoot\s*:")
VER_ID = re.compile(r'^VERSION_ID="?([^"\n]+)"?$', re.M)
VARIANT = re.compile(r"^VARIANT_ID=", re.M)
# command -v 对 shell 内建回的是名字而不是路径（true 就回 "true"）。把它
# 塞进 $( ) 当文件来源，install/cp 取到的是当前目录下的同名文件，构建期
# 必失败（run 42815827730 的 %check）。判存在的写法 `command -v X >/dev/null`
# 不在本规则内。
SUB_BUILTIN = re.compile(r"\$\(\s*command\s+-v\s+"
                         r"(?:true|false|test|echo|printf|cd|umask)\b")
SUBCMD = re.compile(r"^(?!\s*#).*?" + SUB_BUILTIN.pattern)
# %check 里对单元的逐字断言是「单元与判据同源」的唯一执行面：断言串在本仓
# spec、单元在 system/units，两处各自演化时断言恒假却不报错，直到镜像组装
# 走完 %check 才亮红（0.0.5 的 aarch64 组装即停在这里，已越过约四十分钟的
# 装配）。本规则在提交侧复算这条等值关系。
UNIT_GREP = re.compile(r"grep\s+-qxF\s+(?P<q>['\"])(?P<needle>.*?)"
                       r"(?P=q)\s*\\?\s*$")
UNIT_REF = re.compile(r"%\{buildroot\}%\{_unitdir\}/(\S+)")


def strip_cmt(line: str) -> str:
    return line.split("#", 1)[0].strip()


def collect_macros(lines: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in lines:
        hit = MACRO.match(strip_cmt(raw))
        if hit:
            out.setdefault(hit.group(1), hit.group(2).strip())
    return out


def expand(text: str, macros: dict[str, str], depth: int = 0) -> str:
    if depth > 8:
        return text
    out = _subst(text, macros)
    if out == text:
        return out
    return expand(out, macros, depth + 1)


def _subst(text: str, macros: dict[str, str]) -> str:
    for name, val in macros.items():
        text = text.replace("%{" + name + "}", val)
    return text


def head_lines(lines: list[str]):
    """首个段头之前的源码行（行号, 去注释文本）。"""
    for num, raw in enumerate(lines, 1):
        if SEC.match(raw):
            return
        yield num, strip_cmt(raw)


def parse_tags(lines: list[str]) -> dict[str, tuple[int, str]]:
    tags: dict[str, tuple[int, str]] = {}
    for num, line in head_lines(lines):
        hit = TAG.match(line)
        if hit:
            tags.setdefault(hit.group(1), (num, hit.group(2).strip()))
    return tags


def parse_secs(lines: list[str]) -> list[tuple[str, str, int]]:
    return [(hit.group(1), (hit.group(2) or "").strip(), num)
            for num, hit in match_lines(SEC, map(str.rstrip, lines))]


def walk_files(root: Path) -> dict[str, list[Path]]:
    index: dict[str, list[Path]] = {}
    for path in filter(tracked_file, root.rglob("*")):
        index.setdefault(path.name, []).append(path)
    return index


def tracked_file(path: Path) -> bool:
    return path.is_file() and ".git" not in path.parts


def build_index(roots: list[Path]) -> dict[str, set[Path]]:
    index: dict[str, set[Path]] = {}
    for root in roots:
        for name, hits in walk_files(root).items():
            index.setdefault(name, set()).update(hits)
    return index


def check_req(tags: dict, issues: list[Issue]) -> None:
    """必需字段与架构声明：缺一项，rpmbuild 就不会给出可用的包。"""
    emit_all(issues, [(name not in tags, "E001", 1,
                       f"missing required tag: {name}")
                      for name in REQUIRED])
    emit_if(issues, not ARCH & set(tags), "E001", 1,
            "missing BuildArch or ExclusiveArch")


def check_meta(tags: dict, issues: list[Issue]) -> None:
    """取值受限的字段：许可证须在允许清单内，发行号须带 %{?dist}。"""
    check_license(tags.get("License"), issues)
    check_release(tags.get("Release"), issues)


def check_license(item: tuple[int, str] | None,
                  issues: list[Issue]) -> None:
    if item:
        num, val = item
        emit_if(issues, val not in SPDX, "E004", num,
                f"license not allowed: {val}")


def check_release(item: tuple[int, str] | None,
                  issues: list[Issue]) -> None:
    if item:
        num, val = item
        emit_if(issues, not val.endswith("%{?dist}"), "E003", num,
                "Release must end with %{?dist}")


def check_name(tags: dict, path: Path, issues: list[Issue]) -> None:
    item = tags.get("Name")
    if item is None:
        return
    num, val = item
    emit_if(issues, not val.startswith("airymaxos-"), "E002", num,
            f"bad package prefix: {val}")
    emit_if(issues, val != path.stem, "E014", num,
            "file name differs from Name")


def parse_gen(lines: list[str]) -> set[str]:
    return {hit.group(1)
            for _, hit in match_lines(GEN, map(str.strip, lines))}


def parse_roots(lines: list[str], path: Path) -> list[tuple[int, Path]]:
    return [(num, (path.parent / hit.group(1)).resolve())
            for num, hit in match_lines(ROOT, map(str.strip, lines))]


def parse_bundles(lines: list[str], path: Path,
                  ver: str) -> list[tuple[int, Path, str]]:
    rows = []
    for num, hit in match_lines(BUNDLE, map(str.strip, lines)):
        src = (path.parent / hit.group(1)).resolve()
        rows.append((num, src, f"{src.name}-{ver}.tar.gz"))
    return rows


def parse_fetch(lines: list[str],
                pattern: re.Pattern) -> list[tuple[int, str, str, str]]:
    return [(num, hit.group(1), hit.group(2), hit.group(3))
            for num, hit in match_lines(pattern, map(str.strip, lines))]


def bad_source(name: str, url: str) -> bool:
    """Source 名不能带路径分隔符，地址必须是 https 且不带宏。"""
    return any(("/" in name, not url.startswith("https://"), "%" in url))


def source_problems(kind: str, num: int, name: str, url: str, refs: set[str],
                    index: dict[str, set[Path]], seen: set[str],
                    issues: list[Issue]) -> None:
    """按固定次序记下这一条 source 的问题：形态、重名、未引用、被提交。"""
    emit_all(issues, [
        (bad_source(name, url), "E010", num, f"bad {kind}: {name} {url}"),
        (name in seen, "E010", num, f"duplicate {kind}: {name}"),
        (name not in refs, "E010", num, f"{kind} not referenced: {name}"),
        (bool(index.get(name)), "E010", num,
         f"{kind} must not be committed: {name}"),
    ])


def source_refs(tags: dict, macros: dict[str, str]) -> set[str]:
    """%Source/%Patch 展开后的文件名，用作「这一条 source 是否被引用」的判据。"""
    return {expand(tags[tag][1], macros) for tag in filter(SRC.match, tags)}


def check_fetch(kind: str, items: list[tuple[int, str, str, str]],
                tags: dict, index: dict[str, set[Path]],
                macros: dict[str, str], issues: list[Issue]) -> set[str]:
    refs = source_refs(tags, macros)
    names: set[str] = set()
    for num, name, url, _sum in items:
        source_problems(kind, num, name, url, refs, index, names, issues)
        names.add(name)
    return names


def bundle_problems(num: int, src: Path, name: str, refs: set[str],
                    index: dict[str, set[Path]], seen: set[str],
                    issues: list[Issue]) -> bool:
    """记下这一条 SourceN 目录的问题；目录缺失时后续判据无意义，返回 False。"""
    if not src.is_dir():
        issues.append(Issue("E010", num, f"missing source bundle: {src}"))
        return False
    emit_all(issues, [
        (not bundle_file(src), "E010", num, f"empty source bundle: {src}"),
        (name in seen, "E010", num, f"duplicate source bundle: {name}"),
        (name not in refs, "E010", num, f"bundle not referenced: {name}"),
        (bool(index.get(name)), "E010", num,
         f"bundle must not be committed: {name}"),
    ])
    return True


def bundle_file(src: Path) -> bool:
    return any(item.is_file() for item in src.rglob("*"))


def check_bundles(bundles: list[tuple[int, Path, str]], tags: dict,
                  index: dict[str, set[Path]], macros: dict[str, str],
                  issues: list[Issue]) -> set[str]:
    refs = source_refs(tags, macros)
    names: set[str] = set()
    for num, src, name in bundles:
        if bundle_problems(num, src, name, refs, index, names, issues):
            names.add(name)
    return names


def check_srcs(tags: dict, index: dict[str, set[Path]],
               macros: dict[str, str], gen: set[str],
               issues: list[Issue]) -> None:
    seen: set[str] = set()
    for tag in sorted(filter(SRC.match, tags)):
        num, raw = tags[tag]
        check_src(expand(raw, macros), num, index, gen, seen, issues)


def check_src(val: str, num: int, index: dict[str, set[Path]],
              gen: set[str], seen: set[str], issues: list[Issue]) -> None:
    if "/" in val:
        issues.append(Issue("E010", num, "Source must be a file name"))
        return
    if val in seen:
        issues.append(Issue("E010", num, f"duplicate source: {val}"))
        return
    seen.add(val)
    if val in gen:
        return
    check_src_hits(index.get(val, set()), val, num, issues)


def check_src_hits(hits: set[Path], val: str, num: int,
                   issues: list[Issue]) -> None:
    emit_if(issues, not hits, "E010", num, f"missing source: {val}")
    emit_if(issues, len(hits) > 1, "E010", num, f"ambiguous source: {val}")


def spec_roots(path: Path, root: Path) -> list[Path]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [root] + [extra for _, extra in parse_roots(lines, path)
                     if extra.is_dir()]


def src_hashes(path: Path, root: Path) -> dict[str, str]:
    """本配方声明的 Source/Patch 各自解析到的文件摘要。

    先只看配方自身目录，再退到 source-root 搜索根；build-rpms 把所有配方的
    Source 汇进同一个 SOURCES 目录，同名的两份不同内容在那里只能二选一。
    """
    lines = path.read_text(encoding="utf-8").splitlines()
    macros = collect_macros(lines)
    local = build_index([path.parent])
    wide: dict[str, set[Path]] = {}
    out: dict[str, str] = {}
    for tag, (_, raw) in parse_tags(lines).items():
        if not SRC_PATCH.match(tag):
            continue
        name = expand(raw, macros)
        hits = local_hits(name, local, wide, path, root)
        if hits and len(hits) == 1:
            out[name] = hashlib.sha256(
                next(iter(hits)).read_bytes()).hexdigest()
    return out


def local_hits(name: str, local: dict[str, set[Path]],
               wide: dict[str, set[Path]], path: Path,
               root: Path) -> set[Path] | None:
    """先在配方目录找；找不到时按需建宽索引并缓存。"""
    hits = local.get(name)
    if hits is not None:
        return hits
    if not wide:
        wide.update(build_index(spec_roots(path, root)))
    return wide.get(name)


def check_shared(paths: list[Path], root: Path) -> list[Issue]:
    seen: dict[str, dict[str, list[str]]] = {}
    for path in paths:
        try:
            hits = src_hashes(path, root)
        except OSError as err:
            return [Issue("E019", 1, f"cannot read {err.filename}")]
        add_hashes(seen, path.name, hits)
    return shared_issues(seen)


def add_hashes(seen: dict[str, dict[str, list[str]]], who: str,
               hits: dict[str, str]) -> None:
    for name, sha in hits.items():
        seen.setdefault(name, {}).setdefault(sha, []).append(who)


def shared_issues(seen: dict[str, dict[str, list[str]]]) -> list[Issue]:
    issues: list[Issue] = []
    for name in sorted(seen):
        emit_shared(issues, name, seen[name])
    return issues


def emit_shared(issues: list[Issue], name: str,
                groups: dict[str, list[str]]) -> None:
    if len(groups) < 2:
        return
    who = ", ".join(sorted(p for lst in groups.values() for p in lst))
    issues.append(Issue("E019", 1, f"source name with differing "
                                  f"content: {name} ({who})"))


def check_secs(secs: list[tuple[str, str, int]],
               issues: list[Issue]) -> None:
    names = [item[0] for item in secs]
    emit_all(issues, [(name not in names, "E007", 1,
                       f"missing section: %{name}")
                      for name in MUST])
    check_subs(names, issues)


def check_subs(names: list[str], issues: list[Issue]) -> None:
    subs = names.count("package")
    emit_if(issues, names.count("files") < subs + 1, "E009", 1,
            "subpackage without %files")
    emit_if(issues, names.count("description") < subs + 1, "E009", 1,
            "subpackage without %description")


def sec_end(lines: list[str], secs: list[tuple[str, str, int]],
            pos: int) -> int:
    """段区间右端：下一个段头前一行；末段取文件末尾。"""
    if pos + 1 < len(secs):
        return secs[pos + 1][2] - 1
    return len(lines)


def named_secs(secs: list[tuple[str, str, int]],
               name: str) -> list[tuple[int, tuple[str, str, int]]]:
    """按段名筛出 (段序号, 段项)，保留原始次序。"""
    return [(pos, item) for pos, item in enumerate(secs)
            if item[0] == name]


def files_body(lines: list[str], secs: list[tuple[str, str, int]],
               pos: int) -> list[str]:
    """%files 段正文：去注释与空行后的行。"""
    out = []
    for raw in lines[secs[pos][2]:sec_end(lines, secs, pos)]:
        line = strip_cmt(raw)
        if line:
            out.append(line)
    return out


def report_files(num: int, body: list[str], issues: list[Issue]) -> None:
    """%files 段既不能为空，也必须至少有一条 / 或 % 开头的条目。"""
    if not body:
        issues.append(Issue("E008", num, "%files section is empty"))
        return
    emit_if(issues, not has_path(body), "E008", num, "%files has no path")


def has_path(body: list[str]) -> bool:
    return any(x.startswith(("/", "%")) for x in body)


def check_files(lines: list[str], secs: list[tuple[str, str, int]],
                issues: list[Issue]) -> None:
    for pos, (_name, _arg, num) in named_secs(secs, "files"):
        report_files(num, files_body(lines, secs, pos), issues)


def chg_body(lines: list[str], secs: list[tuple[str, str, int]]
             ) -> tuple[int, list[str]] | None:
    """最后一处 %changelog 的起始行与去空行正文；没有该段时返回 None。"""
    logs = named_secs(secs, "changelog")
    if not logs:
        return None
    num = logs[-1][1][2]
    return num, body_lines(lines, num)


def body_lines(lines: list[str], num: int) -> list[str]:
    return [x for x in lines[num:] if x.strip()]


def log_head(num: int, body: list[str], issues: list[Issue]) -> None:
    """头部行与首条条目：rpm 要求两者格式合规且至少有一条记录。"""
    emit_if(issues, not LOG.match(body[0].strip()), "E011", num + 1,
            "bad changelog header")
    emit_if(issues, not has_entry(body), "E011", num + 1,
            "missing changelog entry")


def has_entry(body: list[str]) -> bool:
    return len(body) > 1 and body[1].lstrip().startswith("- ")


def check_log(lines: list[str], secs: list[tuple[str, str, int]],
              issues: list[Issue]) -> None:
    hit = chg_body(lines, secs)
    if hit is None:
        return
    num, body = hit
    if not body:
        issues.append(Issue("E011", num, "%changelog is empty"))
        return
    log_head(num, body, issues)
    check_dow(lines, num, issues)
    check_log_macros(lines, num + 1, issues)


def check_log_macros(lines: list[str], start: int,
                     issues: list[Issue]) -> None:
    """%changelog 正文里的裸 % 宏须写成 %%；rpm 在记录里照样展开宏。"""
    for off in range(start - 1, len(lines)):
        hit = LOG_MACRO.search(lines[off])
        if hit:
            issues.append(Issue("E021", off + 1,
                                f"escape macro in changelog: {hit.group(0)}"))


# rpm 只告警不报错的缺陷：星期手工填写，与实际日期不符时打包日志里出现
# "bogus date"。这类笔误不会让构建失败，却会一路进到发行资产的元数据，
# 所以由 lint 拦在提交侧。
def check_dow(lines: list[str], start: int, issues: list[Issue]) -> None:
    for off in range(start, len(lines)):
        tag = chg_tag(lines[off].strip())
        emit_if(issues, tag is not None, "E017", off + 1,
                f"changelog weekday is {tag}")


def chg_tag(line: str) -> str | None:
    hit = CHG.match(line)
    if not hit:
        return None
    try:
        day = datetime.date(int(hit.group(4)),
                            datetime.datetime.strptime(hit.group(2), "%b").month,
                            int(hit.group(3)))
    except ValueError:
        return "?"
    tag = DOW[day.weekday()]
    return None if tag == hit.group(1) else tag


def check_cmt(lines: list[str], issues: list[Issue]) -> None:
    for num, hit in match_lines(COMMENT_HIT, lines):
        issues.append(Issue("E015", num,
                            f"escape macro in comment: {hit.group('mac')}"))


def check_scan(lines: list[str], issues: list[Issue]) -> None:
    for num, raw in enumerate(lines, 1):
        emit_if(issues, DEFINE.match(raw), "E005", num,
                "use %global, not %define")
        emit_if(issues, BUILDROOT.match(raw), "E006", num,
                "BuildRoot is forbidden")
        emit_if(issues, BAD.search(raw), "E013", num, "placeholder marker found")
        emit_if(issues, SUBCMD.search(raw), "E018", num,
                "command -v of a builtin is not a file path")


def unit_path(lines: list[str], start: int, end: int, roots: list[Path],
              macros: dict[str, str]) -> tuple[str, Path] | None:
    """逐字断言落点的 (相对路径, 源文件)。

    落点是紧随其后的第一条非空行里的 %{_unitdir} 引用。该行不含引用，或
    搜索根下没有这个文件时，本工具无从判定——宏没展开的路径同样找不到文件，
    因此不必单独判 %。
    """
    for num in range(start + 1, end):
        raw = lines[num - 1].strip()
        if not raw:
            continue
        hit = UNIT_REF.search(raw)
        if hit is None:
            return None
        rel = expand(hit.group(1), macros)
        return _unit_find(roots, rel)
    return None


def _unit_find(roots: list[Path], rel: str) -> tuple[str, Path] | None:
    for root in roots:
        path = root / rel
        if path.is_file():
            return rel, path
    return None


def unit_assert(lines: list[str], num: int, end: int, roots: list[Path],
                macros: dict[str, str]) -> Issue | None:
    """一行逐字断言与单元源文件的比对；不是断言或无从判定时返回 None。"""
    hit = UNIT_GREP.search(lines[num - 1])
    if hit is None:
        return None
    got = unit_path(lines, num, end, roots, macros)
    if got is None:
        return None
    rel, src = got
    needle = hit.group("needle").replace("%%", "%")
    return absent_issue(rel, src, needle, num)


def absent_issue(rel: str, src: Path, needle: str, num: int) -> Issue | None:
    body = {raw.rstrip() for raw in
            src.read_text(encoding="utf-8").splitlines()}
    if needle in body:
        return None
    return Issue("E020", num, f"assertion absent from {rel}: {needle}")


def check_units(lines: list[str], secs: list[tuple[str, str, int]],
                roots: list[Path], macros: dict[str, str],
                issues: list[Issue]) -> None:
    """%check 对单元的逐字断言必须在源文件里逐字存在。"""
    for pos, (_name, _arg, start) in named_secs(secs, "check"):
        end = sec_end(lines, secs, pos) + 1
        for num in range(start + 1, end):
            bad = unit_assert(lines, num, end, roots, macros)
            if bad:
                issues.append(bad)


def check_ver(ver: str, root: Path, issues: list[Issue]) -> None:
    path = root / "release" / "os-release"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        issues.append(Issue("E012", 1, f"cannot read {path}"))
        return
    check_ver_id(ver, text, issues)
    check_variant(text, issues)


def check_ver_id(ver: str, text: str, issues: list[Issue]) -> None:
    hit = VER_ID.search(text)
    if not hit:
        issues.append(Issue("E012", 1, "VERSION_ID missing in os-release"))
        return
    emit_if(issues, hit.group(1) != ver, "E012", 1,
            f"version {ver} != VERSION_ID {hit.group(1)}")


def check_variant(text: str, issues: list[Issue]) -> None:
    var = VARIANT.search(text)
    if not var:
        return
    num = text.count("\n", 0, var.start()) + 1
    issues.append(Issue("E016", num, "VARIANT_ID breaks openEuler "
                                     "scriptlets that lack variant "
                                     "assets"))


def spec_roots_list(lines: list[str], path: Path, root: Path,
                    issues: list[Issue]) -> list[Path]:
    roots = [root]
    for num, extra in parse_roots(lines, path):
        if extra.is_dir():
            roots.append(extra)
        else:
            issues.append(Issue("E010", num, f"missing source root: {extra}"))
    return roots


def lint_text(text: str, path: Path, root: Path) -> list[Issue]:
    lines = text.splitlines()
    macros = collect_macros(lines)
    tags = parse_tags(lines)
    secs = parse_secs(lines)
    ver = expand(tags.get("Version", (0, ""))[1], macros)
    macros["version"] = ver
    gen = {expand(item, macros) for item in parse_gen(lines)}
    issues: list[Issue] = []
    roots = spec_roots_list(lines, path, root, issues)
    index = build_index(roots)
    gen |= check_bundles(parse_bundles(lines, path, ver), tags, index,
                         macros, issues)
    for kind, pattern in (("source-url", URL), ("source-rpm", RPM)):
        gen |= check_fetch(kind, parse_fetch(lines, pattern), tags, index,
                           macros, issues)
    check_req(tags, issues)
    check_meta(tags, issues)
    check_name(tags, path, issues)
    check_srcs(tags, index, macros, gen, issues)
    check_secs(secs, issues)
    check_files(lines, secs, issues)
    check_log(lines, secs, issues)
    check_cmt(lines, issues)
    check_scan(lines, issues)
    check_units(lines, secs, roots, macros, issues)
    check_ver(ver, root, issues)
    return sorted(issues, key=lambda item: (item.line, item.code))


def lint_spec(path: Path, root: Path) -> list[Issue]:
    return lint_text(path.read_text(encoding="utf-8"), path, root)


def arguments(args: list[str]) -> list[Path] | None:
    """解析目标配方；任何选项都返回 None，由调用点退用法错误。

    本工具没有开关：拼错的开关若按目标路径处理，会得到「找不到配方」这种
    更难懂的失败。
    """
    flags = [arg for arg in args if arg.startswith("--")]
    if flags:
        print(f"spec_lint: unknown option {flags[0]}", file=sys.stderr)
        return None
    return [Path(arg) for arg in args]


def _targets(args: list[str], root: Path
             ) -> tuple[list[Path] | None, bool]:
    targets = arguments(args)
    if targets is None:
        return None, False
    if targets:
        return targets, True
    return sorted((root / "specs").rglob("*.spec")), False


def _lint_all(targets: list[Path], root: Path) -> int | None:
    total = 0
    for path in targets:
        try:
            issues = lint_spec(path, root)
        except OSError as err:
            print(f"spec_lint: {err}", file=sys.stderr)
            return None
        total += dump(path, issues)
    return total


def _shared_total(root: Path) -> int:
    specs = [p for p in sorted(root.rglob("*.spec"))
             if ".git" not in p.parts]
    return dump(root / "<shared>", check_shared(specs, root))


def main(argv: list[str]) -> int:
    root = Path(__file__).resolve().parent.parent
    targets, explicit = _targets(argv[1:], root)
    if targets is None:
        return 2
    if not targets:
        print("spec_lint: no spec file found", file=sys.stderr)
        return 2
    total = _lint_all(targets, root)
    if total is None:
        return 2
    if not explicit:
        total += _shared_total(root)
    return report("spec_lint", total)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
