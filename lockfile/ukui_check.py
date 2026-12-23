#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later OR Apache-2.0
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# ukui_check.py — UKUI 组件台账与消费侧的离线校验
#
# 只依赖标准库，不联网。台账是 UKUI 包名与 NVRA 的唯一事实源：基底五段
# repodata 中 UKUI 组件只存在于 EPOL/main，且没有 ukui-shell；元包 ukui 与
# ukui-desktop-environment 有，但本版不用。因此桌面闭包只能逐组件声明——
# 本校验器断言台账、comps、冻结输入与内部取证册四者同源，任一环漂移即判红。
# 基底名不写死在本文件：从 lockfile/base.yaml 的 selected 读取，NVRA 的发行
# 标记（oe2403sp3）随之复算，换 SP 时台账与本表不会各自为政。
#
#   verify --root DIR [--docs DIR]
#
# 判据（由 ci/gates/ukui-lock.sh 调用）：
#   1. 台账 schema：基底与 base.yaml 同源、架构、五段、策略与 NVRA 正则，
#      且每个 NVRA 的发行标记属选定基底；
#   2. 核心四件 present，两个元包 available，ukui-shell absent；
#   3. comps 的 UKUI 闭包与台账 present 集合相等，且每个组件只登记一次；
#      闭包集合是 ukui* 命名空间与台账 present 项的并集——认证后端这类
#      组件按上游包名不带 ukui 前缀，只按命名空间过滤会漏判；
#   4. 冻结输入覆盖默认安装集的同一闭包，且只含 present 项；
#   5. 取证册逐字包含全部 present NVRA，并保留 4.24 取舍与复算命令。
#   6. 重建配方（ukui-patches/*/*.spec）与台账同源：Version 相等，
#      Release 必须是「台账 release + .airyN」且不含 % 宏——构建容器不定义
#      dist，%{?dist} 会折叠成更低 EVR，求解器改用上游未打补丁的包；
#      BuildRequires 必须全部列入 ci/container/build-packages.txt，构建容器
#      按 rpmdb 解析依赖，漏列会在装配段才以 Failed build dependencies 暴露。
#   7. 系统补丁配方（system-patches/*/*.spec）无台账条目，但 Release 仍必须
#      写成「数字.基底发行标记.airyN」，且 BuildRequires 同样必须全列入容器
#      工具链清单，防止第三方库重建在上游基底上静默失效。
# ===========================================================================

import argparse
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import lineyaml
from checklib import bad, say, chk as _chk, walk_closure

ARCH = "x86_64"
SEGS = ["OS", "update", "EPOL/main", "EPOL/update/main", "everything"]
ENV = "airymax-workstation"
# 会话可登录的最小集合；缺任一件都进不了桌面。
CORE = ("ukui-kwin", "ukui-panel", "ukui-session-manager",
        "ukui-control-center")
# 基底有、本版刻意不选的元包；回流到闭包即失去逐组件钉版。
UNPICKED = ("ukui", "ukui-desktop-environment")
# 基底全条线不提供的包；一旦回流到闭包，装机求解必然失败。
GONE = ("ukui-shell",)
STATES = ("present", "available", "absent")
NVRA = re.compile(r"^(.+)-0:([^-]+)-([^-]+)\.(x86_64|noarch)$")
RELEASE = re.compile(r"^openEuler-(\d+)\.(\d+)-LTS-SP(\d+)$")
SPEC_TAG = re.compile(r"^(Name|Version|Release):\s*(\S+)\s*$")
SPEC_TAGS = ("Name", "Version", "Release")
BR_TAG = re.compile(r"^\s*BuildRequires\s*:\s*(.+?)\s*$")
BR_FILE = "ci/container/build-packages.txt"


_nvra_ok = lambda hit, name: bool(hit) and hit.group(1) == name
_tag_bad = lambda hit, name, tag, nvra: (
    _nvra_ok(hit, name) and bool(tag) and ".%s." % tag not in nvra)
