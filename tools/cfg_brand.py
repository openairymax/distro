#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# cfg_brand.py — 引导菜单品牌化与缺省安装项改写
#
# AirymaxOS 的安装 ISO 以 openEuler 24.03-LTS-SP3 netinst 为底座，
# mkksiso 注入 kickstart 重建后，引导菜单仍保留底座原文（"Install
# openEuler 24.03-LTS-SP3"、"Rescue a openEuler system"），且缺省项停在
# "Test this media & install ..."（set default="1"）。无人值守安装会先跑
# rd.live.check 把整份 3.7 GB 介质从 U 盘读一遍才开始装，既拖慢装机又让
# 用户看到别家产品名。
#
# 本工具只改三样东西：菜单标题文字、default 行，以及 append 行缺失的串口
# 控制台参数。inst.ks= 与 LABEL= 必须原样保留——它们决定 kickstart 与
# stage2 的定位，改坏即装机失败；append 行只在末尾追加 console=，已有
# console=ttyS0 的行逐字节不动。改写前后整文件比对，只有真的变化才写回，
# 同一文件重复执行幂等（第二次退出 3）。
#
# 串口控制台是引导契约而非品牌问题：UEFI 腿的 grub.cfg 由底座带
# console=tty0 console=ttyS0,115200，BIOS 腿的 isolinux.cfg 却只有 quiet，
# 于是同一次装机在 UEFI 下串口有完整记录、在 BIOS 下一个字节都没有（run
# 41090215913：run-bios-1/install.log 全程 0 字节，门禁只能等到超时）。
# 两条固件腿必须给出同样的可观测性，否则 BIOS 装机现场卡住时无从定位。
#
# 顺序是语义：内核把 /dev/console 路由到最后一个 console=，故串口在前、
# tty0 在末。串口仍收内核与 systemd 的阶段日志（printk 向所有已注册控制台
# 广播），无头验收照旧可读；tty0 在末让安装器的 /dev/console 落在本地屏幕，
# 无串口的整机不会在引导后黑屏，systemd-vconsole-setup 也能锁定 /dev/console。
# 装机诊断行由 kickstart 的 install-lib.sh 先写串口设备节点、必要时再补一份
# /dev/console，与 /dev/console 的落点无关。
#
# 底座菜单还有四处漏改：Troubleshooting 子菜单内缩进的条目、热键符 ^ 居中
# 的 "Test this ^media & install ..."、BIOS 菜单横幅与帮助正文里的产品名，
# 以及挂在 check 条目上的 menu default 标记——BIOS 因此先把整份介质校验
# 一遍再装机。标题按行扫描（含缩进）、帮助正文只在 text help 块内替换品牌
# 串、menu default 挪到含 inst.ks 且不含 rd.live.check 的安装项。
#
# 介质还有三处底座暴露，按文件名分派到同一入口：ISO 根目录的 .treeinfo
# 是 anaconda 填写安装源产品名的来源（[general] 的 family/name/version/
# variant）。variant 是介质自述的产品变体，底座写的是 Server，与工作站的
# 定位不符，故由调用方按剖面给出（build-desktop.sh 传 Workstation）；不给
# 时保持底座原值，站点重建等不支持变体的调用方行为不变。
# 同目录的 .discinfo 是介质自述（时间戳、发行版名、架构、变体），
# isolinux/boot.msg 则是老式 BIOS 欢迎文本。.treeinfo 按 INI 只改品牌键
# 的值，其余行与顺序逐字节保留；.discinfo 只改发行版名那一行，时间戳与
# 架构行不动；boot.msg 只替换明确的底座品牌串，不重排版面。三者遵守同一
# 份幂等契约。
#
# 改写完成不等于品牌面收干净：漏改的构造（例如注释行里的底座名）会被幂等
# 断言判为「已在合规态」而悄悄留在介质里。故每次落地都做一次负向断言——
# 五个文件里任何白名单外的 openEuler 字样都判失败，而不是等人眼复查。
# 白名单只收 GRUB 的主题样式类：它不是用户可见文本，改名会让主题按类匹配
# 失效，属底座必须保留的部分。
#
# 用法：cfg_brand.py --product "OpenAirymax 0.0.4" [--variant Workstation] FILE
# 退出码：0 有改写；3 已合规（无变化）；1 无法解析、无法满足（缺 inst.ks
#         安装项等）或改写后仍有白名单外的底座字样；2 用法错误。
#
# Author: Liren Wang <wangliren@spharx.cn>
# Version: 0.0.5
# ===========================================================================

