#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later OR Apache-2.0
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
"""lockfile 校验器共用的输出与 comps 闭包遍历辅助。"""


def say(msg):
    print(msg)


def bad(out, code, msg):
    out.append("%s: %s" % (code, msg))


def chk(cond, out, code, msg):
    """条件成立时记一条失败。"""
    if cond:
        bad(out, code, msg)


def walk_closure(groups, ids, reqs):
    """从环境默认组出发遍历依赖组，收集必装包名。"""
    seen, want, stack = set(), set(), list(ids)
    while stack:
        gid = stack.pop()
        if gid in seen or gid not in groups:
            continue
        seen.add(gid)
        want.update(reqs(groups[gid]))
        stack.extend(g.text for g in groups[gid].iter("groupid"))
    return want
