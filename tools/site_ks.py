#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# site_ks.py — 站点介质派生：把产品配方改写成保留既有系统的配方
#
# 产品 ISO 的分区策略是 clearpart --all，整盘归 AirymaxOS，发行物语义
# 正确；装机现场已有别的系统时，需要的是「同一份字节、只改分区作用域」。
# 本工具从产品 ISO 取出 /ks.cfg，把整盘分区段换成显式 --onpart 绑定，
# 并在收尾命令前追加站点收尾段（登录密钥与无线配置）。
#
# 本工具只做配方变换，不碰 ISO。介质重建、三元对齐与校验块注入由
# scripts/site-iso.sh 调用 lib/iso_post.sh 完成，与主线构建共用同一条
# 后处理链，避免两条腿对「可引导」的口径漂移。
#
# 盘名与分区号是显式输入，不由安装器猜：--probe 时才用 lsblk 核对现场，
# CI 侧没有真实磁盘，故默认不探测。
#
# 退出码：0 成功；5 参数、内容或落点不满足。
#
# Author: Liren Wang <wangliren@spharx.cn>
# Version: 0.0.5
# ===========================================================================

from __future__ import annotations

import argparse
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from lint_common import line_head, or_else, require

DISTRO = Path(__file__).resolve().parents[1]
EINVAL = 5
EXPECT = {"esp": "vfat", "boot": "ext4", "swap": "swap", "root": "ext4"}
ROLES = tuple(EXPECT)


@dataclass(frozen=True)
class Site:
    """站点派生参数。分区号允许写成 p3，也允许写成完整节点名。"""

    disk: str
    esp: str
    boot: str
    swap: str
    root: str
    key: str
    ifcfg: str
    psk: str
    ssid: str


def bare(disk: str, part: str) -> str:
    """配方里写裸设备名：与 anaconda 既有站点配方同形，不引入新写法。"""
    return part if part.startswith("/dev/") else f"{disk}{part}"


def node(disk: str, part: str) -> str:
    return part if part.startswith("/dev/") else f"/dev/{disk}{part}"


def part_block(site: Site) -> str:
    esp = bare(site.disk, site.esp)
    boot = bare(site.disk, site.boot)
    swap = bare(site.disk, site.swap)
    root = bare(site.disk, site.root)
    return "\n".join([
        f"ignoredisk --only-use={site.disk}",
        "clearpart --none",
        f'part swap --fstype="swap" --onpart={swap}',
        f'part /boot/efi --fstype="efi" --onpart={esp} '
        '--fsoptions="defaults,uid=0,gid=0,umask=077,shortname=winnt"',
        f'part / --fstype="ext4" --onpart={root} --label=airymax-root',
        f'part /boot --fstype="ext4" --onpart={boot}',
    ])


def site_block(site: Site) -> str:
    key = Path(site.key).read_text(encoding="utf-8").strip()
    ifcfg = Path(site.ifcfg).read_text(encoding="utf-8").rstrip("\n")
    psk = Path(site.psk).read_text(encoding="utf-8").strip()
    cfg = "/etc/sysconfig/network-scripts"
    return "\n".join([
        "# ---- 站点收尾（site_ks.py 派生，产品 ISO 不含本段）----",
        "%post --log=/root/airymax-site.log",
        "set -eu",
        "cfg=" + cfg,
        "auth=/home/amuser/.ssh",
        'install -d -m 0700 -o amuser -g amuser "${auth}"',
        'cat > "${auth}/authorized_keys" <<\'AIRYMAX_SITE_KEY\'',
        key,
        "AIRYMAX_SITE_KEY",
        'chmod 0600 "${auth}/authorized_keys"',
        'chown -R amuser:amuser "${auth}"',
        "if command -v restorecon >/dev/null 2>&1; then",
        '  restorecon -R "${auth}"',
        "fi",
        f'cat > "${{cfg}}/ifcfg-{site.ssid}" <<\'AIRYMAX_SITE_IFCFG\'',
        ifcfg,
        "AIRYMAX_SITE_IFCFG",
        f'chmod 0644 "${{cfg}}/ifcfg-{site.ssid}"',
        f'cat > "${{cfg}}/keys-{site.ssid}" <<\'AIRYMAX_SITE_PSK\'',
        psk,
        "AIRYMAX_SITE_PSK",
        f'chmod 0600 "${{cfg}}/keys-{site.ssid}"',
        "%end",
    ])