from __future__ import annotations

import re
import sys
from pathlib import Path

OK = 0
BAD = 1
ERR = 2
SAME = 3

USAGE = ('用法: cfg_brand.py --product "OpenAirymax 0.0.4" '
         '[--variant Workstation] FILE')

GRUB_RE = re.compile(r"^(menuentry|submenu)\s+(['\"])(.*?)\2")
GRUB_ANY = re.compile(r"^(\s*)(menuentry|submenu)\s+(['\"])(.*?)\3")
GRUB_DEF = re.compile(r"^set\s+default=\S+")
MENU_RE = re.compile(r"^(\s*menu (?:label|title)\s+)(\^?)(.*)$")
LABEL_RE = re.compile(r"^label\s+(\S+)")
MDEF_RE = re.compile(r"^\s*menu\s+default\s*$")
HELP_RE = re.compile(r"^\s*text\s+help\s*$")
ENDTEXT_RE = re.compile(r"^\s*endtext\s*$")
ISOLINUX_HINT = re.compile(r"^\s*(label|append|menu (?:label|title))\b")
APPEND_RE = re.compile(r"^\s*append\s")
# 串口控制台随架构不同：x86_64 是 8250 的 ttyS0，aarch64 是 PL011 的
# ttyAMA0。装机验收只从串口读进度，补错名字等于整条腿静默。
SERIAL = {
    "x86_64": (re.compile(r"console=ttyS0"),
               "console=ttyS0,115200 console=tty0"),
    "aarch64": (re.compile(r"console=ttyAMA0"),
                "console=ttyAMA0,115200 console=tty0"),
}
ARCH = "x86_64"
# 引导菜单的无人值守等待秒数。底座 60 秒：装机现场从插盘到进安装器先空等
# 一分钟。20 秒够读完菜单并按下方向键，按键即停，故不牺牲可选性。
WAIT_S = 20
DEF_RE = re.compile(r"^default=(\S+)")
GRUB_WAIT = re.compile(r"^set\s+timeout=(\d+)\s*$")
ISO_WAIT = re.compile(r"^timeout\s+(\d+)\s*$")
SECT_RE = re.compile(r"^\[([^\]]+)\]")
TREE_KEY = re.compile(r"^(\s*)([A-Za-z0-9_.-]+)(\s*=\s*)(.*)$")
TREE_SEC = ("general", "release", "product")
BASE_NAME = re.compile(r"openeuler", re.IGNORECASE)
BASE_TOKEN = r"openEuler(?:[- ]\d[\w.\-]*[0-9A-Za-z])?"
BASE_MSG = re.compile(BASE_TOKEN)

# 负向断言的两个面：LEAK 命中任何大小写的底座名，ALLOW 逐行豁免。
# 豁免只给 GRUB 主题样式类——它与菜单文字同处一行，但用户看不到，
# 且主题按类名匹配，改名会让条目失去样式。
LEAK = re.compile(r"open\s*euler", re.IGNORECASE)
ALLOW = (re.compile(r"--class\s+openEuler", re.IGNORECASE),)

# 只认底座确实存在的三种整条标题；带修饰语（"in basic graphics mode"）或
# 热键符的标题交给 retitle 的品牌串替换，避免把修饰语一并删掉。
TITLE_RULES = (
    (re.compile(rf"^Install\s+{BASE_TOKEN}$"), "Install {p}"),
    (re.compile(rf"^Test this media & install\s+{BASE_TOKEN}$"),
     "Test this media & install {p}"),
    (re.compile(rf"^Rescue a\s+{BASE_TOKEN}\s+system$"), "Rescue {p} system"),
)


