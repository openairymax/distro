#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# ks_spec.py — 从安装配方提取仓库、包规格与 comps 元数据
#
# 构建期闭包收割与安装期解析必须读同一份事实：kickstart 是仓库集合与
# 包清单的唯一来源（SSoT）。本工具把配方翻译成 dnf 可直接消费的仓库表
# 与包规格，避免构建脚本另抄一份包名而在两处漂移。
#
# 子命令：
#   repos [--skip-file] FILE   输出 <name>\t<baseurl>\t<cost>
#   pkgs [--comps FILE] FILE   输出 <install|exclude>\t<规格>
#   envs FILE                  输出配方引用的环境 <id>
#   verify DIR --env ID        校验载荷仓库 comps 是否携带该环境及其组
#   resolve FILE DIR --comps F 校验载荷能按包名解析安装事务请求的成员
#   install FILE               输出安装期配方（安装源改指载荷，剔除网络仓库）
#
# 同一份配方表达两个姿态，投影是纯函数：
#   构建期 — 上游网络仓库 + 载荷仓库，闭包收割要能解析全部依赖；
#   安装期 — 只剩 file:// 载荷仓库，装机不触网，公网不可达也能装完。
# 安装期配方不手抄第二份，避免包清单与仓库表在两处漂移。
#
# @^环境 只在 anaconda 语境成立：dnf 命令行把 @^airymax-workstation 当作
# 组名 ^airymax-workstation 求解并报 "not available"。收割器因此按
# comps 的 environment/grouplist 展开为 @组，与安装期读同一份 comps，
# 两端事务才等价。展开同时下钻组引用（grouplist），保证桌面组与核心组
# 只解一次。
#
# verify 用在镜像组装之后：createrepo_c 重写 comps 时若丢弃 environment
# 段，交互安装的软件选择与按环境解析都会失败，必须在出镜像前拒绝。
# resolve 补上另一半：组内成员按包名匹配，不参与 provides 解析，写一个
# 上游只有虚拟 provide 的名字（如 grub2）不会报错，而是整条静默丢弃，
# 装机时才暴露成缺包（0.0.3 首次 L2 装机即由此失败）。显式请求则相反：
# 安装期按包名或 Provides 解析，glibc-langpack-* 一类名字由聚合包提供，
# 只比包名会把可安装的载荷判成缺件，因此两条判据分开做。校验集合取安装
# 事务真正请求的部分——环境 grouplist 展开出的组只装 mandatory 与
# default 成员，optional 成员要用户显式勾选才进事务（dnf 的
# group_package_types 与 anaconda 的选中语义一致）；按 comps 全量成员
# 校验会把「声明为不装」的包算成缺包，反向掩盖真实缺口。
# repomd.xml 带默认命名空间，comps 也可能带，XML 一律按本地名匹配，
# 否则真实仓库会被误判成没有 group 数据。
#
# 退出码：0 成功；5 配方或 comps 不满足。
#
# Author: Liren Wang <wangliren@spharx.cn>
# Version: 0.0.5
# ===========================================================================

from __future__ import annotations

import argparse
import gzip
import shlex
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

EINVAL = 5
ENV_HEAD = "@^"
GROUP_HEAD = "@"
GZIP_MAGIC = b"\x1f\x8b"
VENDOR = "airymaxos-offline"
REQ_KINDS = frozenset({"mandatory", "default"})


def opt(words: list[str], key: str) -> str | None:
    for pos, word in enumerate(words):
        if word == key:
            return words[pos + 1] if pos + 1 < len(words) else None
        if word.startswith(key + "="):
            return word[len(key) + 1:]
    return None


def top_lines(text: str):
    for line in text.splitlines():
        word = line.strip()
        if not word or word.startswith("#"):
            continue
        if word.startswith("%"):
            return
        yield word


def _url_row(words: list[str]) -> tuple[str, str, str]:
    base = opt(words, "--url")
    if not base:
        raise ValueError("url 指令缺少 --url")
    return ("baseos", base, "1000")


def _repo_row(words: list[str]) -> tuple[str, str, str]:
    name = opt(words, "--name")
    base = opt(words, "--baseurl")
    if not name or not base:
        raise ValueError("repo 指令缺少 --name 或 --baseurl")
    return (name, base, opt(words, "--cost") or "1000")


