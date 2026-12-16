#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# isohybrid_sync.py — isohybrid 介质三元一致性检查与修复
#
# isohybrid 介质把同一份引导镜像登记在多处：
#   1. El Torito 引导目录（LBA 17 引导记录 → 目录块 → platform 条目，逻辑
#      块号为 2048 字节单位，扇区数为 512 字节单位）；BIOS 腿取 platform
#      0x00，UEFI 腿取 0xEF；
#   2. MBR 分区表（偏移 446 起 4 项，type 0xEF，512 字节单位）；
#   3. GPT 分区表（条目名 ISOHybrid1，512 字节单位）。
# 固件以 USB 盘方式启动时按分区表定位 ESP，只有三者指向同一段扇区才能
# 引导。用 xorriso/mkksiso 重新排布镜像后 El Torito 条目的逻辑块号会前移，
# 而 MBR/GPT 里的扇区号仍是旧值，形成静默错位：固件按分区表读到的是机器
# 码而非 FAT 卷，引导失败且无任何提示，只会在超时后静默回落到 BootOrder
# 首位（0.0.3 实机故障根因）。CI 以 -cdrom 走 El Torito 路径，结构性覆盖
# 不到这一层，故此处以独立门禁把三元一致性显式化。
#
# BIOS 腿另有第四处：isolinux.bin 偏移 8 起的 boot info table（bi_pvd、
# bi_file、bi_length、bi_csum）。isolinux 靠它定位自身、配置与内核，
# bi_file 以 2048 字节为单位且必须等于 El Torito 条目块号，bi_csum 是 64
# 字节起全部双字的小端累加。重排镜像只搬动条目而不会改写这张表；表一旦
# 陈旧，isolinux 找不到自己的配置，只往 VGA 报错，串口一个字都没有，BIOS
# 腿的现场就只剩空日志。故 BIOS 条目存在时一并断言，且可直接就地修正。
#
# 本工具以 El Torito 条目为唯一真值：--check 只判定，--sync 改写 MBR 与
# GPT 并重算 GPT 头 CRC，必要时同步改写 boot info table。备份 GPT 不处理
# ——isohybrid 介质按镜像尺寸截断，备份头位置无意义（sgdisk -v 已报
# invalid backup GPT header）。
#
# 纯 UEFI 介质不适用：底座 openEuler-24.03-LTS-SP3-netinst-aarch64-dvd.iso
# 系统区无 0x55AA 签名、LBA1 无 GPT 头，引导目录校验头平台 ID 为 0xEF 且
# 只有一条 UEFI 条目（实测 LBA 44 处的引导目录），即上游从未为 aarch64
# 提供分区表。此类介质没有 BIOS 腿，也没有任何可对齐的分区项；把「分区表
# 不存在」判成错位会让 mkksiso 依底座重建的每一份 aarch64 镜像必然失败
# （run 44658410649）。故无 BIOS 条目且 MBR/GPT 均缺失时判 uefi-only 并
# 以 0 退出；只要分区表存在任意一项，仍按三元一致判错位。
#
# 用法：isohybrid_sync.py [--check|--sync] ISO
# 退出码：0 一致或纯 UEFI 介质；1 不一致；2 用法或读取错误；77 非 El Torito 镜像（不适用）。
#
# Author: Liren Wang <wangliren@spharx.cn>
# Version: 0.0.5
# ===========================================================================

from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

BLK = 2048
SECT = 512
TORITO_LBA = 17
MBR_TABLE = 446
SLOT = 16
GPT_HDR_SECT = 1
GPT_HEAD = 92
BIOS_TYPE = 0x00
EFI_TYPE = 0xEF
SECTIONS = (0x90, 0x91)
ENTRY = 0x88
MAGIC = b"EL TORITO SPECIFICATION"
GPT_MAGIC = b"EFI PART"
PVD_LBA = 16
BIP = 8
BIP_LEN = 32
BIP_SUM = 64
BIP_MAX = 8 << 20
ISOLINUX = 0xFB
CAT_OFF = 32
REC_LEN = 32

OK = 0
BAD = 1
ERR = 2
SKIP = 77

