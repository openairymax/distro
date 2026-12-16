#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# ks_lint.py — AirymaxOS kickstart 静态校验
#
# 只依赖标准库。校验对象是无人值守安装的语法与安全性约束：安装源、
# 存储布局、账户口令（K005/K006：必须 --iscrypted $6$，禁止 --lock 与
# 明文）、脚本段闭合与失败即停、收尾状态、单例命令、安装界面互斥、
# 桌面仓库闭包完整性、离线仓库落点、内核包身份、上游身份包排除与命令行
# 参数语法、嵌入标记、账户 GECOS。包组引用（@组 / @^环境）由 comps_lint
# 交叉校验，此处不重复实现。规则编号 K001~K021 与
# tests/tools/test_ks_lint.py 一一对应。
#
# 配方有两种姿态，判据不同：
#   构建期 — 安装源为上游 https，桌面环境要求四仓库齐全（K013）；
#   安装期 — 安装源为 file:// 载荷，只允许载荷仓库，多一个仓库即 K015。
# 姿态由安装源协议判定，同一份规则同时约束手写配方与投影产物。
#
# 共享脚本（kickstart/disk-select.sh）在构建期才展开，源码里的 %pre 正文
# 只有一行嵌入标记。校验因此在展开之后的文本上做：布局、biosboot 与
# 动态存储的判据都在展开产物里，只看原文会全部漏判。标记本身的问题
# （段外标记、未嵌入却生成片段）由 ks_embed.audit 报 K019，与构建共用
# 同一份段解析。
#
# 退出码：0 通过；1 存在问题；2 用法或读取错误。
#
# Author: Liren Wang <wangliren@spharx.cn>
# Version: 0.0.5
# ===========================================================================

from __future__ import annotations

import re
import shlex
import sys
from dataclasses import dataclass, field
from itertools import chain
from operator import attrgetter, itemgetter
from pathlib import Path

from ks_embed import EmbedError, audit, expand
from lint_common import Issue, dump, emit_all, emit_if, report

SOURCES = frozenset({"cdrom", "harddrive", "nfs", "url", "hmc", "liveimg",
                     "ostreesetup"})
STORAGE = frozenset({"part", "partition", "logvol", "volgroup", "raid",
                     "btrfs"})
LAYOUT = STORAGE | {"clearpart", "autopart"}
URL_OPTS = {"url": "--url", "repo": "--baseurl"}
SINGLETON = frozenset({"lang", "keyboard", "timezone", "bootloader",
                       "rootpw", "clearpart", "autopart"})
STOP = frozenset({"reboot", "poweroff", "halt", "shutdown"})
SCRIPTS = frozenset({"pre", "post", "onerror", "traceback"})
SECTIONS = SCRIPTS | {"packages", "anaconda", "addon"}
REQUIRED = ("lang", "keyboard", "timezone", "bootloader")
SCHEME = ("https://", "file://")
SHA512 = "$6$"

# 共享脚本目录：源码配方与验收配方（位于构建目录）都用它解析嵌入标记。
SHARED_DIR = Path(__file__).resolve().parents[1] / "kickstart"

# 桌面环境的安装闭包分布在四个上游仓库：ukui/lightdm/ukui-greeter 在
# EPOL，qt5-qtgraphicaleffects 等只在 everything；缺任一仓库时 Anaconda
# 解析包组即失败（M-15 安装闭包口径）。AirymaxOS 自建包由离线仓库供给，
# 其落点由 K015 单独约束。
DESKTOP_ENV = "@^airymax-workstation"
DESKTOP_REPOS = ("update", "epol", "epol-update", "everything")

# 离线仓库即安装闭包（M-15）：build-desktop.sh 以 createrepo_c 生成
# Packages 目录并注入 ISO 根 /airymax，安装期经 file:// 消费。所有剖面
# 都必须挂载它，否则 airymaxos-kernel 无法解析。
LOCAL_REPO = "airymaxos-offline"
VENDOR_URL = "file:///run/install/repo/airymax/Packages"

