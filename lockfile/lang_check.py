#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later OR Apache-2.0
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# distro/lockfile/lang_check.py — 语言政策一致性校验器
#
# 判定逻辑只此一份；ci/gates/lang-lock.sh 只做参数校验与调用。
#
#   verify --root DIR [--allow-pending]
#
# 退出码: 0 通过；1 校验失败；3 未就绪（尚无已落地 Rust 组件）。
# ===========================================================================
"""Validate distro/lockfile/lang-policy.yaml against the tree."""

import argparse
import re
import sys
from itertools import chain
from pathlib import Path

import yaml

POLICY = "distro/lockfile/lang-policy.yaml"
BUILD_DEPS = "ci/container/build-packages.txt"
SEMVER = re.compile(r"^\d+\.\d+\.\d+$")
CODE_SUFFIX = {".c", ".cc", ".cpp", ".cxx", ".h", ".hpp"}
FORBID = ("#if 0", "TODO: remove after switch")
EXC_KEYS = ("path", "language", "reason", "owner", "expires")
WS_HEAD = re.compile(r"^\[workspace\]", re.M)
WS_MEMBERS = re.compile(r"^members\s*=\s*\[([^\]]*)\]", re.M)
QUOTED = re.compile(r'"([^"]+)"')


TOP_CHECKS = (
    (lambda d: d.get("schema") == 1, "schema 必须为 1"),
    (lambda d: (d.get("policy") or {}).get("default") == "rust",
     "policy.default 必须为 rust"),
    (lambda d: (d.get("policy") or {}).get("kernel_rust") == "disabled",
     "policy.kernel_rust 必须为 disabled"),
    (lambda d: (d.get("policy") or {}).get("boundary") == "process",
     "policy.boundary 必须为 process"),
    (lambda d: SEMVER.match(str((d.get("policy") or {}).get(
        "toolchain", ""))), "policy.toolchain 必须是 x.y.z"),
    (lambda d: (d.get("policy") or {}).get("pinning"),
     "policy.pinning 不得为空"),
)


def bad(errs, msg):
    errs.append(msg)


def _chk(cond, errs, msg):
    """条件成立时记一条失败。"""
    if cond:
        bad(errs, msg)


_PIN_REL = lambda comp: comp.get("workspace") or comp.get("path", "")
_WS_BAD = lambda root, ws: bool(ws) and not (
    root / str(ws) / "Cargo.toml").is_file()
_C_SRC = lambda f, root: f.is_file() and f.suffix in CODE_SUFFIX
_LEGACY_TYPE = lambda p: p.is_file() and p.suffix not in CODE_SUFFIX
_DEPS_BAD = lambda present, root: bool(present) and not has_rust_deps(root)
_MEM_TEXT = lambda m: QUOTED.findall(m.group(1)) if m else []


def _items(doc, key):
    """取台账里的列表字段；缺省或 null 都当空表。"""
    return doc.get(key) or []


def check_top(doc, errs):
    for ok, msg in filter(lambda r: not r[0](doc), TOP_CHECKS):
        bad(errs, msg)


def pin_dir(root, comp):
    """锁与工具链的钉住处：workspace 成员随根，独立组件在自己的 path。"""
    return root / str(_PIN_REL(comp))


def _comp_id(comp, errs, seen):
    """取组件 id 并登记；缺失或重复各记一条失败。"""
    cid = str(comp.get("id", ""))
    _chk(not cid, errs, "component 缺少 id")
    _chk(cid in seen, errs, f"component id 重复: {cid}")
    seen.add(cid)
    return cid


def _comp_present(cargo, root, path, comp, errs, cid):
    """present 组件的钉版与源码检查；缺 Cargo.toml 时不计入 present。"""
    _chk(not cargo, errs, f"{cid}: present 但缺少 Cargo.toml")
    if not cargo:
        return False
    check_pin(root, comp, errs, cid)
    check_src(path, root, errs, cid)
    return True


COMP_DONE = {
    "planned": lambda cargo, root, path, comp, errs, cid: check_planned(
        cargo, errs, cid),
    "present": _comp_present,
}


def check_comp(root, comp, errs, seen):
    cid = _comp_id(comp, errs, seen)
    check_meta(comp, errs, cid)
    status = comp.get("status")
    _chk(status not in ("planned", "present"), errs,
         f"{cid}: status 非法: {status}")
    fn = COMP_DONE.get(status)
    path = root / str(comp.get("path", ""))
    cargo = (path / "Cargo.toml").is_file()
    return fn(cargo, root, path, comp, errs, cid) if fn else False


def check_meta(comp, errs, cid):
    _chk(comp.get("language") != "rust", errs,
         f"{cid}: 自有组件 language 必须为 rust")
    _chk(comp.get("layer") not in {"L0", "L1", "L2", "L3", "L4"}, errs,
         f"{cid}: layer 非法")


def check_planned(cargo, errs, cid):
    """planned 组件不得提前出现 Cargo.toml；返回 False 表示不计入 present。"""
    _chk(cargo, errs, f"{cid}: 已出现 Cargo.toml，status 必须改为 present")
    return False


def check_pin(root, comp, errs, cid):
    """present 组件必须钉住锁与工具链；workspace 成员的钉件在 workspace 根。"""
    ws = comp.get("workspace")
    _chk(_WS_BAD(root, ws), errs, f"{cid}: workspace 不是 Cargo 根: {ws}")
    for name in ("Cargo.lock", "rust-toolchain.toml"):
        _chk(not (pin_dir(root, comp) / name).is_file(), errs,
             f"{cid}: present 但缺少 {name}")