def sk_head(raw: str) -> str | None:
    """非空非注释行的首词；空行与整行注释返回 None。"""
    return line_head(raw) or None


def end_before(lines: list[str], start: int, num: int) -> int | None:
    """num 之前已见的最后一个 %end 行号；%pre 尚未收尾时返回 None。"""
    found = None
    for idx in range(start + 1, num):
        if lines[idx].strip() == "%end":
            found = idx
    return found


def writes(lines: list[str], start: int, num: int, path: str) -> bool:
    """%pre 正文是否写出 path：已收尾的段看到 %end 为止，否则看到 include 行前。"""
    end = end_before(lines, start, num)
    return path in "\n".join(lines[start:end if end is not None else num])


def lead_comment(lines: list[str], start: int) -> int:
    """把紧贴 %pre 的注释行并入段首，返回新的起始行号。"""
    while start > 0 and lines[start - 1].lstrip().startswith("#"):
        start -= 1
    return start


def _pre_hit(raw: str, lines: list[str], start: int | None,
             num: int) -> bool:
    if start is None:
        return False
    path = raw.strip().split(None, 1)[-1]
    return writes(lines, start, num, path)


def pre_include(lines: list[str]) -> tuple[int, int] | None:
    """找第一处「最近 %pre 正文写出该 %include 片段」的 (起点, 末点)。"""
    start = None
    for num, raw in enumerate(lines):
        word = sk_head(raw)
        if word == "%pre":
            start = num
            continue
        if word != "%include":
            continue
        if _pre_hit(raw, lines, start, num):
            return start, num
    return None


def include_span(lines: list[str]) -> tuple[int, int]:
    """定位「%pre 选盘 + %include 片段」段，返回首末行号。

    产品配方把存储布局交给 %pre 依现场选盘生成（D-32），站点派生必须把
    整段换掉：站点机的分区由 --onpart 显式绑定，不能再让脚本挑盘。只认
    %pre 正文确实写出该文件的情形，避免误删有别的用途的 %pre。

    判定拆成两个独立问题：哪一段 %pre 在前（pre_include 的 start），以及
    那一段正文有没有写出这个文件（writes）。原先三件事挤在一个循环里——
    顺扫时要同时维护「当前段起点」与「本段是否已收尾」，两者在 %pre、%end、
    %include 三种行上互相牵制，多认一种写法就要多压一层分支。

    紧贴 %pre 的注释属于该段：它们解释的是选盘规则，留在派生配方里会描述
    一段已经不存在的逻辑。
    """
    span = pre_include(lines)
    require(span is not None, "产品配方缺少 %pre 选盘段与 %include 引用")
    start, num = span
    return lead_comment(lines, start), num


def adjust_boot(line: str, disk: str) -> str:
    """bootloader 行补 MBR 引导盘参数；其余行原样返回。"""
    head = line.strip()
    if head.startswith("bootloader ") and "--boot-drive" not in head:
        return f"{line} --location=mbr --boot-drive={disk}"
    return line


def transform(text: str, site: Site) -> str:
    """把选盘段换成显式绑定，并在收尾命令前插入站点段。

    bootloader 行补 --location=mbr --boot-drive：BIOS 侧写 MBR、EFI 侧仍写
    自身 ESP，与既有系统各用各的引导目录。
    """
    lines = text.splitlines()
    first, last = include_span(lines)
    out: list[str] = []
    for num, line in enumerate(lines):
        if num == first:
            out.append(part_block(site))
        if first <= num <= last:
            continue
        if line.strip() == "reboot":
            out.extend([site_block(site), ""])
        out.append(adjust_boot(line, site.disk))
    return "\n".join(out) + "\n"