# 内核包身份（M-15）：安装期必须显式落在 AirymaxOS 内核上。上游 kernel
# 不含 Airymax 补丁，且与本包争用同一组文件路径；kickstart 一旦请求上游
# 包，dnf 只能靠 Obsoletes/Provides 兜底，结果依赖解析顺序而不可判定。
KERNEL_PKG = "airymaxos-kernel"
KERNEL_STOCK = "kernel"

# 上游身份包（K017）：桌面环境与上游包组会带入 kernel、kernel-tools
# （上游 core 组 mandatory / default），并携带 openEuler-release 与
# openEuler-latest-release。它们与本产品 airymaxos-kernel /
# airymaxos-release 争用同一组文件路径和 system-release 能力，不排除时
# dnf 只能按求解顺序二选一。
UPSTREAM_EXCLUDES = ("-kernel", "-kernel-tools", "-openEuler-release",
                     "-openEuler-latest-release")

# 允许裸参数（位置参数）的命令。pykickstart 只在少数命令上接受位置参数，
# 其余命令的每个词都必须是 --opt / --opt=value；把列表值写成空格分隔时
# 第二个词即落到这里，anaconda 在解析阶段终止安装。
BARE = frozenset({"lang", "keyboard", "timezone", "rootpw", "part",
                  "partition", "raid", "logvol", "volgroup", "btrfs",
                  "device", "driverdisk", "sshkey", "include"})

# openEuler 24.03 的 anaconda 36 中 user 命令的选项集合（备注字段是
# --gecos，不存在 --comment）；未知选项同样令解析终止。
USER_OPTS = frozenset({"--name", "--gecos", "--groups", "--homedir",
                       "--lock", "--iscrypted", "--password", "--plaintext",
                       "--shell", "--uid", "--gid"})


@dataclass
class Cmd:
    num: int
    name: str
    args: str


@dataclass
class Sect:
    name: str
    num: int
    opts: str
    body: list[tuple[int, str]] = field(default_factory=list)


def comment_pos(raw: str) -> int:
    """首个不在双引号内的 # 位置；没有则返回行尾。"""
    quote = False
    for pos, char in enumerate(raw):
        quote ^= char == '"'
        if all((char == "#", not quote)):
            return pos
    return len(raw)


def uncomment(raw: str) -> str:
    return raw[:comment_pos(raw)].strip()


def split_cmd(line: str, num: int) -> Cmd:
    name, _, args = line.partition(" ")
    return Cmd(num, name, args.strip())


def open_sect(line: str, num: int, cur: Sect | None,
              issues: list[Issue]) -> Sect:
    word, _, opts = line.partition(" ")
    tag = word[1:]
    if cur is not None:
        issues.append(Issue("K001", num, f"%{tag} inside %{cur.name}"))
    emit_if(issues, tag not in SECTIONS, "K001", num,
            f"unknown section %{tag}")
    return Sect(tag, num, opts.strip())


def close_sect(num: int, cur: Sect | None, sects: list[Sect],
               issues: list[Issue]) -> None:
    if cur is None:
        issues.append(Issue("K001", num, "%end without section"))
        return
    sects.append(cur)


def include_line(line: str, num: int, cur: Sect | None,
                 cmds: list[Cmd], issues: list[Issue]) -> None:
    """%include 是无主体的单行指令，按命令建模供存储布局判据使用。"""
    if cur is not None:
        issues.append(Issue("K001", num, f"%include inside %{cur.name}"))
        return
    cmds.append(Cmd(num, "include", line.partition(" ")[2].strip()))


def place_line(line: str, num: int, cur: Sect | None,
               cmds: list[Cmd]) -> None:
    if cur is not None:
        cur.body.append((num, line))
        return
    cmds.append(split_cmd(line, num))


def directive(line: str, num: int, cur: Sect | None, cmds: list[Cmd],
              sects: list[Sect], issues: list[Issue]) -> Sect | None:
    """处理 % 开头的指令行；%end 与 %include 不开启新区块。"""
    if line == "%end":
        close_sect(num, cur, sects, issues)
        return None
    if line.split(None, 1)[0] == "%include":
        include_line(line, num, cur, cmds, issues)
        return cur
    return open_sect(line, num, cur, issues)


