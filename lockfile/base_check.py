#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later OR Apache-2.0
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# base_check.py — openEuler 基底选型与消费面的离线校验
#
# 只依赖标准库，不联网。base.yaml 是基底选型的唯一事实源；本校验器先按
# 规则复算选型（只取大 SP、EOL 覆盖收口日、合格候选里 GA 最晚、内核仍在
# 6.6 线），再断言仓库地址、冻结输入、安装配方、构建宏与台账都指向同一个
# SP——任一处落伍都会让装机闭包与冻结集分叉，而 dnf 只会在装机现场报
# 「找不到仓库」。
#
#   verify --root DIR
#
# 判据（由 ci/gates/base-eol.sh 调用）：
#   1. schema：日期可解析，policy 为只取大 SP 且 eol-covers 等于 deadline；
#   2. 候选表逐项可解析，内核线与选定值一致；
#   3. 选定项是大 SP、EOL 覆盖 deadline，且是合格候选里 GA 最晚的一个；
#   4. repo 五段、mirrors、冻结输入、kickstart、%oe_base 与 UKUI 台账不含
#      第二个基底串，非注释行不出现 $releasever。
# ===========================================================================

import argparse
import datetime
import re
import sys
from pathlib import Path

import lineyaml
from checklib import bad, say, chk as _chk

SP = re.compile(r"^openEuler-(\d+)\.(\d+)-LTS-SP(\d+)$")
TOKEN = re.compile(r"openEuler[- ](\d+\.\d+)[- ]LTS[- ]SP(\d+)")
KINDS = ("large", "small")
SECS = ("base", "updates", "epol", "epol-updates", "everything")
HOSTS = ("repo.openeuler.org", "mirrors.tuna.tsinghua.edu.cn",
         "mirrors.huaweicloud.com")
FIRST = "https://repo.openeuler.org/"
KERNEL = "6.6"
ARCH = "x86_64"


def day(text):
    """解析 YYYY-MM-DD；不可解析返回 None。"""
    try:
        return datetime.date.fromisoformat(text)
    except (TypeError, ValueError):
        return None


SCHEMA_RULES = (
    (lambda dat: day(dat.get("deadline", "")) is not None,
     "schema/deadline", lambda dat: dat.get("deadline", "")),
    (lambda dat: SP.match(dat.get("selected", "")) is not None,
     "schema/selected", lambda dat: dat.get("selected", "")),
    (lambda dat: dat.get("arch", "") == ARCH,
     "schema/arch", lambda dat: dat.get("arch", "")),
    (lambda dat: dat.get("kernel_line", "") == KERNEL,
     "schema/kernel", lambda dat: dat.get("kernel_line", "")),
    (lambda dat: dat.get("policy", {}).get("kind") == "large-sp-only",
     "schema/policy",
     lambda dat: "kind=%s" % dat.get("policy", {}).get("kind", "")),
    (lambda dat: day(dat.get("policy", {}).get("eol-covers", ""))
     == day(dat.get("deadline", "")),
     "schema/policy",
     lambda dat: "eol-covers=%s != deadline"
     % dat.get("policy", {}).get("eol-covers", "")),
)
CAND_FIELDS = (
    ("kind", lambda v, line: v in KINDS, "cands/kind"),
    ("ga", lambda v, line: day(v) is not None, "cands/date"),
    ("eol", lambda v, line: day(v) is not None, "cands/date"),
    ("kernel", lambda v, line: v == line, "cands/kernel"),
)


def check_schema(dat, out):
    """校验台账骨架，返回选定的基底名。"""
    for ok, code, msg in filter(lambda r: not r[0](dat), SCHEMA_RULES):
        bad(out, code, msg(dat))
    return dat.get("selected", "")


_FRESH = lambda name, seen: SP.match(name) and name not in seen


def _cand_ok(rec, seen):
    name = rec.get("name", "")
    if not _FRESH(name, seen):
        return None
    seen.add(name)
    return name


def _cand_row(rec, name, line, out):
    rows = filter(lambda f: not f[1](rec.get(f[0], ""), line), CAND_FIELDS)
    for key, ok, code in rows:
        bad(out, code, "%s %s=%s" % (name, key, rec.get(key, "")))


def check_cands(dat, out):
    """校验候选表，返回 {名称: 记录}。"""
    cands, seen, line = {}, set(), dat.get("kernel_line", "")
    for rec in dat.get("candidates", []):
        name = _cand_ok(rec, seen)
        if name is None:
            bad(out, "cands/name", rec.get("name", ""))
            continue
        _cand_row(rec, name, line, out)
        cands[name] = rec
    return cands