def probe(path: str) -> tuple[str, str]:
    res = subprocess.run(["lsblk", "-dno", "FSTYPE,TYPE", path],
                         capture_output=True, text=True)
    require(res.returncode == 0, f"lsblk {path} 失败: {res.stderr.strip()}")
    fields = res.stdout.split()
    return tuple((fields + ["", ""])[:2])


def check_media(site: Site) -> None:
    """装机现场核对：分区必须存在且类型与站点配方将要写入的一致。

    生成期核对比装机期失败便宜得多——后者要等一个完整安装事务跑完。
    """
    for role in ROLES:
        path = node(site.disk, getattr(site, role))
        fstype, kind = probe(path)
        require(kind == "part",
                f"{path} 不是分区（type={or_else(kind, 'unknown')}）")
        want = EXPECT[role]
        if role == "esp":
            require(fstype == want,
                    f"{path} fstype={or_else(fstype, 'none')}，期望 {want}")
        else:
            require(fstype in (want, ""),
                    f"{path} fstype={fstype}，期望 {want} 或空")


def read_ks(iso: Path, work: Path) -> str:
    out = work / "product.ks"
    res = subprocess.run(["xorriso", "-osirrox", "on", "-indev", str(iso),
                          "-extract", "/ks.cfg", str(out)],
                         capture_output=True, text=True)
    # xorriso 用 32 报告 SORRY 级问题（混合镜像的 MBR/GPT 项越过文件末尾），
    # 但文件本身已完整落地，此时内容才是判据，不看返回码。
    require(out.is_file(),
            f"提取 /ks.cfg 失败: {or_else(res.stderr, res.stdout).strip()}")
    return out.read_text(encoding="utf-8")


def in_tree(path: Path) -> bool:
    try:
        path.resolve().relative_to(DISTRO)
    except ValueError:
        return False
    return True


def parse(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        prog="site_ks.py", description="生成保留既有系统的站点配方")
    ap.add_argument("--iso", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--work", required=True, type=Path)
    ap.add_argument("--disk", required=True)
    for role in ROLES:
        ap.add_argument(f"--{role}", required=True)
    ap.add_argument("--key", required=True)
    ap.add_argument("--ifcfg", required=True)
    ap.add_argument("--psk", required=True)
    ap.add_argument("--ssid", default="")
    ap.add_argument("--lint", default="")
    ap.add_argument("--probe", action="store_true")
    return ap.parse_args(argv)


def run_lint(script: str, ks: Path) -> None:
    """执行外部静态校验脚本并核对返回码。"""
    res = subprocess.run([sys.executable, script, str(ks)],
                         capture_output=True, text=True)
    require(res.returncode == 0,
            f"派生配方未通过静态校验:\n{res.stdout}{res.stderr}")


def lint(script: str, ks: Path) -> None:
    """按需运行外部静态校验；未指定脚本则跳过。"""
    if script:
        run_lint(script, ks)


def build_site(args: argparse.Namespace) -> Site:
    """把命令行参数组装成站点派生配置。"""
    ssid = or_else(args.ssid,
                   Path(args.ifcfg).name.removeprefix("ifcfg-"))
    return Site(args.disk, args.esp, args.boot, args.swap, args.root,
                args.key, args.ifcfg, args.psk, ssid)


def write_site(args: argparse.Namespace) -> None:
    """核对输入与落点，执行配方变换并写出站点配方。"""
    require(not in_tree(args.out), f"产物不得落在源码区: {args.out}")
    require(args.iso.is_file(), f"输入 ISO 不存在: {args.iso}")
    site = build_site(args)
    if args.probe:
        check_media(site)
    args.work.mkdir(parents=True, exist_ok=True)
    text = transform(read_ks(args.iso, args.work), site)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")
    lint(args.lint, args.out)


def main(argv: list[str]) -> int:
    args = parse(argv)
    try:
        write_site(args)
    except (OSError, ValueError) as err:
        print(f"site_ks: {err}", file=sys.stderr)
        return EINVAL
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