def finish_sect(cur: Sect | None, cmds: list[Cmd], sects: list[Sect],
                issues: list[Issue]) -> tuple[list[Cmd], list[Sect],
                                               list[Issue]]:
    if cur is not None:
        issues.append(Issue("K001", cur.num, f"%{cur.name} not closed"))
        sects.append(cur)
    return cmds, sects, issues


def parse(lines: list[str]) -> tuple[list[Cmd], list[Sect],
                                    list[Issue]]:
    cmds: list[Cmd] = []
    sects: list[Sect] = []
    issues: list[Issue] = []
    cur: Sect | None = None
    rows = filter(itemgetter(1), enumerate(map(uncomment, lines), 1))
    for num, line in rows:
        if line.startswith("%"):
            cur = directive(line, num, cur, cmds, sects, issues)
        else:
            place_line(line, num, cur, cmds)
    return finish_sect(cur, cmds, sects, issues)


def opt_hit(tok: str, opt: str) -> bool:
    """单个词是否命中选项名（精确匹配或带 = 值）。"""
    return any((tok == opt, tok.startswith(opt + "=")))


def has_opt(args: str, opt: str) -> bool:
    return any(map(lambda tok: opt_hit(tok, opt), args.split()))


def opt_val(args: str, opt: str) -> str:
    hit = next(filter(lambda tok: tok.startswith(opt + "="),
                      args.split()), "")
    return hit[len(opt) + 1:]


# --gecos 的内容含空格时要带引号，而 args.split() 会把带引号的值拆成两段，
# 所以这里单独按引号边界取值，不套用 opt_val 的整词匹配。
GECOS = re.compile(r"--gecos=(?:\"([^\"]*)\"|'([^']*)'|(\S+))")


def gecos_val(args: str) -> str:
    m = GECOS.search(args)
    if m is None:
        return ""
    return next(filter(lambda part: part is not None, m.groups()))


def check_src(cmds: list[Cmd], issues: list[Issue]) -> None:
    srcs = list(filter(lambda cmd: cmd.name in SOURCES, cmds))
    emit_if(issues, not srcs, "K003", 1, "no install source")
    for cmd in srcs[1:]:
        issues.append(Issue("K002", cmd.num,
                            f"extra install source: {cmd.name}"))


def check_required(cmds: list[Cmd], sects: list[Sect],
                   issues: list[Issue]) -> None:
    names = set(map(attrgetter("name"), cmds))
    for name in REQUIRED:
        emit_if(issues, name not in names, "K003", 1,
                f"missing command: {name}")
    emit_if(issues, not any(map(lambda sect: sect.name == "packages", sects)),
            "K003", 1, "missing %packages")


def is_pre(sect: Sect) -> bool:
    return sect.name == "pre"


def pre_text(sects: list[Sect]) -> str:
    bodies = map(attrgetter("body"), filter(is_pre, sects))
    return "\n".join(map(itemgetter(1), chain.from_iterable(bodies)))


def inc_hit(cmd: Cmd, text: str) -> bool:
    """命令是否为指向 %pre 实际生成路径的 %include。"""
    return all((cmd.name == "include", cmd.args, cmd.args in text))


def dynamic_storage(cmds: list[Cmd], sects: list[Sect]) -> list[Cmd]:
    """%pre 生成、%include 引用的存储布局。

    anaconda 的 preScriptPass 在正式解析前单独跑一遍 %pre，正是为「脚本
    生成被 include 的片段」保留的通道，所以顶层可以没有 clearpart 与
    autopart。判据只认路径确实出现在 %pre 正文里的 include：include 一个
    谁都没写的文件不是布局，安装器解析到它只会终止。
    """
    text = pre_text(sects)
    return list(filter(lambda cmd: inc_hit(cmd, text), cmds))


def storage_sets(cmds: list[Cmd], sects: list[Sect]
                 ) -> tuple[list[Cmd], list[Cmd], list[Cmd], list[Cmd]]:
    """取顶层布局指令与 %pre 动态布局，按来源分组。"""
    auto = list(filter(lambda cmd: cmd.name == "autopart", cmds))
    part = list(filter(lambda cmd: cmd.name in STORAGE, cmds))
    fixed = list(filter(lambda cmd: cmd.name in LAYOUT, cmds))
    return auto, part, fixed, dynamic_storage(cmds, sects)