USAGE = "用法: isohybrid_sync.py [--check|--sync] ISO"
PLATFORMS = {BIOS_TYPE: "bios", EFI_TYPE: "efi"}
EMPTY_ENTRY = b"\0" * 16
GPT_NAME = "ISOHybrid1"
VERDICTS = {True: ("fixed", OK), False: ("broken", BAD)}


class ReadError(Exception):
    pass


def read_at(fh, off, size):
    fh.seek(off)
    buf = fh.read(size)
    if len(buf) != size:
        raise ReadError(f"偏移 {off} 读取 {size} 字节失败")
    return buf


def write_at(fh, off, buf):
    fh.seek(off)
    fh.write(buf)
    fh.flush()


def torito_entries(fh):
    """返回 {"bios": (lba, sectors), "efi": (lba, sectors)}；非 El Torito 返回 None。

    目录里两种平台各取首个可引导条目。platform 0x00 的条目缺失是合法的
    （纯 UEFI 介质），调用方自行决定是否要求。
    """
    br = read_at(fh, TORITO_LBA * BLK, BLK)
    if MAGIC not in br[:40]:
        return None
    cat = struct.unpack_from("<I", br, 71)[0]
    return parse_catalog(read_at(fh, cat * BLK, BLK))


def entry_pair(rec):
    """条目记录中的 LBA（偏移 8）与扇区数（偏移 6）。"""
    return (struct.unpack_from("<I", rec, 8)[0],
            struct.unpack_from("<H", rec, 6)[0])


def entry_of(rec, plat):
    """可引导条目归入其平台键；节头、非条目或其他平台返回 None。"""
    if all((rec[0] == ENTRY, plat in PLATFORMS)):
        return PLATFORMS[plat], entry_pair(rec)
    return None


def parse_catalog(blk):
    """解析引导目录块：节头更新当前平台，各平台只记首个可引导条目。"""
    plat = struct.unpack_from("<B", blk, 1)[0]
    found = {}
    for pos in range(CAT_OFF, BLK - REC_LEN + 1, REC_LEN):
        rec = blk[pos:pos + REC_LEN]
        if rec[0] in SECTIONS:
            plat = rec[1]
        entry = entry_of(rec, plat)
        if entry:
            found.setdefault(*entry)
    return found


def bip_read(fh, lba):
    """读引导镜像的 isolinux boot info table。

    返回 (bi_pvd, bi_file, bi_length, bi_csum, 镜像字节)；镜像没有
    isolinux 签名（偏移 64 的 0xFB）或不具备合理长度时返回 None。
    bi_length 来自表本身，越界值直接判为非 isolinux，避免按垃圾长度读盘。
    """
    head = read_at(fh, lba * BLK, BIP + BIP_LEN)
    pvd, file, length, csum = struct.unpack_from("<IIII", head, BIP)
    if not BIP_SUM < length <= BIP_MAX:
        return None
    img = read_at(fh, lba * BLK, length)
    if img[BIP_SUM] != ISOLINUX:
        return None
    return pvd, file, length, csum, img


def bip_sum(img):
    """bi_csum：镜像 64 字节起全部双字的小端累加，模 2^32。

    校验和字段自身位于偏移 20，落在累加区间之前，无需清零。
    """
    n = (len(img) - BIP_SUM) & ~3
    return sum(struct.unpack_from(f"<{n // 4}I", img, BIP_SUM)) & 0xFFFFFFFF


def bip_ok(tab, lba):
    """boot info table 与本条目块号自洽：PVD=16、bi_file=条目块号、校验和相符。"""
    pvd, file, _, csum, img = tab
    return all((pvd == PVD_LBA, file == lba, csum == bip_sum(img)))


def mbr_slot(fh):
    """返回 (索引, start, size, type)；无 0xEF 项返回 None。"""
    mbr = read_at(fh, 0, SECT)
    for idx in range(4):
        off = MBR_TABLE + idx * SLOT
        if mbr[off + 4] == EFI_TYPE:
            return (idx, *struct.unpack_from("<II", mbr, off + 8))
    return None


def gpt_table(fh):
    """返回 (header, table, 条目数, 条目大小)；无 GPT 返回 None。"""
    hdr = read_at(fh, GPT_HDR_SECT * SECT, GPT_HEAD)
    if hdr[:8] != GPT_MAGIC:
        return None
    ent_lba, num, size = struct.unpack_from("<QII", hdr, 72)
    table = read_at(fh, ent_lba * SECT, num * size)
    return hdr, table, num, size