def repos(text: str) -> list[tuple[str, str, str]]:
    rows: list[tuple[str, str, str]] = []
    for word in top_lines(text):
        words = shlex.split(word)
        if words[0] == "url":
            rows.append(_url_row(words))
        elif words[0] == "repo":
            rows.append(_repo_row(words))
    return rows


def payload_url(rows: list[tuple[str, str, str]]) -> str:
    for name, base, _cost in rows:
        if name == VENDOR:
            return base
    raise ValueError(f"配方缺少 {VENDOR} 仓库")


def rewrite(line: str, key: str, val: str) -> str:
    words = shlex.split(line)
    out: list[str] = []
    pos = 0
    while pos < len(words):
        word = words[pos]
        if word == key:
            out += [key, val]
            pos += 2
        else:
            out.append(f"{key}={val}" if word.startswith(key + "=") else word)
            pos += 1
    return " ".join(out)


def console_args(arch: str) -> str:
    """按架构给出 bootloader 的控制台集合，末位固定 tty0。"""
    serial = "ttyAMA0,115200" if arch == "aarch64" else "ttyS0,115200"
    return f"console={serial} console=tty0"


def _no_console(tok: str) -> bool:
    return not tok.startswith("console=")


def _no_append(tok: str) -> bool:
    return not tok.startswith("--append")


def _keep(toks: list[str], pred) -> list[str]:
    return [tok for tok in toks if pred(tok)]


def set_consoles(word: str, arch: str) -> str:
    """替换 bootloader 行里的 console= 集合，其余参数原样保留。"""
    words = shlex.split(word)
    rest = _keep(shlex.split(opt(words, "--append") or ""), _no_console)
    app = " ".join([console_args(arch)] + rest)
    kept = _keep(shlex.split(word), _no_append)
    return " ".join(kept + ['--append="%s"' % app])


def _proj_skip(word: str) -> bool:
    return not word or word.startswith("#")


def _proj_word(words: list[str], word: str, base: str,
               arch: str) -> str | None:
    if words[0] == "url":
        return rewrite(word, "--url", base) + "\n"
    if words[0] == "bootloader":
        return set_consoles(word, arch) + "\n"
    return None


def proj_line(line: str, base: str, arch: str) -> str | None:
    word = line.strip()
    if _proj_skip(word):
        return line
    words = shlex.split(word)
    got = _proj_word(words, word, base, arch)
    if got is not None:
        return got
    if words[0] == "repo" and opt(words, "--name") != VENDOR:
        return None
    return line


def _pose_names(rows) -> list[str]:
    return [row[0] for row in rows]


def _pose_base(rows, base: str) -> bool:
    for row in rows:
        if row[1] != base:
            return False
    return True


def check_pose(text: str, src: str, base: str) -> None:
    if pkgs(text) != pkgs(src):
        raise ValueError("投影改变了包清单")
    rows = repos(text)
    if _pose_names(rows) != ["baseos", VENDOR]:
        raise ValueError("投影后仓库表不纯净")
    if not _pose_base(rows, base):
        raise ValueError("投影后仓库未指向载荷")


def _proj_head(lines: list[str]) -> int:
    return next((pos for pos, line in enumerate(lines)
                 if line.strip().startswith("%")), len(lines))


def _proj_body(lines: list[str], head: int, base: str,
               arch: str) -> list[str]:
    rows = (proj_line(line, base, arch) for line in lines[:head])
    return [row for row in rows if row is not None]


def project(text: str, arch: str = "x86_64") -> str:
    base = payload_url(repos(text))
    lines = text.splitlines(keepends=True)
    head = _proj_head(lines)
    body = _proj_body(lines, head, base, arch)
    flowed = "".join(body + lines[head:])
    check_pose(flowed, text, base)
    return flowed


def pkg_row(word: str) -> tuple[str, str] | None:
    """把一个 %packages 行归一成 (kind, spec)；空行与注释返回 None。"""
    if not word or word.startswith("#"):
        return None
    if word.startswith("-"):
        return ("exclude", word[1:])
    return ("install", word)


def _pkg_enter(inside: bool) -> bool:
    if inside:
        raise ValueError("嵌套 %packages")
    return True


def _pkg_line(word: str, rows: list[tuple[str, str]]) -> bool:
    if word == "%end":
        return False
    row = pkg_row(word)
    if row is not None:
        rows.append(row)
    return True