def layout_conflict(auto: list[Cmd], part: list[Cmd],
                    fixed: list[Cmd], dyn: list[Cmd]) -> Issue | None:
    """两份布局来源同存时给出冲突判据；只有一个来源返回 None。"""
    if all((dyn, fixed)):
        return Issue("K004", fixed[0].num,
                     f"{fixed[0].name} conflicts with {dyn[0].args}")
    if all((auto, part)):
        return Issue("K004", part[0].num,
                     f"autopart conflicts with {part[0].name}")
    return None


def emit_hit(issues: list[Issue], hit: Issue | None) -> None:
    """命中布局冲突判据时追加问题。"""
    if hit is not None:
        issues.append(hit)


def check_storage(cmds: list[Cmd], sects: list[Sect],
                  issues: list[Issue]) -> None:
    """布局只能有一个来源。

    动态布局与顶层的 clearpart / autopart / part 同存时，两份指令都会进入
    存储配置：clearpart --all 仍会清空全部接入磁盘，D-33 的分区跨盘即由此
    复发。冲突必须在解析前判负，而不是靠 anaconda 的指令顺序碰运气。
    """
    auto, part, fixed, dyn = storage_sets(cmds, sects)
    emit_hit(issues, layout_conflict(auto, part, fixed, dyn))
    emit_if(issues, not any((auto, fixed, dyn)), "K004", 1,
            "no storage layout")


def check_biosboot(sects: list[Sect], issues: list[Issue]) -> None:
    """显式布局带 ESP 时必须同时给出 biosboot 分区（K018）。

    initlabel 在 BIOS 下把磁盘初始化成 GPT，而 GPT 没有 MBR 之后那段空隙
    放 grub2-pc 的 core.img；缺 biosboot（ef02）时 anaconda 判存储配置无效，
    退回交互式文本主菜单，无头安装没有 stdin，只能空耗整轮超时（run
    41144010592 的 run-bios-1 撞满 3600 秒，install.log 停在「请从上方进行
    选择」）。同一份介质在 UEFI 腿因为 ESP 满足引导条件而通过，缺陷只在
    BIOS 腿暴露，且要到装机超时才可见；静态检查是它唯一的前置拦截点。

    判据落在 %pre 正文：布局由脚本生成，顶层没有 part 行可查。
    """
    text = pre_text(sects)
    emit_if(issues, all(("part /boot/efi" in text, "biosboot" not in text)),
            "K018", 1, "layout lacks biosboot for BIOS+GPT boot")


def check_datapart(sects: list[Sect], issues: list[Issue]) -> None:
    """显式布局必须让数据分区独立挂载（K020）。

    DISK-01 要求装机后 / 与 /data 各是一个分区：数据分区单独可扩容，扩容
    它不会移动系统分区的起止扇区，系统分区 UUID 与 fsck 结果因此保持不变。
    把 /data 挂在 / 的子目录（或干脆不建）在装机当时看不出差别，却把
    「系统盘扩容」变成「动系统分区」，判据只能前置在这里。

    与 K018 同源，判据落在 %pre 正文：布局由脚本生成，顶层没有 part 行。
    """
    text = pre_text(sects)
    emit_if(issues, all(("part /boot/efi" in text, "part /data " not in text)),
            "K020", 1, "layout lacks a separate /data partition")


def last_arg(args: str) -> str:
    return next(filter(lambda tok: not tok.startswith("--"),
                       reversed(args.split())), "")


def check_rootpw(cmd: Cmd, issues: list[Issue]) -> None:
    if has_opt(cmd.args, "--lock"):
        issues.append(Issue("K005", cmd.num, "rootpw locked: no login"))
        return
    val = last_arg(cmd.args)
    emit_if(issues, not all((has_opt(cmd.args, "--iscrypted"),
                             val.startswith(SHA512))),
            "K005", cmd.num, "rootpw must use --iscrypted $6$ hash")