def gpt_row(idx, size, table):
    """解析一条 GPT 条目为 (索引, first, last, 名称)；空条目返回 None。"""
    rec = table[idx * size:(idx + 1) * size]
    if rec[:16] == EMPTY_ENTRY:
        return None
    first, last = struct.unpack_from("<QQ", rec, 32)
    name = rec[56:size].decode("utf-16-le", "ignore").split("\0")[0]
    return idx, first, last, name


def gpt_span(table, num, size):
    """按条目名 ISOHybrid1 返回 (索引, first, last)；缺失则退回长度匹配。"""
    rows = map(lambda idx: gpt_row(idx, size, table), range(num))
    for row in filter(None, rows):
        if row[3] == GPT_NAME:
            return row[:3]
    return None


def patch_mbr(fh, start, size):
    mbr = bytearray(read_at(fh, 0, SECT))
    off = MBR_TABLE + mbr_slot(fh)[0] * SLOT
    struct.pack_into("<II", mbr, off + 8, start, size)
    write_at(fh, 0, mbr)


def patch_gpt(fh, start, size):
    hdr, table, num, esz = gpt_table(fh)
    idx, _, _ = gpt_span(table, num, esz)
    buf = bytearray(table)
    struct.pack_into("<QQ", buf, idx * esz + 32, start, start + size - 1)
    write_at(fh, struct.unpack_from("<Q", hdr, 72)[0] * SECT, buf)
    head = bytearray(hdr)
    struct.pack_into("<I", head, 88, zlib.crc32(bytes(buf)) & 0xFFFFFFFF)
    struct.pack_into("<I", head, 16, 0)
    struct.pack_into("<I", head, 16, zlib.crc32(bytes(head)) & 0xFFFFFFFF)
    write_at(fh, GPT_HDR_SECT * SECT, head)


def patch_bip(fh, lba, tab):
    """把 boot info table 的 bi_file 改成本条目块号并重算 bi_csum。"""
    _, _, _, _, img = tab
    buf = bytearray(img)
    struct.pack_into("<I", buf, BIP + 4, lba)
    struct.pack_into("<I", buf, BIP + 12, bip_sum(bytes(buf)))
    write_at(fh, lba * BLK, buf)


def too_small(fh):
    fh.seek(0, 2)
    return fh.tell() < (TORITO_LBA + 2) * BLK


def _gpt_span_of(gpt):
    return gpt_span(gpt[1], gpt[2], gpt[3]) if gpt else None


def _bip_of(fh, ent):
    return bip_read(fh, ent["bios"][0]) if "bios" in ent else None


def survey_media(fh, ent):
    """读取分区表与 boot info，汇总成一份介质签名。"""
    mbr = mbr_slot(fh)
    gpt = gpt_table(fh)
    span = _gpt_span_of(gpt)
    bip = _bip_of(fh, ent)
    return {"lba": ent["efi"][0], "size": ent["efi"][1], "mbr": mbr,
            "gpt": span, "bios": ent.get("bios"), "bip": bip}


def survey(fh):
    if too_small(fh):
        return None
    ent = torito_entries(fh)
    if not ent or "efi" not in ent:
        return None
    return survey_media(fh, ent)


def _rep_mbr(sig):
    if sig["mbr"]:
        idx, start, size = sig["mbr"]
        print(f"mbr: slot={idx + 1} start={start} size={size}")


def _rep_gpt(sig):
    if sig["gpt"]:
        idx, first, last = sig["gpt"]
        print(f"gpt: slot={idx + 1} first={first} last={last}")


def _bip_state(tab, lba):
    return {True: "ok", False: "stale"}[bip_ok(tab, lba)]


def _rep_bios(sig):
    if not sig["bios"]:
        print("bios: absent")
        return
    lba, sectors = sig["bios"]
    if not sig["bip"]:
        print(f"bios: lba2048={lba} sectors512={sectors} bootinfo=none")
        return
    pvd, file, length, csum, _ = sig["bip"]
    print(f"bios: lba2048={lba} sectors512={sectors} bi_pvd={pvd} "
          f"bi_file={file} bi_length={length} bi_csum=0x{csum:08x} "
          f"bootinfo={_bip_state(sig['bip'], lba)}")