def retitle(text, product):
    """按产品名改写菜单标题；不含底座品牌的标题原样返回。

    TITLE_RULES 只覆盖整条标题是标准形状的三种条目。底座还有两类标题
    匹配不到：热键符 ^ 出现在标题中间（"Test this ^media & install
    openEuler 24.03-LTS-SP3"），以及菜单横幅 "menu title openEuler
    24.03-LTS-SP3"。两类都退回底座品牌串替换：位置在中间的 ^ 与前后文
    一字不动，只换产品名。
    """
    for pat, fmt in TITLE_RULES:
        if pat.search(text):
            return fmt.format(p=product)
    return BASE_MSG.sub(product, text)


def g_end(lines, start):
    """返回 menuentry/submenu 体内列 0 的 '}' 行号；缺失则退到末行。"""
    for pos in range(start + 1, len(lines)):
        if lines[pos].rstrip("\n") == "}":
            return pos
    return len(lines) - 1


def g_entries(lines):
    """返回 [(起始行, 结束行, 标题)]，只含列 0 起的顶层项。"""
    hits = []
    for pos, line in enumerate(lines):
        m = GRUB_RE.match(line)
        if m:
            hits.append((pos, g_end(lines, pos), m.group(3)))
    return hits


def g_ok(body):
    """体内含 inst.ks= 且任何一行都不含 rd.live.check 即为安装项。"""
    has_ks = any("inst.ks=" in line for line in body)
    has_check = any("rd.live.check" in line for line in body)
    return has_ks and not has_check


def g_install(lines, entries):
    """返回第一个安装项的序号（0 基）；没有则返回 None。"""
    for idx, (start, end, _) in enumerate(entries):
        if g_ok(lines[start:end + 1]):
            return idx
    return None


def g_retitle(lines, product):
    """改写所有 menuentry/submenu 标题，含缩进的子菜单条目。

    g_entries 只认列 0 起的条目（default 序号按顶层算），而
    Troubleshooting 子菜单里的条目缩进两层：此前从未被改写，用户展开
    子菜单仍然看到 "Install openEuler ... in basic graphics mode" 与
    "Rescue a openEuler system"。这里按行扫描，缩进原样保留。
    """
    out = list(lines)
    changes = []
    for pos, line in enumerate(lines):
        m = GRUB_ANY.match(line)
        if not m:
            continue
        new = retitle(m.group(4), product)
        if new != m.group(4):
            out[pos] = line[:m.start(4)] + new + line[m.end(4):]
            changes.append((m.group(4), new))
    return out, changes


def g_default(lines, idx):
    """返回 (新行列表, 旧 default 行文本)；无 default 行时旧值为 None。"""
    new = f'set default="{idx}"'
    for pos, line in enumerate(lines):
        if GRUB_DEF.match(line):
            return lines[:pos] + [new + eol(line)] + lines[pos + 1:], \
                line.strip()
    return lines, None


def menu_wait(lines, pat, deca):
    """把引导菜单的无人值守倒计时压到 WAIT_S 秒。

    grub 以秒计（`set timeout=60`），isolinux 以 1/10 秒计
    （`timeout 600`），deca 区分这两种方言。底座留 60 秒，插盘到进安装器
    之间要先干等一分钟，这是开机流畅度上最长的一段空转；按下任意键倒计时
    立即停止，所以收紧只压缩没人操作的空等，不改变可选性。只认列 0 起的
    指令行，条目或脚本里的同名 token 不动。无变化时第二项返回 None。
    """
    cap = _wait_cap(deca)
    new = _wait_new(cap, deca)
    out, chg = list(lines), None
    for pos, line in enumerate(lines):
        m = pat.match(line.rstrip("\r\n"))
        if not _wait_long(m, cap):
            continue
        out[pos] = new + eol(line)
        chg = (line.strip(), new)
    return out, chg


def _wait_cap(deca):
    return WAIT_S * 10 if deca else WAIT_S


def _wait_new(cap, deca):
    return f"timeout {cap}" if deca else f"set timeout={cap}"


def _wait_long(hit, cap):
    return bool(hit) and int(hit.group(1)) > cap