def check_user(cmd: Cmd, issues: list[Issue]) -> None:
    if has_opt(cmd.args, "--lock"):
        issues.append(Issue("K006", cmd.num, "user locked: no login"))
        return
    val = opt_val(cmd.args, "--password")
    emit_if(issues, not all((has_opt(cmd.args, "--iscrypted"),
                             val.startswith(SHA512))),
            "K006", cmd.num, "user must use --iscrypted --password=$6$")
    emit_if(issues, not gecos_val(cmd.args), "K021", cmd.num,
            "user must set a non-empty --gecos")


ROOT_CHECKS = {"rootpw": check_rootpw, "user": check_user}


def check_roots(cmds: list[Cmd], issues: list[Issue]) -> None:
    for cmd in filter(lambda cmd: cmd.name in ROOT_CHECKS, cmds):
        ROOT_CHECKS[cmd.name](cmd, issues)


def _url_opt(cmd: Cmd, issues: list[Issue]) -> None:
    emit_if(issues, all((cmd.name == "repo", not has_opt(cmd.args, "--name"))),
            "K007", cmd.num, "repo without --name")


def _url_val(cmd: Cmd, issues: list[Issue]) -> None:
    opt = URL_OPTS.get(cmd.name)
    if opt is None:
        return
    val = opt_val(cmd.args, opt)
    emit_if(issues, not val, "K007", cmd.num, f"{cmd.name} without {opt}")
    emit_if(issues, all((val, not val.startswith(SCHEME))),
            "K007", cmd.num, f"insecure {cmd.name}: {val}")


def check_urls(cmds: list[Cmd], issues: list[Issue]) -> None:
    for cmd in cmds:
        _url_opt(cmd, issues)
        _url_val(cmd, issues)


def pkg_names(body: list[tuple[int, str]]) -> set[str]:
    rows = filter(lambda pair: not pair[1].startswith(("-", "@")), body)
    return set(map(lambda pair: pair[1].split(".", 1)[0], rows))


def _pkg_sects(sects: list[Sect]) -> list[Sect]:
    return list(filter(lambda sect: sect.name == "packages", sects))


def stock_kernel(name: str) -> bool:
    return any((name == KERNEL_STOCK, name.startswith(KERNEL_STOCK + "-")))


def _kernel_rows(body: list[tuple[int, str]], issues: list[Issue]) -> None:
    for num, line in filter(lambda pair: not pair[1].startswith("-"), body):
        emit_if(issues, stock_kernel(line.split(".", 1)[0]), "K014", num,
                f"upstream kernel package: {line}")


def _kernel_need(sect: Sect, issues: list[Issue]) -> None:
    emit_if(issues, KERNEL_PKG not in pkg_names(sect.body), "K014", sect.num,
            f"%packages must include {KERNEL_PKG}")


def check_kernel(sects: list[Sect], issues: list[Issue]) -> None:
    for sect in _pkg_sects(sects):
        _kernel_rows(sect.body, issues)
        _kernel_need(sect, issues)


def _excl_rows(body: list[tuple[int, str]], num: int,
               issues: list[Issue]) -> None:
    lines = set(map(itemgetter(1), body))
    for want in UPSTREAM_EXCLUDES:
        emit_if(issues, want not in lines, "K017", num,
                f"%packages must list {want}")


def check_excludes(sects: list[Sect], issues: list[Issue]) -> None:
    for sect in _pkg_sects(sects):
        _excl_rows(sect.body, sect.num, issues)


def pkg_set(sects: list[Sect]) -> set[str]:
    bodies = map(attrgetter("body"), _pkg_sects(sects))
    return set(map(itemgetter(1), chain.from_iterable(bodies)))


def repo_map(cmds: list[Cmd]) -> dict[str, Cmd]:
    repos = filter(lambda cmd: cmd.name == "repo", cmds)
    return dict(map(lambda cmd: (opt_val(cmd.args, "--name"), cmd), repos))


def check_repo(name: str, cmd: Cmd | None, issues: list[Issue]) -> None:
    if cmd is None:
        issues.append(Issue("K013", 1, f"desktop repo missing: {name}"))
        return
    url = opt_val(cmd.args, "--baseurl")
    emit_if(issues, all((url, "$basearch" not in url)), "K013", cmd.num,
            f"repo {name} url needs $basearch")