def report(sig):
    print(f"torito: lba2048={sig['lba']} sectors512={sig['size']} "
          f"lba512={sig['lba'] * (BLK // SECT)}")
    _rep_mbr(sig)
    _rep_gpt(sig)
    _rep_bios(sig)


def _mbr_ok(sig, want, want_size):
    return all((sig["mbr"][1] == want, sig["mbr"][2] == want_size))


def _gpt_ok(sig, want, want_size):
    return all((sig["gpt"][1] == want,
                sig["gpt"][2] - sig["gpt"][1] + 1 == want_size))


def _bip_stale(sig):
    bios, bip = sig["bios"], sig["bip"]
    if not all((bios, bip)):
        return False
    return not bip_ok(bip, bios[0])


def want_range(sig):
    """El Torito 条目对应的 512 字节起始扇区与扇区数。"""
    return sig["lba"] * (BLK // SECT), sig["size"]


def aligned(sig):
    if not all((sig["mbr"], sig["gpt"])):
        return False
    want, want_size = want_range(sig)
    return all((_mbr_ok(sig, want, want_size),
                _gpt_ok(sig, want, want_size),
                not _bip_stale(sig)))


def uefi_only(sig):
    """纯 UEFI 介质：无 BIOS 腿且从未登记 MBR/GPT，没有可对齐的对象。"""
    return not any((sig["bios"], sig["mbr"], sig["gpt"]))


def _verdict(sig):
    """无需修复时的收场状态；需继续处理返回 (None, None)。"""
    if uefi_only(sig):
        return "uefi-only", OK
    if aligned(sig):
        return "ok", OK
    if not all((sig["mbr"], sig["gpt"])):
        return "mismatch", BAD
    return None, None


def _screen(fh):
    """先出勘察报告；判不下去时直接给收场码，能修才把签名交回调用方。"""
    sig = survey(fh)
    if sig is None:
        return None, SKIP
    report(sig)
    word, code = _verdict(sig)
    if word is None:
        return sig, None
    print(f"status: {word}")
    return None, code


def _fix_mbr(fh, sig, want):
    if _mbr_ok(sig, want, sig["size"]):
        return None
    patch_mbr(fh, want, sig["size"])
    return "mbr"


def _fix_gpt(fh, sig, want):
    if _gpt_ok(sig, want, sig["size"]):
        return None
    patch_gpt(fh, want, sig["size"])
    return "gpt"


def _fix_bip(fh, sig):
    if not _bip_stale(sig):
        return None
    patch_bip(fh, sig["bios"][0], sig["bip"])
    return "bootinfo"


def _patch(fh, sig, want):
    """MBR、GPT、boot info 三处各判各的，只动对不上的那几处。"""
    return list(filter(None, (_fix_mbr(fh, sig, want),
                              _fix_gpt(fh, sig, want),
                              _fix_bip(fh, sig))))


def sync(path):
    with path.open("rb+") as fh:
        sig, early = _screen(fh)
        if early is not None:
            return early
        want, size = want_range(sig)
        notes = "+".join(_patch(fh, sig, want))
        print(f"sync: {notes} -> start={want} size={size}")
        done = survey(fh)
        report(done)
        word, code = VERDICTS[aligned(done)]
        print(f"status: {word}")
        return code


def check(path):
    with path.open("rb") as fh:
        _, early = _screen(fh)
        if early is not None:
            return early
        print("status: mismatch")
        return BAD


MODES = {"--sync": sync, "--check": check}
HELP = ("-h", "--help")


def run_mode(mode, args):
    if len(args) != 1:
        print(USAGE, file=sys.stderr)
        return ERR
    path = Path(args[0])
    if not path.is_file():
        print(f"isohybrid_sync: 不是文件: {path}", file=sys.stderr)
        return ERR
    try:
        return mode(path)
    except ReadError as exc:
        print(f"isohybrid_sync: {exc}", file=sys.stderr)
        return ERR


def main(argv):
    mode = check
    args = []
    for arg in argv:
        if arg in MODES:
            mode = MODES[arg]
        elif arg in HELP:
            print(USAGE)
            return OK
        elif arg.startswith("-"):
            print(f"isohybrid_sync: 未知参数 {arg}", file=sys.stderr)
            return ERR
        else:
            args.append(arg)
    return run_mode(mode, args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