_ukui_name = lambda name, pres: name.startswith("ukui") or name in pres
_ver_bad = lambda hit, want: bool(hit) and hit.group(2) != want
_hit_ver = lambda hit: hit.group(2) if hit else ""
_req_iter = lambda g: g.iter("packagereq")
_req_name = lambda r: r.text or ""


def parse_ledger(path):
    """解析台账；行式 YAML 子集由 lockfile/lineyaml 统一维护。"""
    return lineyaml.load(path)


def read_base(root):
    """从 base.yaml 取选定基底；缺失或未选中时返回空串。"""
    path = Path(root) / "distro/lockfile/base.yaml"
    return lineyaml.load(path).get("selected", "") if path.is_file() else ""


def release_tag(base):
    """把选定基底归一成 NVRA 里的发行标记，如 oe2403sp3。"""
    hit = RELEASE.match(base)
    return "oe%s%ssp%s" % (hit.group(1), hit.group(2), hit.group(3)) \
        if hit else ""


def _pol_msg(key, want):
    """生成 policy 字段期望值不符的回显文案。"""
    return lambda led, base: "%s=%s 应为 %s" % (
        key, led.get("policy", {}).get(key), want)


SCHEMA_RULES = (
    (lambda led, base: led.get("base") == base,
     lambda led, base: "%s != %s" % (led.get("base"), base), "schema/base"),
    (lambda led, base: led.get("arch") == ARCH,
     lambda led, base: "%s != %s" % (led.get("arch"), ARCH), "schema/arch"),
    (lambda led, base: led.get("segments") == SEGS,
     lambda led, base: "--".join(led.get("segments", [])), "schema/segments"),
    (lambda led, base: led.get("policy", {}).get("route")
     == "base-highest-stable",
     _pol_msg("route", "base-highest-stable"), "schema/policy"),
    (lambda led, base: led.get("policy", {}).get("generation") == "3.1",
     _pol_msg("generation", "3.1"), "schema/policy"),
    (lambda led, base: led.get("policy", {}).get("deferred") == "ukui-4.24",
     _pol_msg("deferred", "ukui-4.24"), "schema/policy"),
)


def check_schema(led, base, out):
    for ok, msg, code in filter(lambda r: not r[0](led, base), SCHEMA_RULES):
        bad(out, code, msg(led, base))


def _pkg_absent(name, rec, out):
    _chk(rec.get("segment") != "五段均无", out, "ledger/segment",
         "%s absent 应标五段均无" % name)


def _pkg_installed(name, rec, base, out):
    nvra = rec.get("nvra", "")
    hit = NVRA.match(nvra)
    _chk(rec.get("segment") not in SEGS, out, "ledger/segment",
         "%s segment=%s" % (name, rec.get("segment")))
    _chk(not _nvra_ok(hit, name), out, "ledger/nvra",
         "%s nvra=%s" % (name, nvra))
    _chk(_tag_bad(hit, name, release_tag(base), nvra), out, "ledger/tag",
         "%s nvra 不属 %s" % (name, base))


PKG_CHECKS = {
    "present": _pkg_installed,
    "available": _pkg_installed,
    "absent": lambda name, rec, base, out: _pkg_absent(name, rec, out),
}


def check_pkg(name, rec, base, out):
    state = rec.get("state", "")
    fn = PKG_CHECKS.get(state)
    if fn is None:
        bad(out, "ledger/state", "%s state=%s" % (name, state))
        return
    fn(name, rec, base, out)


STATE_EXPECT = tuple((where, name, want)
                     for where, names, want in (
                         ("ledger/core", CORE, "present"),
                         ("ledger/available", UNPICKED, "available"),
                         ("ledger/absent", GONE, "absent"))
                     for name in names)