def check_repos(cmds: list[Cmd], sects: list[Sect],
                issues: list[Issue]) -> None:
    if any((is_offline(cmds), DESKTOP_ENV not in pkg_set(sects))):
        return
    repos = repo_map(cmds)
    for name in DESKTOP_REPOS:
        check_repo(name, repos.get(name), issues)
    for cmd in filter(lambda cmd: cmd.name == "url", cmds):
        emit_if(issues, "$basearch" not in opt_val(cmd.args, "--url"),
                "K013", cmd.num, "install url needs $basearch")


def src_cmd(cmds: list[Cmd]) -> Cmd | None:
    return next(filter(lambda cmd: cmd.name in SOURCES, cmds), None)


def is_offline(cmds: list[Cmd]) -> bool:
    cmd = src_cmd(cmds)
    if cmd is None:
        return False
    return all((cmd.name == "url",
                opt_val(cmd.args, "--url").startswith("file://")))


def vendor_issue(cmds: list[Cmd], issues: list[Issue]) -> bool:
    """报告离线仓库缺失或落点错误；返回落点是否合规。"""
    cmd = repo_map(cmds).get(LOCAL_REPO)
    if cmd is None:
        issues.append(Issue("K015", 1, f"missing offline repo: {LOCAL_REPO}"))
        return False
    url = opt_val(cmd.args, "--baseurl")
    if url != VENDOR_URL:
        issues.append(Issue("K015", cmd.num,
                            f"{LOCAL_REPO} must use {VENDOR_URL}"))
        return False
    return True


def check_vendor(cmds: list[Cmd], issues: list[Issue]) -> None:
    if all((vendor_issue(cmds, issues), is_offline(cmds))):
        check_off_src(cmds, issues)


def check_off_src(cmds: list[Cmd], issues: list[Issue]) -> None:
    for cmd in cmds:
        emit_all(issues, (
            (all((cmd.name == "url",
                  opt_val(cmd.args, "--url") != VENDOR_URL)),
             "K015", cmd.num, "offline source must be the payload"),
            (all((cmd.name == "repo",
                  opt_val(cmd.args, "--name") != LOCAL_REPO)),
             "K015", cmd.num, "offline recipe must not add repos"),
        ))


def strict(body: list[tuple[int, str]]) -> bool:
    return any(map(lambda pair: pair[1].split(";", 1)[0].strip() == "set -eu",
                   body))


def check_scripts(sects: list[Sect], issues: list[Issue]) -> None:
    for sect in filter(lambda sect: sect.name in SCRIPTS, sects):
        emit_if(issues, not strict(sect.body), "K008", sect.num,
                f"%{sect.name} without set -eu")
        emit_if(issues,
                all((sect.name == "post", not has_opt(sect.opts, "--log"))),
                "K009", sect.num, "%post without --log")


def _stop_head(cmds: list[Cmd], stops: list[Cmd],
               issues: list[Issue]) -> None:
    for cmd in stops[1:]:
        issues.append(Issue("K010", cmd.num, f"extra stop: {cmd.name}"))
    emit_if(issues, cmds[-1].name not in STOP, "K010", cmds[-1].num,
            f"{cmds[-1].name} after {stops[0].name}")


def check_stop(cmds: list[Cmd], issues: list[Issue]) -> None:
    stops = list(filter(lambda cmd: cmd.name in STOP, cmds))
    if all((cmds, stops)):
        _stop_head(cmds, stops, issues)
        return
    issues.append(Issue("K010", 1, "missing reboot/poweroff"))


def check_dup(cmds: list[Cmd], issues: list[Issue]) -> None:
    seen: set[str] = set()
    for cmd in filter(lambda cmd: cmd.name in SINGLETON, cmds):
        emit_if(issues, cmd.name in seen, "K011", cmd.num,
                f"duplicate {cmd.name}")
        seen.add(cmd.name)


def check_mode(cmds: list[Cmd], issues: list[Issue]) -> None:
    names = set(map(attrgetter("name"), cmds))
    emit_if(issues, all(("text" in names, "graphical" in names)), "K012", 1,
            "text and graphical both set")