def check_src(path, root, errs, cid):
    for f in filter(lambda p: _C_SRC(p, root), path.rglob("*")):
        bad(errs, f"{cid}: Rust 组件内出现 C 源文件 {f.relative_to(root)}")


def check_tool(root, comp, want, errs):
    path = pin_dir(root, comp) / "rust-toolchain.toml"
    if not path.is_file():
        return
    text = path.read_text(encoding="utf-8", errors="replace")
    _chk(want not in text, errs,
         f"{comp.get('id')}: rust-toolchain 未钉 {want}")


def check_upstream(root, item, errs):
    _chk(not (root / str(item.get("path", ""))).exists(), errs,
         f"upstream_language 路径不存在: {item.get('path')}")
    _chk(item.get("language") not in {"c", "cpp", "shell"}, errs,
         f"upstream_language 语言非法: {item.get('language')}")


def check_legacy(root, item, errs):
    p = root / str(item.get("path", ""))
    _chk(not p.is_file(), errs, f"legacy 文件不存在: {item.get('path')}")
    _chk(_LEGACY_TYPE(p), errs, f"legacy 不是 C 源文件: {item.get('path')}")
    _chk(not SEMVER.match(str(item.get("review_by", ""))), errs,
         f"legacy 缺少 review_by: {item.get('path')}")


def check_exc(item, errs):
    for key in EXC_KEYS:
        _chk(not item.get(key), errs,
             f"exception 缺少 {key}: {item.get('path', '?')}")
    _chk(not SEMVER.match(str(item.get("expires", ""))), errs,
         f"exception expires 非法: {item.get('path', '?')}")


def has_rust_deps(root):
    f = root / BUILD_DEPS
    if not f.is_file():
        return False
    text = f.read_text(encoding="utf-8", errors="replace").lower()
    return "rust" in text and "cargo" in text


def check_comps(root, doc, errs):
    """逐个组件判定，返回 present 计数；工具链钉版只对已落地组件查。"""
    seen = set()
    present = 0
    for comp in _items(doc, "components"):
        if not check_comp(root, comp, errs, seen):
            continue
        present += 1
        check_tool(root, comp, str(doc["policy"]["toolchain"]), errs)
    return present


def ws_roots(root):
    """树内声明了 [workspace] 的 Cargo 根；vendor 与构建产物不算。"""
    files = filter(lambda f: not ({"vendor", "target"} & set(f.parts)),
                   root.rglob("Cargo.toml"))
    hits = filter(lambda f: WS_HEAD.search(
        f.read_text(encoding="utf-8", errors="replace")), files)
    return sorted(map(lambda f: f.parent, hits))


def _is_cargo(d):
    """目录是否是一个 Cargo 包根。"""
    return (d / "Cargo.toml").is_file()


def ws_members(ws):
    """按 members 的 glob 展开出真实成员目录（缺 Cargo.toml 的目录不算）。"""
    text = (ws / "Cargo.toml").read_text(encoding="utf-8", errors="replace")
    out = []
    for pat in _MEM_TEXT(WS_MEMBERS.search(text)):
        out.extend(filter(_is_cargo, sorted(ws.glob(pat))))
    return out


def check_cover(root, doc, errs):
    """工作区成员必须逐个登记。

    漏登记不会让已登记组件失去约束，却会让漏掉的那个 crate 游离在政策之外：
    它既不查钉版、也不查源码语言，等于政策对它不存在。成员清单从工作区根
    展开，不依赖政策本身，否则「政策缺一条就少查一条」会自证通过。
    """
    declared = {str(c.get("path", "")).rstrip("/")
                for c in _items(doc, "components")}
    members = chain.from_iterable(map(ws_members, ws_roots(root)))
    for d in members:
        rel = d.relative_to(root).as_posix()
        _chk(rel not in declared, errs, f"workspace 成员未登记: {rel}")


_EXC_WRAP = lambda root, item, errs: check_exc(item, errs)
LIST_CHECKS = (
    ("upstream_language", check_upstream),
    ("legacy", check_legacy),
    ("exceptions", _EXC_WRAP),
)


def check_lists(root, doc, errs):
    for key, fn in LIST_CHECKS:
        for item in _items(doc, key):
            fn(root, item, errs)


def report(errs, doc, present, allow_pending):
    for e in errs:
        print(f"FAIL {e}")
    comps = _items(doc, "components")
    print(f"note: present={present} planned={len(comps) - present} "
          f"legacy={len(_items(doc, 'legacy'))}")
    if errs:
        return 1
    if present:
        return 0
    return {False: 3, True: 0}[bool(allow_pending)]


def verify(root, allow_pending):
    errs = []
    doc = yaml.safe_load((root / POLICY).read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        print("FAIL 政策文件不是映射")
        return 1
    check_top(doc, errs)
    present = check_comps(root, doc, errs)
    check_cover(root, doc, errs)
    check_lists(root, doc, errs)
    _chk(_DEPS_BAD(present, root), errs,
         f"{BUILD_DEPS} 缺少 rust/cargo，无法构建已落地组件")
    return report(errs, doc, present, allow_pending)


def main():
    ap = argparse.ArgumentParser(prog="lang_check.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("verify")
    v.add_argument("--root", required=True)
    v.add_argument("--allow-pending", action="store_true")
    args = ap.parse_args()
    root = Path(args.root).resolve()
    if not (root / POLICY).is_file():
        print(f"FAIL 缺少 {POLICY}")
        return 5
    return verify(root, args.allow_pending)


if __name__ == "__main__":
    sys.exit(main())