def dmove(old, new, title):
    """default 行确有变化时返回报告用标题，否则返回 None。"""
    return None if old is None or old == new else title


def eol(line):
    """返回该行的换行符（含 CRLF），供替换行时保留。"""
    return line[len(line.rstrip("\r\n")):]


def grub(lines, product, _variant):
    """grub 改写计划；缺安装项返回 None。"""
    entries = g_entries(lines)
    idx = g_install(lines, entries)
    if idx is None:
        return None
    out, changes = g_retitle(lines, product)
    title = retitle(entries[idx][2], product)
    out, old = g_default(out, idx)
    out, wait = menu_wait(out, GRUB_WAIT, False)
    if wait:
        changes.append(wait)
    return out, changes, dmove(old, f'set default="{idx}"', title)


def i_blocks(lines):
    """按 label 行切块，返回 [(起始行, 结束行, label 名)]。"""
    marks = []
    for pos, line in enumerate(lines):
        m = LABEL_RE.match(line)
        if m:
            marks.append((pos, m.group(1)))
    out = []
    for idx, (start, name) in enumerate(marks):
        end = marks[idx + 1][0] if idx + 1 < len(marks) else len(lines)
        out.append((start, end, name))
    return out


def _i_app(body):
    for line in body:
        if APPEND_RE.match(line):
            yield line


def _i_has(body, needle):
    return any(needle in line for line in _i_app(body))


def i_ok(body):
    """append 行含 inst.ks= 且不含 rd.live.check 即为安装项。"""
    return _i_has(body, "inst.ks=") and not _i_has(body, "rd.live.check")


def i_install(lines, blocks):
    """返回第一个安装项块；没有则返回 None。"""
    for blk in blocks:
        if i_ok(lines[blk[0] + 1:blk[1]]):
            return blk
    return None


def i_menu(line, product):
    """改写一条 menu label/title 行；无变化返回 None。"""
    text = line.rstrip("\r\n")
    m = MENU_RE.match(text)
    if not m:
        return None
    new = retitle(m.group(3), product)
    if new == m.group(3):
        return None
    return (m.group(1) + m.group(2) + new,
            (m.group(2) + m.group(3), m.group(2) + new))


def i_retitle(lines, product):
    """返回 (新行列表, [(旧文字, 新文字)])，保留行首 ^ 热键标记与行尾。

    MENU_RE 的 $ 停在该行换行符之前，匹配结果不含换行；改写行必须把原
    行尾接回去，否则 menu label 会与下一条 append 拼成一行，isolinux 解
    析器随即把安装参数整体读成菜单文字，装机直接失败。
    """
    out = list(lines)
    changes = []
    for pos, line in enumerate(lines):
        hit = i_menu(line, product)
        if hit:
            out[pos] = hit[0] + eol(line)
            changes.append(hit[1])
    return out, changes


def i_serial(line):
    """给一条 append 行补齐串口控制台；已有 console=ttyS0 时返回 None。

    只在行尾追加，原有参数顺序与字节不动：inst.ks=/inst.stage2= 的位置
    由底座与 mkksiso 共同决定，重排会让 stage2 定位失效。
    """
    text = line.rstrip("\r\n")
    serial_re, serial_arg = SERIAL[ARCH]
    if not APPEND_RE.match(text) or serial_re.search(text):
        return None
    return text + " " + serial_arg + eol(line), ("append", serial_arg)


def i_serial_all(lines):
    """返回 (新行列表, [变化])；逐条覆盖所有 append 行。"""
    out = list(lines)
    changes = []
    for pos, line in enumerate(lines):
        hit = i_serial(line)
        if hit:
            out[pos] = hit[0]
            changes.append(hit[1])
    return out, changes


def i_title(lines, blk, product):
    """取安装项块的菜单标题（品牌化后的文字）；没有则退回 label 名。"""
    for line in lines[blk[0] + 1:blk[1]]:
        m = MENU_RE.match(line)
        if m:
            return retitle(m.group(3), product)
    return blk[2]