def check_state(seen, out):
    """按三档核对登记状态：核心、刻意不选、基底不提供。"""
    rows = filter(lambda t: seen.get(t[1]) != t[2], STATE_EXPECT)
    for where, name, want in rows:
        bad(out, where, "%s 未登记为 %s" % (name, want))


_DUP_NAME = lambda name, seen: not name or name in seen


def check_items(led, base, out):
    seen = {}
    for rec in led.get("components", []):
        name = rec.get("name", "")
        if _DUP_NAME(name, seen):
            bad(out, "ledger/name", "组件名缺失或重复: %s" % name)
            continue
        seen[name] = rec.get("state", "")
        check_pkg(name, rec, base, out)
    check_state(seen, out)
    return seen


def read_comps(path):
    root = ET.parse(path).getroot()
    return {g.findtext("id"): g for g in root.iter("group")}, root


def _is_default(r):
    """packagereq 是否属于默认安装集。"""
    return r.get("type", "default") in ("mandatory", "default")


def reqs(group):
    """组内默认安装包：mandatory 与 default；optional 不在默认集。"""
    return {r.text for r in filter(_is_default, group.iter("packagereq"))}


def env_ids(root):
    node = next(filter(lambda n: n.findtext("id") == ENV,
                       root.iter("environment")), None)
    ids = node.findall("grouplist/groupid") if node is not None else []
    return [g.text for g in ids]


def closure(groups, ids):
    return walk_closure(groups, ids, reqs)


def ukui_in(groups, pres):
    """{闭包包名: 出现的组数}；可选组也计入，重复声明会让归属不可判定。"""
    out = {}
    for group in groups.values():
        for item in _req_iter(group):
            name = _req_name(item)
            if _ukui_name(name, pres):
                out[name] = out.get(name, 0) + 1
    return out


def _comp_have(have, pres, out):
    for name, num in have.items():
        _chk(name not in pres, out, "comps/phantom",
             "%s 不在台账 present 项" % name)
        _chk(num > 1, out, "comps/dup",
             "%s 在 %d 个组重复声明" % (name, num))


def _comp_missing(have, pres, out):
    for name in pres:
        _chk(name not in have, out, "comps/missing", "%s 未进入任何组" % name)


def _comp_closure(groups, root, pres):
    names = closure(groups, env_ids(root))
    return set(filter(lambda n: _ukui_name(n, pres), names))


def check_comps(groups, root, pres, out):
    have = ukui_in(groups, pres)
    _comp_have(have, pres, out)
    _comp_missing(have, pres, out)
    return _comp_closure(groups, root, pres)


def read_seeds(path):
    names, sect = set(), ""
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        body = line.strip()
        if line[:1].strip():
            sect = body.split(":", 1)[0].strip()
        elif sect == "packages" and body.startswith("- "):
            names.add(body[2:].strip())
    return names


def check_seeds(have, pres, want, out):
    have = set(filter(lambda n: _ukui_name(n, pres), have))
    for name in sorted(have - pres):
        bad(out, "seeds/phantom", "%s 不在台账 present 项" % name)
    for name in sorted(want - have):
        bad(out, "seeds/missing", "%s 属默认安装集却未冻结" % name)


DESKTOP = re.compile(r"^%global\s+ukui_desktop_version\s+(\S+)\s*$", re.M)


def desktop_want(root):
    """发行版声明的桌面版本；缺声明时返回空串。"""
    path = Path(root) / "distro/specs/airymaxos-release.spec"
    hit = DESKTOP.search(path.read_text(encoding="utf-8")) \
        if path.is_file() else None
    return hit.group(1) if hit else ""


def check_desktop(root, led, out):
    """桌面版本只有一份：控制中心台账的 Version 必须等于发行版宏。"""
    want = desktop_want(root)
    if not want:
        bad(out, "desktop/macro", "airymaxos-release.spec 缺少 "
            "ukui_desktop_version")
        return
    comps = led.get("components", [])
    rec = next(filter(lambda c: c.get("name") == "ukui-control-center", comps), {})
    hit = NVRA.match(rec.get("nvra", ""))
    _chk(not hit, out, "desktop/nvra",
         "ukui-control-center nvra=%s" % rec.get("nvra"))
    _chk(_ver_bad(hit, want), out, "desktop/version",
         "台账 %s != 发行版 %s" % (_hit_ver(hit), want))


