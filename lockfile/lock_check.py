#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later OR Apache-2.0
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# lock_check.py — rpm lockfile 的离线校验与冻结点差异摘要
#
# 只依赖 Python 标准库，不联网，可在 L0 静态门禁内执行。两个子命令：
#
#   verify  断言 lockfile 覆盖 comps 中指定 environment 的闭包必装包
#           （mandatory 与 default），防止 kickstart 装得上、冻结集却漏包
#   diff    比较两份 lockfile，输出 新增 / 升级 / 移除 三段摘要
#
# lockfile 结构由 rpm-lockfile-prototype 生成（Hermeto 兼容）：
#   arches 段以 `- arch: <名>` 起头，其 packages 列表项为 `- url: ...`
#   后跟 name/evr/sourcerpm 等字段；source 与 module_metadata 段同形但
#   不属于安装集，解析时按段名截断。
# ===========================================================================

import argparse
import re
import sys
import xml.etree.ElementTree as ET
from itertools import chain
from pathlib import Path

from checklib import walk_closure

ARCH_HEAD = re.compile(r"(?m)^- arch: ")
SECT_END = re.compile(r"(?m)^  (?:source|module_metadata):$")
PKG_HEAD = re.compile(r"(?m)^  - url: ")


def _field(block, key):
    hit = re.search(r"(?m)^    %s: (\S+?)\s*$" % key, block)
    return hit.group(1) if hit else ""


_PKG_PAIR = lambda b: (_field(b, "name"), _field(b, "evr"))
_PKG_ENTRY = lambda kv: (kv[0], _pkg_map(kv[1]))
_FLAT_ONE = lambda kv: [("%s:%s" % (kv[0], n), e)
                        for n, e in kv[1].items()]
_GID_PAIR = lambda g: (g.findtext("id"), g)
_TEXT_OF = lambda g: g.text
_REQ_OK = lambda r: r.get("type", "default") in ("mandatory", "default")


def _pkg_map(body):
    return dict(map(_PKG_PAIR, PKG_HEAD.split(body)[1:]))


def _arch_bodies(text):
    bodies = {}
    for chunk in ARCH_HEAD.split(text)[1:]:
        name, _, rest = chunk.partition("\n")
        bodies[name.strip()] = SECT_END.split(rest)[0]
    return bodies


def packages(path):
    """返回 {arch: {包名: EVR}}，仅含安装集。"""
    bodies = _arch_bodies(Path(path).read_text(encoding="utf-8")).items()
    return dict(map(_PKG_ENTRY, bodies))


def _flat(path):
    return dict(chain.from_iterable(map(
        _FLAT_ONE, packages(path).items())))


def _group_map(comps):
    return dict(map(_GID_PAIR, ET.parse(comps).iter("group")))


def _env_groups(comps, env):
    """环境默认组；optionlist 是可选组，默认安装集不含。"""
    node = next(filter(lambda n: n.findtext("id") == env,
                       ET.parse(comps).iter("environment")), None)
    if node is None:
        raise SystemExit("environment 未定义: %s" % env)
    ids = node.findall("grouplist/groupid")
    return list(map(_TEXT_OF, ids))


def _reqs(group):
    """组内必装包：mandatory 与 default；optional 不在默认安装集。"""
    reqs = filter(_REQ_OK, group.iter("packagereq"))
    return set(map(_TEXT_OF, reqs))


def verify(comps, lock, env, local="airymaxos"):
    want = walk_closure(_group_map(comps), _env_groups(comps, env), _reqs)
    have = set(chain.from_iterable(packages(lock).values()))
    ours = set(filter(lambda n: n.startswith(local), want - have))
    missing = sorted(want - have - ours)
    if missing:
        sys.stderr.write("lockfile 缺少 comps 必装包: %s\n" % " ".join(missing))
        return 1
    print("lockfile 覆盖 %d 个上游必装包（environment=%s；本项目包 %d 项由 "
          "assumeProvides 承担）" % (len(want) - len(ours), env, len(ours)))
    return 0


def diff(old, new):
    before, after = _flat(old), _flat(new)
    both = set(before) & set(after)
    rows = (("新增", sorted(set(after) - set(before))),
            ("升级", sorted(filter(lambda n: before[n] != after[n], both))),
            ("移除", sorted(set(before) - set(after))))
    for tag, names in rows:
        print("%s %d" % (tag, len(names)))
        for name in names:
            print("  %s %s -> %s" % (name, before.get(name, "-"),
                                     after.get(name, "-")))
    return 0


def main():
    ap = argparse.ArgumentParser(description="rpm lockfile 离线校验")
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("verify")
    v.add_argument("--comps", required=True)
    v.add_argument("--lock", required=True)
    v.add_argument("--environment", required=True)
    v.add_argument("--local-prefix", default="airymaxos",
                   help="本项目自建包名前缀，不要求出现在上游冻结集")
    d = sub.add_parser("diff")
    d.add_argument("--old", required=True)
    d.add_argument("--new", required=True)
    args = ap.parse_args()
    if args.cmd == "verify":
        return verify(args.comps, args.lock, args.environment,
                      args.local_prefix)
    return diff(args.old, args.new)


if __name__ == "__main__":
    sys.exit(main())