def i_default(lines, name):
    """返回 (新行列表, 旧 default 行文本)；无 default 行时旧值为 None。"""
    new = f"default={name}"
    for pos, line in enumerate(lines):
        if DEF_RE.match(line):
            return lines[:pos] + [new + eol(line)] + lines[pos + 1:], \
                line.strip()
    return lines, None


def i_help(lines, product):
    """改写 text help ... endtext 内的底座品牌串。

    帮助正文在 BIOS 菜单里按 Tab/F1 直接显示，底座原文
    "installing openEuler 24.03-LTS-SP3." 会原样露给用户；只换产品名，
    缩进、换行与其余文字一字不动。
    """
    out = list(lines)
    changes = []
    inside = False
    for pos, line in enumerate(lines):
        was = inside
        inside = _help_track(line, inside)
        if not (was and inside):
            continue
        new, chg = _help_body(line, product)
        out[pos] = new
        if chg:
            changes.append(chg)
    return out, changes


def _help_track(line, inside):
    if HELP_RE.match(line):
        return True
    if ENDTEXT_RE.match(line):
        return False
    return inside


def _help_body(line, product):
    new = BASE_MSG.sub(product, line)
    if new == line:
        return new, None
    return new, (line.strip(), new.strip())


def is_label(line, name):
    """该行是否为 label 名为 name 的菜单项。"""
    hit = LABEL_RE.match(line)
    return bool(hit) and hit.group(1) == name


def label_row(lines, name):
    """label 名为 name 的行号；配方里缺该行时由 next 抛 StopIteration。"""
    return next(pos for pos, line in enumerate(lines) if is_label(line, name))


def mark_split(lines, blk):
    """menu default 标记的行号，按块内与块外分两组返回。

    块为 (起始行, 结束行, label 名)，两端都不含：起始行是 label 行，
    结束行属于下一个菜单项。两组的用途不同——块内决定「缺省项已经对
    了」，块外是底座把标记放错位置、必须删掉的那些。
    """
    lo, hi = blk[0], blk[1]
    inside, stray = [], []
    for pos, line in enumerate(lines):
        if not MDEF_RE.match(line):
            continue
        if lo < pos < hi:
            inside.append(pos)
        else:
            stray.append(pos)
    return inside, stray


def drop_rows(lines, rows):
    """按行号删除，其余行原样保留。"""
    gone = set(rows)
    return [line for pos, line in enumerate(lines) if pos not in gone]


def i_defmark(lines, blk):
    """把 menu default 标记挪到安装项块；无变化返回 (lines, None)。

    isolinux 的 preselected 条目由「菜单项上的 menu default 标记」决定，
    文件顶部的 `default vesamenu.c32` 只指定菜单模块，与条目无关。底座
    把该标记放在 check 上，BIOS 缺省就停在 "Test this media & install"：
    装机前先把整份 3.7 GB 介质校验一遍，CD-ROM 腿上这一遍把装机推到
    小时级。缺省项必须是含 inst.ks 且不含 rd.live.check 的安装项。

    底座只在块外放了标记、块内还没加，这时不能早返回：先删块外的，再
    往块内插一行，两件事都做完才算合规。
    """
    name = blk[2]
    inside, stray = mark_split(lines, blk)
    if inside and not stray:
        return lines, None
    out = drop_rows(lines, stray)
    if inside:
        return out, f"{name} (menu default)"
    idx = label_row(out, name)
    out.insert(idx + 1, "  menu default" + eol(out[idx]))
    return out, f"{name} (menu default)"


def i_mark(out, blk):
    if not any(MDEF_RE.match(line) for line in out):
        return out, None
    return i_defmark(out, blk)


def iso_tail(old, blk, title, mark):
    dflt = dmove(old, f"default={blk[2]}", title)
    return "；".join(x for x in (dflt, mark) if x) or None


def isolinux(lines, product, _variant):
    """isolinux 改写计划；缺安装项返回 None。"""
    blk = i_install(lines, i_blocks(lines))
    if blk is None:
        return None
    out, changes = i_retitle(lines, product)
    out, serial = i_serial_all(out)
    out, helps = i_help(out, product)
    out, wait = menu_wait(out, ISO_WAIT, True)
    changes += serial + helps + ([wait] if wait else [])
    title = i_title(lines, blk, product)
    out, old = i_default(out, blk[2])
    out, mark = i_mark(out, blk)
    return out, changes, iso_tail(old, blk, title, mark)