def read_head(path):
    """配方前置段文本：止于首个 %section，%define/%global 仍属前置段。"""
    text = Path(path).read_text(encoding="utf-8")
    return re.split(r"(?m)^%(?!define\b|global\b)", text, maxsplit=1)[0]


def read_spec(path):
    """配方前置段的 Name/Version/Release；遇到第一个 % 段即停。"""
    text = read_head(path)
    tags = {}
    for hit in filter(None, map(SPEC_TAG.match, text.splitlines())):
        tags.setdefault(hit.group(1), hit.group(2))
    return tuple(map(lambda key: tags.get(key, ""), SPEC_TAGS))


def nvra_parts(nvra):
    """台账 NVRA 的 (version, release)；不合正则时返回空串二元组。"""
    hit = NVRA.match(nvra)
    return (hit.group(2), hit.group(3)) if hit else ("", "")


def _ledger_map(pres):
    return {c.get("name"): nvra_parts(c.get("nvra", "")) for c in pres}


def _rebuild_ver(name, ver, lver, out):
    _chk(ver != lver, out, "ukui/version",
         "%s Version=%s != 台账 %s" % (name, ver, lver))


_REL_BAD = lambda rel, lrel: "%" in rel or not re.fullmatch(
    re.escape(lrel) + r"\.airy\d+", rel)


def _rebuild_rel(name, rel, lrel, out):
    _chk(_REL_BAD(rel, lrel), out, "ukui/release",
         "%s Release=%s 应为 %s.airyN" % (name, rel, lrel))


def _rebuild_one(path, ledger, out):
    name, ver, rel = read_spec(path)
    if name not in ledger:
        bad(out, "ukui/phantom", "%s 不在台账 present 项" % name)
        return
    lver, lrel = ledger[name]
    _rebuild_ver(name, ver, lver, out)
    _rebuild_rel(name, rel, lrel, out)


def read_br(path):
    """配方前置段声明的 BuildRequires 包名集合。"""
    return {hit.group(1).split()[0]
            for hit in map(BR_TAG.match, read_head(path).splitlines()) if hit}


def _manifest_pkgs(root):
    path = Path(root) / BR_FILE
    if not path.is_file():
        return None
    return {line.split("#", 1)[0].strip()
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.split("#", 1)[0].strip()}


def check_rebuild(root, pres, out):
    """重建配方必须与台账同源，Release 不得依赖不存在的 dist 宏。"""
    ledger = _ledger_map(pres)
    patch_dir = Path(root) / "distro/ukui-patches"
    pkgs = _manifest_pkgs(root)
    for path in sorted(patch_dir.glob("*/*.spec")):
        _rebuild_one(path, ledger, out)
        if pkgs is None:
            continue
        name = read_spec(path)[0]
        for pkg in sorted(read_br(path) - pkgs):
            bad(out, "ukui/br", "%s BuildRequires %s 未列入 %s"
                % (name, pkg, BR_FILE))


def _patch_rel(name, rel, tag, out):
    shown = tag or "oeN"
    if "%" in rel or not re.fullmatch(r"\d+\." + re.escape(shown)
                                      + r"\.airy\d+", rel):
        bad(out, "patch/release",
            "%s Release=%s 应为 N.%s.airyN" % (name, rel, shown))