def _pkg_feed(word: str, rows: list[tuple[str, str]],
              inside: bool) -> tuple[bool, bool]:
    if word.startswith("%packages"):
        return _pkg_enter(inside), False
    if not inside:
        return False, False
    return inside, not _pkg_line(word, rows)


def pkgs(text: str) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    inside = False
    for line in text.splitlines():
        inside, done = _pkg_feed(line.strip(), rows, inside)
        if done:
            return rows
    if inside:
        raise ValueError("%packages 缺少 %end")
    return rows


def env_ids(rows: list[tuple[str, str]]) -> list[str]:
    return [spec[2:] for kind, spec in rows
            if kind == "install" and spec.startswith(ENV_HEAD)]


def comps_tree(path: Path) -> ET.Element:
    try:
        return ET.parse(path).getroot()
    except OSError as err:
        raise ValueError(f"comps 读取失败: {err}") from err
    except ET.ParseError as err:
        raise ValueError(f"comps 解析失败: {err}") from err


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _desc(root: ET.Element, name: str) -> list[ET.Element]:
    return [node for node in root.iter() if _local(node.tag) == name]


def _kids(node: ET.Element, name: str) -> list[ET.Element]:
    return [kid for kid in node if _local(kid.tag) == name]


def _text(node: ET.Element, name: str) -> str:
    kids = _kids(node, name)
    return (kids[0].text or "").strip() if kids else ""


def _refs(node: ET.Element) -> list[str]:
    return [ref.text.strip() for lst in _kids(node, "grouplist")
            for ref in _kids(lst, "groupid") if ref.text and ref.text.strip()]


def _grp_reqs(node: ET.Element) -> list[ET.Element]:
    return [req for lst in _kids(node, "packagelist")
            for req in _kids(lst, "packagereq")]


def _grp_rows(reqs: list[ET.Element]) -> list[tuple[str, str]]:
    return [(req.get("type") or "default", (req.text or "").strip())
            for req in reqs]


def grp_members(root: ET.Element) -> dict[str, list[tuple[str, str]]]:
    """组内成员及类型；类型缺省按 default 计（comps DTD 的默认值）。"""
    out: dict[str, list[tuple[str, str]]] = {}
    for node in _desc(root, "group"):
        gid = _text(node, "id")
        if not gid:
            raise ValueError("comps 包组缺少 id")
        out[gid] = _grp_rows(_grp_reqs(node))
    return out


def comps_ids(root: ET.Element):
    groups: dict[str, list[str]] = {}
    for node in _desc(root, "group"):
        gid = _text(node, "id")
        if not gid:
            raise ValueError("comps 包组缺少 id")
        groups[gid] = _refs(node)
    envs: dict[str, list[str]] = {}
    for node in _desc(root, "environment"):
        eid = _text(node, "id")
        if not eid:
            raise ValueError("comps 环境缺少 id")
        envs[eid] = _refs(node)
    return envs, groups


def add_group(gid: str, groups: dict[str, list[str]], out: list[str]) -> None:
    if gid in out:
        return
    out.append(gid)
    for ref in groups.get(gid, ()):
        add_group(ref, groups, out)


def _env_need(eid: str, envs: dict[str, list[str]]) -> list[str]:
    if eid not in envs:
        raise ValueError(f"comps 未定义环境: {eid}")
    if not envs[eid]:
        raise ValueError(f"comps 环境没有默认组: {eid}")
    return envs[eid]


def _env_add(eid: str, gid: str, groups: dict[str, list[str]],
             out: list[str]) -> None:
    if gid not in groups:
        raise ValueError(f"环境 {eid} 引用的组未定义: {gid}")
    add_group(gid, groups, out)


def expand_env(eid: str, envs: dict[str, list[str]],
               groups: dict[str, list[str]]) -> list[str]:
    out: list[str] = []
    for gid in _env_need(eid, envs):
        _env_add(eid, gid, groups, out)
    return [GROUP_HEAD + gid for gid in out]


def _spawn(kind: str, spec: str, envs: dict[str, list[str]],
           groups: dict[str, list[str]]) -> list[tuple[str, str]]:
    if kind == "install" and spec.startswith(ENV_HEAD):
        return [("install", row)
                for row in expand_env(spec[2:], envs, groups)]
    return [(kind, spec)]