def detect(lines):
    """按行首标记判别配置方言；都不像则返回 None。"""
    if any(GRUB_RE.match(line) for line in lines):
        return grub
    if any(ISOLINUX_HINT.match(line) for line in lines):
        return isolinux
    return None


def b_parts(product):
    """把产品名拆成 (名称, 版本, 名称-版本)；无版本时后两项退化为原名。"""
    name, _, ver = product.rpartition(" ")
    if not name or not ver[:1].isdigit():
        return product, "", product
    return name, ver, f"{name}-{ver}"


def t_named(value: str, brand: tuple) -> str:
    """family/short：底座名换成本产品名，已带本产品名的副本原样保留。"""
    return brand[0] if BASE_NAME.search(value) else value


def t_name(value: str, brand: tuple) -> str:
    """name：底座前缀的取短名，其余底座名取产品名。"""
    if not BASE_NAME.search(value):
        return value
    return brand[2] if value.lower().startswith("openeuler-") else brand[0]


def _fallback(new: str, old: str) -> str:
    return new or old


def t_val(key: str, value: str, brand: tuple) -> str:
    """返回品牌键改写后的值；非品牌键或已合规时原样返回。"""
    _name, ver, _slug, variant = brand
    if key == "version":
        return _fallback(ver, value)
    if key == "variant":
        return _fallback(variant, value)
    if key in ("family", "short"):
        return t_named(value, brand)
    if key == "name":
        return t_name(value, brand)
    return value


def t_key(line, sec, brand):
    """改写一条 .treeinfo 键值行；无变化返回 None。"""
    text = line.rstrip("\r\n")
    m = TREE_KEY.match(text)
    if not m:
        return None
    key = m.group(2).lower()
    val = m.group(4)
    tail = val[len(val.rstrip()):]
    new = t_val(key, val.rstrip(), brand)
    if new == val.rstrip():
        return None
    body = m.group(1) + m.group(2) + m.group(3) + new + tail
    return body + eol(line), (f"{sec}.{key}={val.rstrip()}", new)


def t_plan(lines, product, variant):
    """只改 general/release/product 段的品牌键，段名与其余行原样保留。"""
    brand = (*b_parts(product), variant)
    sec = ""
    out = list(lines)
    changes = []
    for pos, line in enumerate(lines):
        m = SECT_RE.match(line)
        if m:
            sec = m.group(1).strip().lower()
            continue
        if sec not in TREE_SEC:
            continue
        hit = t_key(line, sec, brand)
        if hit:
            out[pos] = hit[0]
            changes.append(hit[1])
    return out, changes, None


def bm_plan(lines, product, _variant):
    """只替换 boot.msg 里明确的底座品牌串，行序与版面不动。"""
    text = "".join(lines)
    hits = BASE_MSG.findall(text)
    if not hits:
        return list(lines), [], None
    out = BASE_MSG.sub(product, text)
    return out.splitlines(True), [(hit, product) for hit in hits], None


def d_plan(lines, product, _variant):
    """只改 .discinfo 的发行版名行（第二行），时间戳与架构行原样保留。

    该文件四行固定为「时间戳 / 发行版 / 架构 / 变体」，行序是 anaconda 的
    读取契约，因此不按内容搜行、直接落在第二行；不以 openEuler 开头的
    第二行原样返回，避免把非底座介质误改成产品名。
    """
    if len(lines) < 2:
        return list(lines), [], None
    text = lines[1].rstrip("\r\n")
    if not BASE_NAME.search(text):
        return list(lines), [], None
    out = list(lines)
    out[1] = product + eol(lines[1])
    return out, [(text, product)], None


def dialect(path, lines):
    """按文件名后缀分派介质类型，其余回落到引导配置方言判别。

    后缀而非全等：回读校验把提取副本命名为 verify.<原名>，全等匹配会
    让数据文件在幂等断言处退化成「无法识别」。
    """
    name = path.name
    if name.endswith(".treeinfo"):
        return t_plan
    if name.endswith(".discinfo"):
        return d_plan
    if name.endswith("boot.msg"):
        return bm_plan
    return detect(lines)