def check_patches(root, out):
    """系统库补丁配方：Release 带基底标记，BR 全在容器工具链清单。"""
    tag = release_tag(read_base(root))
    pkgs = _manifest_pkgs(root)
    patch_dir = Path(root) / "distro/system-patches"
    for path in sorted(patch_dir.glob("*/*.spec")):
        name, _ver, rel = read_spec(path)
        _patch_rel(name, rel, tag, out)
        if pkgs is None:
            continue
        for pkg in sorted(read_br(path) - pkgs):
            bad(out, "patch/br", "%s BuildRequires %s 未列入 %s"
                % (name, pkg, BR_FILE))


def _docs_nvra(pres, text, out):
    for rec in pres:
        nvra = rec.get("nvra", "")
        _chk(nvra not in text, out, "docs/nvra", "%s 未逐字记录" % nvra)


FEAS_MARKS = ("4.24", "ukui-shell", "路线 A", "路线 B", "顺延")


def _docs_feas(text, out):
    for mark in filter(lambda m: m not in text, FEAS_MARKS):
        bad(out, "docs/feas", "可行性册缺少 %s" % mark)


def check_docs(docs, pres, out):
    delta = Path(docs) / "ukui-delta.md"
    feas = Path(docs) / "ukui-424-feasibility.md"
    if not all(map(Path.is_file, (delta, feas))):
        bad(out, "docs/missing", "%s 缺少取证册" % docs)
        return
    text = delta.read_text(encoding="utf-8")
    _docs_nvra(pres, text, out)
    _chk("dnf -q repoquery" not in text, out, "docs/recalc",
         "取证册缺少可复算命令")
    _docs_feas(feas.read_text(encoding="utf-8"), out)


def locate(root):
    """台账路径与选定基底；任一缺失返回 (None, None) 并写明原因。"""
    path = root / "distro/lockfile/ukui-components.yaml"
    if not path.is_file():
        sys.stderr.write("ledger/missing: %s\n" % path)
        return None, None
    base = read_base(root)
    if not base:
        sys.stderr.write("schema/base-missing: %s\n"
                         % (root / "distro/lockfile/base.yaml"))
        return None, None
    return path, base


def present_of(led):
    """台账中 state=present 的记录，顺序即台账顺序。"""
    comps = led.get("components", [])
    return list(filter(lambda c: c.get("state") == "present", comps))


def survey(root, path, base, out):
    """除取证册外的全部静态判据；comps 不可读时返回 None。"""
    led = parse_ledger(path)
    check_schema(led, base, out)
    check_items(led, base, out)
    check_desktop(root, led, out)
    pres = present_of(led)
    check_rebuild(root, pres, out)
    check_patches(root, out)
    names = set(map(lambda c: c.get("name"), pres))
    try:
        groups, xroot = read_comps(
            root / "distro/comps/airymaxos-comps.xml")
    except (OSError, ET.ParseError) as err:
        sys.stderr.write("comps/unreadable: %s\n" % err)
        return None
    want = check_comps(groups, xroot, names, out)
    check_seeds(read_seeds(root / "distro/lockfile/rpms.in.yaml"),
                names, want, out)
    return led, want


def main():
    ap = argparse.ArgumentParser(description="UKUI 组件台账离线校验")
    sub = ap.add_subparsers(dest="cmd", required=True)
    ver = sub.add_parser("verify")
    ver.add_argument("--root", required=True)
    ver.add_argument("--docs", default="", help="内部取证册目录（可选）")
    args = ap.parse_args()

    root = Path(args.root)
    path, base = locate(root)
    if path is None:
        return 1
    out = []
    got = survey(root, path, base, out)
    if got is None:
        return 1
    led, want = got
    if args.docs:
        check_docs(args.docs, present_of(led), out)
    return _emit_out(out, len(present_of(led)), len(want))


def _emit_out(out, total, defaults):
    for line in out:
        sys.stderr.write("%s\n" % line)
    if out:
        sys.stderr.write("ukui-lock: %d 项失败\n" % len(out))
        return 1
    say("台账 %d 组件，默认安装集 %d 项与冻结输入同源"
        % (total, defaults))
    return 0


if __name__ == "__main__":
    sys.exit(main())