def _uniq_rows(rows: list[tuple[str, str]]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for row in rows:
        if row not in out:
            out.append(row)
    return out


def expand_envs(rows: list[tuple[str, str]],
                comps: Path) -> list[tuple[str, str]]:
    envs, groups = comps_ids(comps_tree(Path(comps)))
    spawned = [row for kind, spec in rows
               for row in _spawn(kind, spec, envs, groups)]
    return _uniq_rows(spawned)


def _grp_names(members: dict[str, list[tuple[str, str]]],
               spec: str) -> set[str]:
    gid = spec[len(GROUP_HEAD):]
    if gid not in members:
        raise ValueError(f"comps 未定义包组: {gid}")
    return {name for typ, name in members[gid]
            if typ in REQ_KINDS and name}


def need_split(rows: list[tuple[str, str]],
               comps: Path) -> tuple[set[str], set[str]]:
    """把安装事务拆成「组内成员」与「显式请求」两组名字。

    组内成员来自 comps，是落盘时必须存在的真实包名；显式请求是 ks 原样
    写的名字，安装期按包名或 Provides 解析。两组判据不同，核对分开做。
    """
    members = grp_members(comps_tree(Path(comps)))
    picked: set[str] = set()
    named: set[str] = set()
    for kind, spec in expand_envs(rows, comps):
        if kind != "install":
            continue
        if spec.startswith(GROUP_HEAD):
            picked.update(_grp_names(members, spec))
        elif not spec.startswith(ENV_HEAD):
            named.add(spec)
    return picked, named


def need_pkgs(rows: list[tuple[str, str]], comps: Path) -> set[str]:
    """安装事务请求的包名：所选组的 mandatory/default 成员与显式包名。"""
    picked, named = need_split(rows, comps)
    return picked | named


def _repomd(pkgdir: Path) -> ET.Element:
    repomd = pkgdir / "repodata" / "repomd.xml"
    try:
        return ET.parse(repomd).getroot()
    except OSError as err:
        raise ValueError(f"仓库索引读取失败: {err}") from err
    except ET.ParseError as err:
        raise ValueError(f"仓库索引解析失败: {err}") from err


def _meta_read(pkgdir: Path, kind: str, data: ET.Element) -> bytes:
    loc = _kids(data, "location")
    href = loc[0].get("href") if loc else None
    if not href:
        raise ValueError(f"仓库 {kind} 元数据缺少 location")
    try:
        raw = (pkgdir / href).read_bytes()
    except OSError as err:
        raise ValueError(f"仓库 {kind} 元数据读取失败: {err}") from err
    return gzip.decompress(raw) if raw[:2] == GZIP_MAGIC else raw


def meta_of(pkgdir: Path, kind: str) -> bytes:
    for data in _desc(_repomd(pkgdir), "data"):
        if data.get("type") == kind:
            return _meta_read(pkgdir, kind, data)
    raise ValueError(f"仓库索引缺少 {kind} 元数据")


def group_meta(pkgdir: Path) -> bytes:
    return meta_of(Path(pkgdir), "group")


def _prov_names(fmt: ET.Element) -> list[str]:
    return [entry.get("name") for cap in _kids(fmt, "provides")
            for entry in _kids(cap, "entry") if entry.get("name")]


def pkg_caps(pkgdir: Path) -> tuple[set[str], set[str]]:
    """载荷仓库的包名与 Provides 名。

    安装期 anaconda 对显式请求按「包名或 Provides」解析：glibc-langpack-ja
    由 glibc-all-langpacks 提供（该包的 Provides 逐条来自语言清单），只比
    包名会把可安装的载荷判成缺件。
    """
    try:
        root = ET.fromstring(meta_of(Path(pkgdir), "primary"))
    except ET.ParseError as err:
        raise ValueError(f"仓库 primary 元数据解析失败: {err}") from err
    names: set[str] = set()
    provs: set[str] = set()
    for node in _desc(root, "package"):
        names.add(_text(node, "name"))
        for fmt in _kids(node, "format"):
            provs.update(_prov_names(fmt))
    return names - {""}, provs


def res_repo(ks: Path, pkgdir: Path, comps: Path) -> None:
    """载荷核对：组内成员按真实包名判定，显式请求按包名或 Provides 判定。

    组内成员是 comps 里写死的包名，缺一个整组不落盘；显式请求是 ks 原样
    写的名字，安装期按包名或 Provides 解析。两条判据与收割段 cl_miss 保持
    一致，同一条请求不该在收割与核对之间得到不同结论。
    """
    members, specs = need_split(pkgs(Path(ks).read_text(encoding="utf-8")),
                                comps)
    names, provs = pkg_caps(Path(pkgdir))
    miss = sorted((members - names) | (specs - names - provs))
    if miss:
        raise ValueError("载荷缺少安装成员: " + " ".join(miss))
    print(f"comps\t{len(members | specs)}")


def _env_groups(env: str, envs: dict[str, list[str]],
                groups: dict[str, list[str]]) -> None:
    if env not in envs:
        raise ValueError(f"仓库 comps 缺少环境: {env}")
    for gid in envs[env]:
        if gid not in groups:
            raise ValueError(f"环境 {env} 引用的组缺失: {gid}")


def verify_repo(pkgdir: Path, env: str) -> None:
    try:
        root = ET.fromstring(group_meta(Path(pkgdir)))
    except ET.ParseError as err:
        raise ValueError(f"仓库 comps 解析失败: {err}") from err
    envs, groups = comps_ids(root)
    _env_groups(env, envs, groups)
    print(f"env\t{env}")
    for gid in sorted(groups):
        print(f"group\t{gid}")


def emit_repos(text: str, skip_file: bool) -> None:
    rows = repos(text)
    if skip_file:
        rows = [row for row in rows if not row[1].startswith("file:")]
    for name, base, cost in rows:
        print(f"{name}\t{base}\t{cost}")


def emit_pkgs(text: str, comps: Path | None) -> None:
    rows = pkgs(text)
    if comps is not None:
        rows = expand_envs(rows, comps)
    elif env_ids(rows):
        raise ValueError("配方含环境组，需 --comps 展开")
    for kind, spec in rows:
        print(f"{kind}\t{spec}")


def emit_envs(text: str) -> None:
    for eid in env_ids(pkgs(text)):
        print(eid)


def emit_needs(text: str, comps: Path) -> None:
    picked, named = need_split(pkgs(text), comps)
    for name in sorted(picked | named):
        print(name)


def parse(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        prog="ks_spec.py", description="提取安装配方规格")
    sub = ap.add_subparsers(dest="cmd", required=True)
    rep = sub.add_parser("repos")
    rep.add_argument("--skip-file", action="store_true")
    rep.add_argument("file", type=Path)
    pkg = sub.add_parser("pkgs")
    pkg.add_argument("--comps", type=Path)
    pkg.add_argument("file", type=Path)
    env = sub.add_parser("envs")
    env.add_argument("file", type=Path)
    ins = sub.add_parser("install")
    ins.add_argument("--arch", default="x86_64",
                     choices=["x86_64", "aarch64"])
    ins.add_argument("file", type=Path)
    nds = sub.add_parser("needs")
    nds.add_argument("--comps", required=True, type=Path)
    nds.add_argument("file", type=Path)
    ver = sub.add_parser("verify")
    ver.add_argument("--env", required=True)
    ver.add_argument("dir", type=Path)
    res = sub.add_parser("resolve")
    res.add_argument("--comps", required=True, type=Path)
    res.add_argument("file", type=Path)
    res.add_argument("dir", type=Path)
    return ap.parse_args(argv)


def _emit(args: argparse.Namespace, text: str) -> None:
    if args.cmd == "repos":
        emit_repos(text, args.skip_file)
    elif args.cmd == "envs":
        emit_envs(text)
    elif args.cmd == "install":
        sys.stdout.write(project(text, args.arch))
    elif args.cmd == "needs":
        emit_needs(text, args.comps)
    else:
        emit_pkgs(text, args.comps)


def main(argv: list[str]) -> int:
    args = parse(argv)
    try:
        if args.cmd == "verify":
            verify_repo(args.dir, args.env)
            return 0
        if args.cmd == "resolve":
            res_repo(args.file, args.dir, args.comps)
            return 0
        text = args.file.read_text(encoding="utf-8")
        _emit(args, text)
    except (OSError, ValueError) as err:
        print(f"ks_spec: {err}", file=sys.stderr)
        return EINVAL
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