def arg_issue(cmd: Cmd, tok: str, issues: list[Issue]) -> None:
    if tok.startswith("-"):
        opt = tok.split("=", 1)[0]
        emit_if(issues, all((cmd.name == "user", opt not in USER_OPTS)),
                "K016", cmd.num, f"unknown user option: {opt}")
        return
    emit_if(issues, cmd.name not in BARE, "K016", cmd.num,
            f"stray argument: {tok}")


def split_args(cmd: Cmd, issues: list[Issue]) -> list[str] | None:
    """按 shell 规则拆词；引号不闭合时报 K016 并返回 None。"""
    try:
        return shlex.split(cmd.args)
    except ValueError:
        issues.append(Issue("K016", cmd.num, f"unbalanced quote: {cmd.name}"))
        return None


def check_tokens(cmd: Cmd, toks: list[str], issues: list[Issue]) -> None:
    for tok in toks:
        arg_issue(cmd, tok, issues)


def check_args(cmds: list[Cmd], issues: list[Issue]) -> None:
    for cmd in cmds:
        toks = split_args(cmd, issues)
        if toks is not None:
            check_tokens(cmd, toks, issues)


def safe_expand(text: str, base: Path, issues: list[Issue]) -> str:
    """展开嵌入片段；失败时登记 K019 并保留原文。"""
    try:
        return expand(text, base)
    except EmbedError as err:
        issues.append(Issue("K019", err.line, str(err)))
        return text


def check_embed(text: str, base: Path, issues: list[Issue]) -> str:
    """报 K019 并返回展开后的配方；展开失败时保留原文继续静态检查。"""
    for line, msg in audit(text):
        issues.append(Issue("K019", line, msg))
    return safe_expand(text, base, issues)


def lint_text(text: str, base: Path | None = None) -> list[Issue]:
    issues: list[Issue] = []
    text = check_embed(text, base or SHARED_DIR, issues)
    cmds, sects, found = parse(text.splitlines())
    issues.extend(found)
    check_src(cmds, issues)
    check_required(cmds, sects, issues)
    check_storage(cmds, sects, issues)
    check_biosboot(sects, issues)
    check_datapart(sects, issues)
    check_roots(cmds, issues)
    check_urls(cmds, issues)
    check_kernel(sects, issues)
    check_excludes(sects, issues)
    check_repos(cmds, sects, issues)
    check_vendor(cmds, issues)
    check_scripts(sects, issues)
    check_stop(cmds, issues)
    check_dup(cmds, issues)
    check_mode(cmds, issues)
    check_args(cmds, issues)
    return sorted(issues, key=lambda item: (item.line, item.code))


def lint_ks(path: Path, base: Path | None = None) -> list[Issue]:
    return lint_text(path.read_text(encoding="utf-8"), base or path.parent)


def parse_argv(argv: list[str]) -> tuple[Path, list[Path]]:
    base = SHARED_DIR
    targets: list[Path] = []
    rest = list(argv)
    while rest:
        arg = rest.pop(0)
        if all((arg == "--include-dir", rest)):
            base = Path(rest.pop(0))
        elif arg.startswith("--include-dir="):
            base = Path(arg.split("=", 1)[1])
        else:
            targets.append(Path(arg))
    return base, targets


def get_targets(argv: list[str], root: Path) -> tuple[Path, list[Path]]:
    """解析参数；未给文件时回落到仓库内全部 kickstart。"""
    base, targets = parse_argv(argv[1:])
    if not targets:
        targets = sorted((root / "kickstart").glob("*.ks"))
    return base, targets


def lint_all(targets: list[Path], base: Path) -> int | None:
    """逐个校验并输出；读取失败返回 None。"""
    total = 0
    for path in targets:
        try:
            issues = lint_ks(path, base)
        except OSError as err:
            print(f"ks_lint: {err}", file=sys.stderr)
            return None
        total += dump(path, issues)
    return total


def main(argv: list[str]) -> int:
    root = Path(__file__).resolve().parent.parent
    base, targets = get_targets(argv, root)
    if not targets:
        print("ks_lint: no kickstart file found", file=sys.stderr)
        return 2
    total = lint_all(targets, base)
    if total is None:
        return 2
    return report("ks_lint", total)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