def pick_day(text):
    """日期原文；缺失或不可解析按最小日期算，必然落在任何合格线之外。"""
    return day(text) or datetime.date.min


def pick_ok(rec, dl):
    """合格候选：大 SP，且 EOL 严格越过收口日。"""
    return rec.get("kind") == "large" and pick_day(rec.get("eol", "")) > dl


def pick_newest(cands, dl):
    """合格候选里 GA 最晚的名字；一个合格候选都没有时为空串。"""
    good = filter(lambda item: pick_ok(item[1], dl), cands.items())
    return max(good, key=lambda item: pick_day(item[1].get("ga", "")),
               default=("", None))[0]


def pick_own(sel, rec, dl, raw, out):
    """选定项自身的判据：大 SP、EOL 覆盖收口日；raw 只用于回显原文。"""
    _chk(rec.get("kind") != "large", out, "base/small-sp",
         "%s 是小 SP" % sel)
    _chk(pick_day(rec.get("eol", "")) <= dl, out, "base/eol",
         "%s EOL %s 不覆盖 %s" % (sel, rec.get("eol", ""), raw))


_OLDER = lambda newest, sel: bool(newest) and newest != sel


def check_pick(sel, cands, deadline, out):
    """复算选型：大 SP、覆盖收口日、合格候选里 GA 最晚。"""
    rec = cands.get(sel)
    if rec is None:
        bad(out, "base/unknown", "%s 不在候选表" % sel)
        return
    dl = pick_day(deadline)
    pick_own(sel, rec, dl, deadline, out)
    newest = pick_newest(cands, dl)
    _chk(_OLDER(newest, sel), out, "base/not-newest",
         "%s 不是合格候选里 GA 最晚的 %s" % (sel, newest))


def read_lines(path, out):
    """读取文本行；缺失或不可读时记一条失败并返回 None。"""
    try:
        return Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        bad(out, "file/missing", str(path))
        return None


_LIVE_LINE = lambda ln: ln.lstrip()[:1] not in ("#", "")


def live(lines):
    """去掉空行与整行注释。"""
    return list(filter(_LIVE_LINE, lines))


def repo_secs(txt):
    """仓库段名，按出现顺序。"""
    return list(map(lambda ln: ln.strip()[1:-1],
                    filter(lambda ln: ln.startswith("["), txt)))


def repo_urls(txt):
    """每行 baseurl 的右值，一行可能含多个地址。"""
    return list(map(lambda ln: ln.split("=", 1)[1],
                    filter(lambda ln: ln.startswith("baseurl="), txt)))


def _url_checks(base, url, out):
    _chk("/%s/" % base not in url, out, "repo/baseurl", url)
    _chk(not any(map(url.__contains__, HOSTS)), out, "repo/host", url)


def _host_checks(row, out):
    for host in filter(lambda h: h not in row, HOSTS):
        bad(out, "repo/host", "%s 缺 %s" % (row.split()[0], host))


def repo_row(base, row, out):
    """核对一行 baseurl：每段地址指向同一基底，且三家镜像都得在。"""
    for url in row.split():
        _url_checks(base, url, out)
    _host_checks(row, out)


REPO_SECS = ["airymaxos-" + s for s in SECS]


def _repo_head(txt, out):
    secs = repo_secs(txt)
    if secs != REPO_SECS:
        bad(out, "repo/section", ",".join(secs))
    urls = repo_urls(txt)
    if len(urls) != len(SECS):
        bad(out, "repo/count", "%d != %d" % (len(urls), len(SECS)))
    return urls


def check_repo(path, base, out):
    lines = read_lines(path, out)
    if lines is None:
        return
    txt = live(lines)
    for row in _repo_head(txt, out):
        repo_row(base, row, out)
    _chk("$releasever" in "\n".join(txt), out, "repo/releasever",
         "baseurl 不得使用 $releasever")


def _mirror_rows(roots, base, out):
    for root in filter(lambda r: not r.endswith("/" + base), roots):
        bad(out, "mirrors/root", root)


_FIRST_ROOT = lambda roots: roots[0] if roots else ""


def check_mirrors(path, base, out):
    lines = read_lines(path, out)
    if lines is None:
        return
    roots = list(map(str.strip, live(lines)))
    _mirror_rows(roots, base, out)
    _chk(roots[:1] not in ([], [FIRST + base]), out, "mirrors/first",
         _FIRST_ROOT(roots))


_HAS_BASEURL = lambda ln: "baseurl:" in ln