def report(path, changes, dchg):
    """每个变化向 stderr 打一行。"""
    for old, new in changes:
        print(f"cfg_brand: {path}: {old} -> {new}", file=sys.stderr)
    if dchg:
        print(f"cfg_brand: {path}: default -> {dchg}", file=sys.stderr)


def guard(path, text):
    """返回白名单外的底座字样行；空列表即品牌面已收干净。"""
    hits = []
    for no, line in enumerate(text.splitlines(), 1):
        if not LEAK.search(line):
            continue
        if any(pat.search(line) for pat in ALLOW):
            continue
        hits.append(f"{path}:{no}: {line.strip()}")
    return hits


def _bad_leaks(leaks):
    for item in leaks:
        print(f"cfg_brand: 底座字样残留 {item}", file=sys.stderr)


def apply(path, raw, product, variant):
    """生成改写计划；确有变化才写回。"""
    plan = dialect(path, raw.splitlines(keepends=True))
    if plan is None:
        print(f"cfg_brand: {path}: 无法识别引导配置或缺少 inst.ks 安装项",
              file=sys.stderr)
        return BAD
    result = plan(raw.splitlines(keepends=True), product, variant)
    if result is None:
        print(f"cfg_brand: {path}: 缺少含 inst.ks 且不含 rd.live.check 的"
              "安装项", file=sys.stderr)
        return BAD
    out, changes, dchg = result
    text = "".join(out)
    leaks = guard(path, text)
    if leaks:
        _bad_leaks(leaks)
        return BAD
    if text == raw:
        return SAME
    report(path, changes, dchg)
    path.write_bytes(text.encode("utf-8"))
    return OK


def flag(arg, name, argv, pos):
    """取 --name 的值：分隔与等号两种写法都接受，缺参按用法错误抛出。"""
    if arg != name:
        return arg.split("=", 1)[1]
    if pos + 1 >= len(argv):
        raise ValueError(f"{name} 缺少参数")
    return argv[pos + 1]


def opt_of(arg):
    """返回匹配的长选项名；普通参数返回 None，未知短横参数抛用法错误。"""
    for name in ("--product", "--variant", "--arch"):
        if arg == name or arg.startswith(name + "="):
            return name
    if arg.startswith("-"):
        raise ValueError(f"未知参数: {arg}")
    return None


def _collect_argv(argv):
    """收集长选项与位置参数；已识别的选项取值一并归一。"""
    got = {"--product": None, "--variant": "", "--arch": "x86_64"}
    files = []
    pos = 0
    while pos < len(argv):
        arg = argv[pos]
        name = opt_of(arg)
        if name is None:
            files.append(arg)
            pos += 1
            continue
        got[name] = flag(arg, name, argv, pos)
        pos += 2 if arg == name else 1
    return got, files


def _validate(got, files):
    """校验必选项与架构，返回 (product, variant, arch, path)。"""
    if not got["--product"] or len(files) != 1:
        raise ValueError("需要 --product 与唯一 FILE")
    if got["--arch"] not in SERIAL:
        raise ValueError(f"不支持的架构: {got['--arch']}")
    return got["--product"], got["--variant"], got["--arch"], files[0]


def parse(argv):
    """解析 CLI；返回 (product, variant, arch, path)，--help 返回四个 None。"""
    if any(arg in ("-h", "--help") for arg in argv):
        return None, None, None, None
    got, files = _collect_argv(argv)
    return _validate(got, files)


def main(argv):
    global ARCH
    try:
        product, variant, ARCH, name = parse(argv)
    except ValueError as exc:
        print(f"cfg_brand: {exc}", file=sys.stderr)
        print(USAGE, file=sys.stderr)
        return ERR
    if product is None:
        print(USAGE)
        return OK
    path = Path(name)
    try:
        raw = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        print(f"cfg_brand: {exc}", file=sys.stderr)
        return BAD
    return apply(path, raw, product, variant)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