def check_seeds(path, base, out):
    lines = read_lines(path, out)
    if lines is None:
        return
    urls = [ln.split("baseurl:", 1)[1].strip()
            for ln in filter(_HAS_BASEURL, live(lines))]
    _chk(len(urls) != len(SECS), out, "seeds/count",
         "%d != %d" % (len(urls), len(SECS)))
    for url in filter(lambda u: "/%s/" % base not in u, urls):
        bad(out, "seeds/baseurl", url)


def _base_text(got):
    """把抽到的基底名列表拼成回显文本；空表回显 missing。"""
    return ",".join(got) or "missing"


def token_problems(lines, base, out):
    """%changelog 之前的每个底座版本标记都必须指向选定基底。"""
    text = ("\n" + "\n".join(lines)).split("\n%changelog", 1)[0]
    hits = filter(lambda hit: "openEuler-%s-LTS-SP%s" % hit.group(1, 2)
                  != base, TOKEN.finditer(text))
    for hit in hits:
        bad(out, "spec/token", hit.group(0))


_OE_BASE = lambda ln: ln.startswith("%global oe_base ")


def check_spec(path, base, out):
    lines = read_lines(path, out)
    if lines is None:
        return
    got = [ln.split()[2] for ln in filter(_OE_BASE, lines)]
    _chk(got != [base], out, "spec/base", _base_text(got))
    token_problems(lines, base, out)


_BASE_LINE = lambda ln: ln.startswith("base:")


def check_ukui(path, base, out):
    lines = read_lines(path, out)
    if lines is None:
        return
    got = [ln.split(":", 1)[1].strip()
           for ln in filter(_BASE_LINE, live(lines))]
    _chk(got != [base], out, "ukui/base", _base_text(got))


_KS_BAD = lambda ln, base: (
    "repo.openeuler.org/openEuler-" in ln and "/%s/" % base not in ln)


def _ks_row(ln, base, out):
    _chk(_KS_BAD(ln, base), out, "ks/base", ln.strip())


def _line_scan(paths, out, fn):
    """逐个文件读取有效行并交给回调；读不到的文件已记失败，跳过。"""
    for path in paths:
        for ln in live(read_lines(path, out) or []):
            fn(path, ln)


def check_ks(paths, base, out):
    _line_scan(paths, out,
               lambda path, ln: _ks_row(ln, base, out))


def _token_row(name, ln, base, out):
    hits = filter(lambda hit: "openEuler-%s-LTS-SP%s" % hit.group(1, 2)
                  != base, TOKEN.finditer(ln))
    for hit in hits:
        bad(out, "token/drift", "%s: %s" % (name, hit.group(0)))


def check_tokens(paths, base, out):
    _line_scan(paths, out,
               lambda path, ln: _token_row(Path(path).name, ln, base, out))


def notes(root):
    """与基底绑定的说明面：注释与文档同样不能落后。"""
    dist = root / "distro"
    return [dist / "comps/airymaxos-comps.xml",
            dist / "ostree/airymaxos-workstation.treefile",
            dist / "desktop/README.md",
            dist / "desktop/70-airymax-ukui-policy.sh",
            dist / "tools/cfg_brand.py"]


def main():
    ap = argparse.ArgumentParser(description="openEuler 基底选型离线校验")
    sub = ap.add_subparsers(dest="cmd", required=True)
    ver = sub.add_parser("verify")
    ver.add_argument("--root", required=True)
    args = ap.parse_args()

    root = Path(args.root)
    path = root / "distro/lockfile/base.yaml"
    if not path.is_file():
        sys.stderr.write("schema/base-missing: %s\n" % path)
        return 1
    dat = lineyaml.load(path)
    out = []
    base = check_schema(dat, out)
    check_pick(base, check_cands(dat, out), dat.get("deadline", ""), out)
    check_repo(root / "distro/repo/airymax-os.repo", base, out)
    check_mirrors(root / "distro/repo/mirrors.list", base, out)
    check_seeds(root / "distro/lockfile/rpms.in.yaml", base, out)
    check_spec(root / "distro/specs/airymaxos-release.spec", base, out)
    check_ukui(root / "distro/lockfile/ukui-components.yaml", base, out)
    check_ks([root / "distro/kickstart/airymaxos-workstation.ks",
              root / "distro/kickstart/airymaxos-minimal.ks"], base, out)
    check_tokens(notes(root), base, out)
    sys.stderr.write("".join(map(lambda line: "%s\n" % line, out)))
    if out:
        sys.stderr.write("base-eol: %d 项失败\n" % len(out))
        return 1
    say("基底 %s 覆盖收口日到 %s" % (base, dat.get("deadline", "")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
