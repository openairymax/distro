#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# test_build_desktop.py — scripts/build-desktop.sh 契约回归测试
#
# 桌面镜像的离线仓库是安装闭包的唯一来源：缺少发行版标识、内核或其
# core/modules 子包时，kickstart 的包组与 %post 校验必然失败。这里以
# PATH 沙箱替代镜像与仓库工具，逐项破坏前提，验证退出码、载荷布局、
# group 元数据与 ISO 回读一致性。
#
# Author: Liren Wang <wangliren@spharx.cn>
# Version: 0.0.5
# ===========================================================================

import gzip
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import fakes

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "build-desktop.sh"
DISTRO = SCRIPT.parent.parent
LIB = DISTRO / "scripts" / "lib" / "closure.sh"
BASH = shutil.which("bash") or "/bin/bash"
KS = DISTRO / "kickstart" / "airymaxos-workstation.ks"
COMPS = DISTRO / "comps" / "airymaxos-comps.xml"
MIRROR_LIST = DISTRO / "repo" / "mirrors.list"
MANIFEST = DISTRO / "firmware" / "fw-manifest.txt"
APP_OFF = 16 * 2048 + 883

VERSION = fakes.osrel("VERSION_ID")
ISO_NAME = f"airymaxos-{VERSION}-x86_64.iso"

CLOSURE = (
    f"airymaxos-release-{VERSION}-1.noarch.rpm",
    f"airymaxos-system-{VERSION}-1.noarch.rpm",
    f"airymaxos-firmware-{VERSION}-1.noarch.rpm",
    "airymaxos-kernel-6.6.0-1.x86_64.rpm",
    "airymaxos-kernel-core-6.6.0-1.x86_64.rpm",
    "airymaxos-kernel-modules-6.6.0-1.x86_64.rpm",
    # 配方显式安装、不在任何组里的自建包：制作与装机都必经它，载荷里必须在。
    "airymaxos-kernel-devel-6.6.0-1.x86_64.rpm",
)


def comps_pkgs():
    root = ET.parse(COMPS).getroot()
    return {node.text.strip() for node in root.iter("packagereq")
            if node.text and node.text.strip()}


def ks_pkgs():
    """配方 %packages 段的显式包名（不含组/环境，也不含 - 排除项）。

    dnf 的事务同时包含组内成员与配方显式安装的包，收割器按文件名去重，
    所以载荷新增数必须把这类非组成员算进来（airymaxos-kernel-devel 即
    一例，它是 D-09 补进来的显式包）。
    """
    names, inside = set(), False
    for raw in KS.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line.startswith("%packages"):
            inside = True
            continue
        if inside and line.startswith("%end"):
            break
        if not inside or not line or line[0] in "#@-":
            continue
        names.add(line)
    return names


def scope_pkgs():
    """固件作用域包：清单第一列，加上 ABI 元包本身（与 closure.sh cl_scope 同源）。"""
    names = {"airymaxos-firmware"}
    for raw in MANIFEST.read_text(encoding="utf-8").splitlines():
        bits = raw.split("#")[0].split()
        if len(bits) >= 3:
            names.add(bits[0])
    return names


def rpm_name(name):
    bits = name[:-4].rsplit(".", 1)[0].split("-")
    return "-".join(bits[:-2]) if len(bits) >= 3 else name[:-4]


def mirrors():
    """repo/mirrors.list 的镜像根，行序即尝试顺序（与 bash 侧解析一致）。"""
    out = []
    for raw in MIRROR_LIST.read_text(encoding="utf-8").splitlines():
        root = raw.split("#")[0].strip()
        if root:
            out.append(root)
    return out


def ks_repos():
    """配方里的安装期仓库三元组 (name, baseurl, cost)，与收割端同源。"""
    res = subprocess.run(
        [sys.executable, str(DISTRO / "tools" / "ks_spec.py"), "repos",
         "--skip-file", str(KS)],
        capture_output=True, text=True, check=True)
    return [line.split("\t") for line in res.stdout.splitlines() if line.strip()]


def repo_baseurls(path):
    return [line.split("=", 1)[1].split() for line in
            path.read_text(encoding="utf-8").splitlines()
            if line.startswith("baseurl=")]


# 伪 dnf 的事务是「comps 全量成员 + 配方显式包 + 固件作用域包 + 引导链」。
# 引导链（closure.sh cl_boot）在装机阶段由 anaconda 隐式请求，comps 不列，
# 必须进事务，否则 UEFI 装机停在「缺少软件包」的确认上。载荷里已有的包复用
# 同名文件，收割端按 basename 去重，因此新增数 = 事务集合 − 与载荷同名的包。
BOOT = {"grub2-pc", "grub2-efi-x64", "shim-x64", "efibootmgr"}
STOCK = {rpm_name(name) for name in CLOSURE}
TX = comps_pkgs() | ks_pkgs() | scope_pkgs() | BOOT
SELF = TX & STOCK
HARVEST = len(TX) - len(SELF)
TOTAL = len(CLOSURE) + HARVEST


class BuildDesktopTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.out = self.root / "out"
        self.out.mkdir()
        self.base = self.root / "base.iso"
        self.base.write_text("fake base iso\n", encoding="utf-8")
        self.rpms = self.root / "rpms"
        self.rpms.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.log = self.root / "mkksiso.log"

    def tearDown(self):
        self._tmp.cleanup()

    def write_rpm(self, directory, name, body=None):
        path = Path(directory) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body or f"rpm {name}\n", encoding="utf-8")
        return path

    def stock(self, directory=None):
        directory = directory or self.rpms
        for name in CLOSURE:
            self.write_rpm(directory, name)

    def tools(self, *extra):
        fakes.link_tools(self.bin)
        fakes.desk_tools(self.bin)
        for name, body in extra:
            fakes.write(self.bin, name, body)

    def run_script(self, *args, **extra):
        # 探测默认开着，会真的去量公网镜像的吞吐；契约测试不碰网络，
        # 逐例用 CLOSURE_PROBE=0 关掉（需要探测语义的用例自行覆盖）。
        env = {"PATH": str(self.bin), "HOME": str(self.root),
               "CLOSURE_PROBE": "0", "FAKE_MKKSISO_LOG": str(self.log)}
        env.update(extra)
        return subprocess.run([BASH, str(SCRIPT), *args], env=env,
                              text=True, capture_output=True)

    def build(self, *args, **extra):
        return self.run_script("--iso", str(self.base), "--ks", str(KS),
                               "--out", str(self.out),
                               "--rpms", str(self.rpms), *args, **extra)

    def iso(self):
        return self.out / "iso" / ISO_NAME

    def witness_root(self):
        """收割端留档的实际镜像根：载荷出自哪个快照，事后必须可查。"""
        return (self.out / "closure" / "mirror-root.txt").read_text(
            encoding="utf-8").strip()

    def lock_of(self, pkgdir, path):
        """按当轮载荷写一份闭包清单：sha256、文件名、NEVRA。

        清单描述的是整轮安装事务，取自载荷目录（收割后的载荷 = 自建包 +
        闭包全量），与 cl_lock_write 从下载目录取到的是同一批名字。不能
        从池生成：池只缓存上游字节，自建包不在其中，那样写出的清单会让
        重放装出比钉住时更小的事务。
        """
        lines = []
        for rpm in sorted(pkgdir.glob("*.rpm")):
            digest = hashlib.sha256(rpm.read_bytes()).hexdigest()
            lines.append("%s  %s  %s\n" % (digest, rpm.name, rpm.name[:-4]))
        path.write_text("".join(lines), encoding="utf-8")
        return path

    def payload_pkgs(self):
        return self.out / "payload" / "airymax" / "Packages"

    def build_into(self, out, *args, **extra):
        return self.run_script("--iso", str(self.base), "--ks", str(KS),
                               "--out", str(out), "--rpms", str(self.rpms),
                               *args, **extra)

    def test_help(self):
        self.tools()
        res = self.run_script("--help")
        self.assertEqual(res.returncode, 0)
        self.assertIn("用法", res.stdout)

    def test_missing_iso(self):
        self.tools()
        self.stock()
        res = self.run_script("--ks", str(KS), "--out", str(self.out),
                              "--rpms", str(self.rpms))
        self.assertEqual(res.returncode, 5)

    def test_missing_rpms(self):
        self.tools()
        res = self.run_script("--iso", str(self.base), "--ks", str(KS),
                              "--out", str(self.out))
        self.assertEqual(res.returncode, 5)

    def test_rpms_absent(self):
        self.tools()
        res = self.build("--rpms", str(self.root / "gone"))
        self.assertEqual(res.returncode, 5)

    def test_bad_arch(self):
        self.tools()
        self.stock()
        self.assertEqual(self.build("--arch", "sparc").returncode, 5)

    def test_wrong_rpm_arch(self):
        self.tools()
        self.stock()
        self.write_rpm(self.rpms, "airymaxos-extra-1.0.0-1.aarch64.rpm")
        self.assertEqual(self.build("--arch", "x86_64").returncode, 5)

    def test_source_rpm_skipped(self):
        self.tools()
        self.stock()
        self.write_rpm(self.rpms, "airymaxos-kernel-6.6.0-1.src.rpm")
        res = self.build("--arch", "x86_64")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertNotIn("src.rpm",
                         (self.out / "payload" / "airymax" /
                          "payload-manifest.txt").read_text(encoding="utf-8"))

    def test_missing_kernel(self):
        self.tools()
        for name in CLOSURE[:1] + CLOSURE[2:]:
            self.write_rpm(self.rpms, name)
        self.assertEqual(self.build().returncode, 5)

    def test_missing_release(self):
        self.tools()
        for name in CLOSURE[1:]:
            self.write_rpm(self.rpms, name)
        self.assertEqual(self.build().returncode, 5)

    def test_require_narrow(self):
        self.tools()
        for name in CLOSURE[2:]:
            self.write_rpm(self.rpms, name)
        res = self.build("--require", "airymaxos-kernel",
                         "--require", "airymaxos-kernel-core",
                         "--require", "airymaxos-kernel-modules")
        self.assertEqual(res.returncode, 0, res.stderr)
        # 收窄到三项内核包，固件作用域仍按清单强制入载荷；comps 元数据另计一条。
        narrow = {"airymaxos-firmware", "airymaxos-kernel",
                  "airymaxos-kernel-core", "airymaxos-kernel-modules"}
        self.assertIn(f"count={len(narrow) + 1}",
                      (self.out / "payload" / "airymax" /
                       "payload-manifest.txt").read_text(encoding="utf-8"))

    def test_require_missing(self):
        self.tools()
        self.stock()
        self.assertEqual(
            self.build("--require", "airymaxos-agent").returncode, 5)

    def test_duplicate_rpm(self):
        self.tools()
        self.stock()
        other = self.root / "other"
        self.stock(other)
        res = self.build("--rpms", str(other))
        self.assertEqual(res.returncode, 2)

    def test_createrepo_fail(self):
        self.tools()
        self.stock()
        res = self.build(FAKE_CREATEREPO_MODE="fail")
        self.assertEqual(res.returncode, 6)

    def test_comps_env_missing(self):
        self.tools()
        self.stock()
        res = self.build(FAKE_CREATEREPO_MODE="noenv")
        self.assertEqual(res.returncode, 6)
        self.assertIn("comps 缺环境", res.stderr)

    def test_closure_harvests_payload(self):
        self.tools()
        self.stock()
        log = self.root / "dnf.log"
        res = self.build("--arch", "x86_64", "--closure",
                         FAKE_DNF_LOG=str(log))
        self.assertEqual(res.returncode, 0, res.stderr)
        pkgdir = self.out / "payload" / "airymax" / "Packages"
        names = ("ukui-kwin-1.0-1.noarch.rpm", "grub2-tools-1.0-1.noarch.rpm")
        for name in names:
            self.assertTrue((pkgdir / name).is_file())
        self.assertIn(f"闭包收割: 新增 {HARVEST}", res.stdout)
        manifest = (self.out / "payload" / "airymax" /
                    "payload-manifest.txt").read_text(encoding="utf-8")
        self.assertIn(f"count={TOTAL}", manifest)
        self.assertIn("grub2-tools", manifest)
        specs = log.read_text(encoding="utf-8")
        self.assertIn("@airymax-core", specs)
        self.assertIn("@airymax-desktop-core", specs)
        self.assertIn("@airymax-desktop ", specs)
        self.assertNotIn("@^", specs)

    def test_closure_replays_lock(self):
        """池与清单吻合时完全离线重放：不取远端元数据，也不按组求解。"""
        self.tools()
        self.stock()
        pool = self.root / "pool"
        first = self.build("--arch", "x86_64", "--closure",
                           CLOSURE_POOL=str(pool))
        self.assertEqual(first.returncode, 0, first.stderr)
        lock = self.lock_of(self.payload_pkgs(), self.root / "closure.lock")
        out = self.root / "replay"
        out.mkdir()
        res = self.build_into(out, "--arch", "x86_64", "--closure",
                              "--closure-lock", str(lock),
                              CLOSURE_POOL=str(pool))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("离线重放命中", res.stdout, res.stderr)
        log = (out / "logs" / "closure.log").read_text(encoding="utf-8")
        self.assertIn("离线重放", log)
        self.assertNotIn("求解尝试", log)
        manifest = (out / "payload" / "airymax" /
                    "payload-manifest.txt").read_text(encoding="utf-8")
        self.assertIn(f"count={TOTAL}", manifest)

    def test_closure_replay_local_override(self):
        """本地重建包的新 EVR 必须覆盖清单里的旧上游 NEVRA。

        清单只写上游旧包时，重放按旧 NEVRA 点名会把新构建静默遮盖；同键
        的本地重建包应替换清单项，且载荷里不得再混入旧包。
        """
        self.tools()
        self.stock()
        pool = self.root / "pool"
        first = self.build("--arch", "x86_64", "--closure",
                           CLOSURE_POOL=str(pool))
        self.assertEqual(first.returncode, 0, first.stderr)
        lock = self.lock_of(self.payload_pkgs(), self.root / "closure.lock")
        self.assertIn("ukui-kwin-1.0-1.noarch", lock.read_text(encoding="utf-8"))
        self.write_rpm(self.rpms, "ukui-kwin-1.1-1.noarch.rpm")
        out = self.root / "override"
        out.mkdir()
        res = self.build_into(out, "--arch", "x86_64", "--closure",
                              "--closure-lock", str(lock),
                              CLOSURE_POOL=str(pool))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("离线重放命中", res.stdout, res.stderr)
        self.assertIn("本地重建覆盖 ukui-kwin-1.0-1.noarch -> "
                      "ukui-kwin-1.1-1.noarch", res.stderr)
        pkgs = out / "payload" / "airymax" / "Packages"
        self.assertTrue((pkgs / "ukui-kwin-1.1-1.noarch.rpm").is_file())
        self.assertFalse(list(pkgs.glob("ukui-kwin-1.0-*.rpm")))

    def test_closure_replay_rejects_stale_request(self):
        """清单满足池但缺当前配方的请求包时，必须回落在线求解。

        验收补贴把 strace 加进配置后，上一轮普通构建留下的清单仍能逐项
        对上池，却装不出 strace；重放必须核对装机请求，不能等装配段才失败。
        """
        self.tools()
        self.stock()
        pool = self.root / "pool"
        first = self.build("--arch", "x86_64", "--closure",
                           CLOSURE_POOL=str(pool))
        self.assertEqual(first.returncode, 0, first.stderr)
        lock = self.lock_of(self.payload_pkgs(), self.root / "closure.lock")
        ks2 = self.root / "accept.ks"
        ks2.write_text(KS.read_text(encoding="utf-8").replace(
            "-kylin-ai*\n%end", "-kylin-ai*\nstrace\n%end", 1),
            encoding="utf-8")
        out = self.root / "accept"
        out.mkdir()
        log = self.root / "dnf.log"
        res = self.run_script("--iso", str(self.base), "--ks", str(ks2),
                              "--out", str(out), "--rpms", str(self.rpms),
                              "--arch", "x86_64", "--closure",
                              "--closure-lock", str(lock),
                              CLOSURE_POOL=str(pool),
                              FAKE_DNF_LOG=str(log))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("未命中离线重放", res.stderr)
        self.assertIn("无法满足装机请求 strace", res.stderr)
        self.assertIn("strace", log.read_text(encoding="utf-8"))
        clog = (out / "logs" / "closure.log").read_text(encoding="utf-8")
        self.assertIn("求解尝试", clog)
        pkgs = out / "payload" / "airymax" / "Packages"
        self.assertTrue(list(pkgs.glob("strace-*.rpm")))

    def test_closure_env_lock_replays(self):
        """清单只经 CLOSURE_LOCK 环境变量传入时同样离线重放。

        CI 由 ci/gates/assemble.sh 注入这一变量；驱动曾无条件用命令行值覆盖
        它，清单因此被清空，每轮退回全量在线收割。
        """
        self.tools()
        self.stock()
        pool = self.root / "pool"
        first = self.build("--arch", "x86_64", "--closure",
                           CLOSURE_POOL=str(pool))
        self.assertEqual(first.returncode, 0, first.stderr)
        lock = self.lock_of(self.payload_pkgs(), self.root / "closure.lock")
        out = self.root / "envreplay"
        out.mkdir()
        res = self.build_into(out, "--arch", "x86_64", "--closure",
                              CLOSURE_LOCK=str(lock),
                              CLOSURE_POOL=str(pool))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("离线重放命中", res.stdout, res.stderr)
        log = (out / "logs" / "closure.log").read_text(encoding="utf-8")
        self.assertNotIn("求解尝试", log)

    def test_closure_lock_gap_falls_back(self):
        """池缺一项就回落在线求解：带病的重放比慢一轮危险得多。"""
        self.tools()
        self.stock()
        pool = self.root / "pool"
        first = self.build("--arch", "x86_64", "--closure",
                           CLOSURE_POOL=str(pool))
        self.assertEqual(first.returncode, 0, first.stderr)
        lock = self.lock_of(self.payload_pkgs(), self.root / "closure.lock")
        victim = sorted(pool.glob("*.rpm"))[0]
        victim.unlink()
        out = self.root / "online"
        out.mkdir()
        res = self.build_into(out, "--arch", "x86_64", "--closure",
                              "--closure-lock", str(lock),
                              CLOSURE_POOL=str(pool), CLOSURE_WAIT="0")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("池缺", res.stderr)
        manifest = (out / "payload" / "airymax" /
                    "payload-manifest.txt").read_text(encoding="utf-8")
        self.assertIn(f"count={TOTAL}", manifest)

    def test_closure_lock_needs_closure(self):
        self.tools()
        self.stock()
        lock = self.root / "closure.lock"
        lock.write_text("", encoding="utf-8")
        self.assertEqual(
            self.build("--closure-lock", str(lock)).returncode, 5)

    def test_closure_only_skips_iso(self):
        """播种机只收闭包：不出 ISO，也不要求 --iso/--rpms。"""
        self.tools()
        (self.bin / "xorriso").unlink()
        res = self.run_script("--closure-only", "--ks", str(KS),
                              "--out", str(self.out), "--arch", "x86_64",
                              FAKE_DNF_LOG=str(self.root / "dnf.log"))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse((self.out / "iso").exists())
        self.assertTrue((self.out / "payload" / "airymax" / "Packages" /
                         "repodata" / "repomd.xml").is_file())
        self.assertIn("闭包池:", res.stdout)

    def test_closure_skip_excludes_globs(self):
        """播种机没有自建 RPM，排除项必须真的进 dnf 参数。"""
        self.tools()
        log = self.root / "dnf.log"
        res = self.run_script("--closure-only", "--ks", str(KS),
                              "--out", str(self.out), "--arch", "x86_64",
                              "--closure-skip", "airymax*",
                              "--closure-skip", "airymaxos-*",
                              FAKE_DNF_LOG=str(log))
        self.assertEqual(res.returncode, 0, res.stderr)
        args = log.read_text(encoding="utf-8")
        self.assertIn("airymax*", args)
        self.assertIn("airymaxos-*", args)
        # 点名要装的包光靠 --exclude 仍会报 Unable to find a match，命中
        # glob 的规格必须先从参数里摘掉，否则播种机每个根都失败。
        self.assertNotIn("airymaxos-kernel", args)
        # 自建 release 缺席时上游 release 必须回到事务里，否则 setup 的
        # system-release 依赖无解（播种机收割的真实失败）。
        self.assertNotIn("openEuler-release", args)

    def test_closure_skip_refuses_lock_write(self):
        """排除项下的事务不完整，即使要求写清单也不得落盘。"""
        self.tools()
        lock = self.root / "closure.lock"
        lock.write_text("", encoding="utf-8")
        res = self.run_script("--closure-only", "--ks", str(KS),
                              "--out", str(self.out), "--arch", "x86_64",
                              "--closure-lock", str(lock),
                              "--closure-skip", "airymax*",
                              CLOSURE_LOCK_WRITE="1")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(lock.read_text(encoding="utf-8"), "")
        self.assertIn("拒绝写闭包清单", res.stderr)

    def test_closure_writes_lock(self):
        """在线收割成功且要求写清单时，整份锁文件必须完整落盘。"""
        self.tools()
        self.stock()
        lock = self.root / "closure.lock"
        lock.write_text("", encoding="utf-8")
        res = self.run_script("--closure-only", "--ks", str(KS),
                              "--out", str(self.out), "--arch", "x86_64",
                              "--closure-lock", str(lock),
                              CLOSURE_LOCK_WRITE="1",
                              CLOSURE_POOL=str(self.root / "pool"),
                              FAKE_DNF_LOG=str(self.root / "dnf.log"))
        self.assertEqual(res.returncode, 0, res.stderr)
        lines = lock.read_text(encoding="utf-8").splitlines()
        self.assertTrue(lines)
        self.assertTrue(any("ukui-kwin-1.0-1.noarch.rpm" in line
                            for line in lines))
        for line in lines:
            digest, name, nev = line.split("  ")
            self.assertEqual(len(digest), 64)
            self.assertEqual(nev, name[:-4])

    def test_closure_off_by_default(self):
        self.tools()
        self.stock()
        log = self.root / "dnf.log"
        res = self.build("--arch", "x86_64", FAKE_DNF_LOG=str(log))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse(log.exists())

    def test_closure_needs_dnf(self):
        self.tools()
        (self.bin / "dnf").unlink()
        self.stock()
        self.assertEqual(self.build("--closure").returncode, 11)

    def test_closure_solver_fail(self):
        self.tools()
        self.stock()
        res = self.build("--arch", "x86_64", "--closure",
                         FAKE_DNF_MODE="fail", CLOSURE_WAIT="0")
        self.assertEqual(res.returncode, 6)

    def test_closure_fatal_not_retried(self):
        # 确定性故障零下载且秒退，重试同一根只会复现同一行错误：每个根只
        # 求解一次，并把那行 Error 抬到控制台，而不是只报「未完成」。
        self.tools()
        self.stock()
        res = self.build("--arch", "x86_64", "--closure",
                         FAKE_DNF_MODE="deny", CLOSURE_WAIT="0",
                         CLOSURE_MIRRORS="https://a.example/oe https://b.example/oe")
        self.assertEqual(res.returncode, 6)
        self.assertIn("本根不再重试", res.stderr)
        self.assertIn("superuser privileges", res.stderr)
        self.assertNotIn("求解未完成", res.stderr)
        # 换根是硬要求：确定性故障只否掉这一根，不是整次求解。
        self.assertIn("求解 2/2 根", res.stderr)

    def test_closure_fatal_reports_reason(self):
        # dnf 的 Error 行只有一个冒号时，抬到控制台的必须是能指到具体包的
        # 那一行，否则现场仍然看不出是哪条排除项把提供者删掉了。
        self.tools()
        self.stock()
        res = self.build("--arch", "x86_64", "--closure",
                         FAKE_DNF_MODE="blankerr", CLOSURE_WAIT="0")
        self.assertEqual(res.returncode, 6)
        self.assertIn("本根不再重试", res.stderr)
        self.assertIn("filtered out by exclude filtering", res.stderr)

    def test_closure_retries_link(self):
        self.tools()
        self.stock()
        state = self.root / "dnf.state"
        res = self.build("--arch", "x86_64", "--closure",
                         FAKE_DNF_MODE="flaky", FAKE_DNF_FAILS="1",
                         FAKE_DNF_STATE=str(state), CLOSURE_WAIT="0")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn(f"闭包收割: 新增 {HARVEST}", res.stdout)
        self.assertEqual(state.read_text(encoding="utf-8").strip(), "2")

    def test_closure_retry_gives_up(self):
        # 单个根内的重试上限与镜像表大小无关：用单根把「N 次后放弃」
        # 钉死在 CLOSURE_TRY 上，不随 mirrors.list 增删而漂移。
        self.tools()
        self.stock()
        res = self.build("--arch", "x86_64", "--closure",
                         FAKE_DNF_MODE="flaky", FAKE_DNF_FAILS="9",
                         FAKE_DNF_STATE=str(self.root / "dnf.state"),
                         CLOSURE_MIRRORS="https://mirror.only/oe",
                         CLOSURE_TRY="2", CLOSURE_WAIT="0")
        self.assertEqual(res.returncode, 6)
        self.assertIn("安装闭包收割失败", res.stderr)

    def test_closure_downloads_nothing(self):
        self.tools()
        self.stock()
        res = self.build("--arch", "x86_64", "--closure",
                         FAKE_DNF_MODE="empty")
        self.assertEqual(res.returncode, 6)

    def test_closure_repo_single_root(self):
        # 每次求解只挂一个快照：把多台主机写进同一段 repo 当 failover，
        # dnf 会各取一部分包，解出没有任何一台主机保证过的 NEVRA 组合，
        # 事务排序随之漂移，装机现场才以 scriptlet 失败收场。
        self.tools()
        self.stock()
        cfg = self.root / "closure.repo"
        res = self.build("--arch", "x86_64", "--closure",
                         FAKE_DNF_CFG=str(cfg))
        self.assertEqual(res.returncode, 0, res.stderr)
        roots = mirrors()
        self.assertGreater(len(roots), 1)
        self.assertEqual(repo_baseurls(cfg),
                         [[base] for _, base, _ in ks_repos()])
        self.assertEqual(self.witness_root(), roots[0])

    def test_closure_repo_falls_back(self):
        # 首根不可用时整段事务换下一个快照重来，并把实际用到的根留档。
        self.tools()
        self.stock()
        cfg = self.root / "closure.repo"
        roots = mirrors()
        res = self.build("--arch", "x86_64", "--closure",
                         FAKE_DNF_CFG=str(cfg), CLOSURE_TRY="1",
                         CLOSURE_WAIT="0", FAKE_DNF_REJECT=roots[0])
        self.assertEqual(res.returncode, 0, res.stderr)
        want = [[f"{roots[1]}/{base[len(roots[0]) + 1:]}" if
                 base.startswith(roots[0] + "/") else base]
                for _, base, _ in ks_repos()]
        self.assertEqual(repo_baseurls(cfg), want)
        self.assertEqual(self.witness_root(), roots[1])

    def test_closure_repo_no_guess(self):
        # 镜像根首项与配方源不同根时前缀不命中，地址必须原样保留：猜出来的
        # 相对路径会让 dnf 取到 404，比慢更糟。
        self.tools()
        self.stock()
        cfg = self.root / "closure.repo"
        res = self.build("--arch", "x86_64", "--closure",
                         CLOSURE_MIRRORS="https://mirror.invalid/a "
                         "https://mirror.invalid/b", FAKE_DNF_CFG=str(cfg))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(repo_baseurls(cfg),
                         [[base] for _, base, _ in ks_repos()])

    def test_closure_probe_reorders(self):
        # 探测重排后改写基准不能跟着漂移：基准取自「哪个根是配方源」，
        # 与行序无关。若仍拿首项当前缀，重排后一条 baseurl 也匹配不上，
        # 地址会整体退回原址，探测等于白做。
        self.tools()
        self.stock()
        cfg = self.root / "closure.repo"
        roots = mirrors()
        probe = self.root / "probe.py"
        probe.write_text(
            "import sys\n"
            "roots = [a for a in sys.argv[1:] if a.startswith('http')]\n"
            "print('\\n'.join(reversed(roots)))\n", encoding="utf-8")
        res = self.build("--arch", "x86_64", "--closure",
                         CLOSURE_PROBE="1", CLOSURE_PROBE_TOOL=str(probe),
                         FAKE_DNF_CFG=str(cfg))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.witness_root(), roots[-1])
        want = [[f"{roots[-1]}/{base[len(roots[0]) + 1:]}" if
                 base.startswith(roots[0] + "/") else base]
                for _, base, _ in ks_repos()]
        self.assertEqual(repo_baseurls(cfg), want)

    def test_closure_probe_absent(self):
        # 探测是排序而非前提：工具不在就按原序继续，构建不能因此失败。
        self.tools()
        self.stock()
        res = self.build("--arch", "x86_64", "--closure", CLOSURE_PROBE="1",
                         CLOSURE_PROBE_TOOL=str(self.root / "gone.py"))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.witness_root(), mirrors()[0])

    def test_closure_reports_progress(self):
        # 静默的长传输与挂死在 CI 控制台完全同形（run 40839355885 沉默 80
        # 分钟后被人工取消）：收割期间必须按节拍报落盘量。
        self.tools()
        self.stock()
        res = self.build("--arch", "x86_64", "--closure",
                         FAKE_DNF_MODE="slow", FAKE_DNF_SLEEP="2",
                         CLOSURE_BEAT="1")
        self.assertEqual(res.returncode, 0, res.stderr)
        # 尚未落包时是求解阶段，心跳要写明阶段，不能让人把求解等待读成
        # 链路挂死；速率取上一段的实测，不是采样窗口的初值。
        self.assertIn("closure: 求解中 files=", res.stdout)
        self.assertIn("rate=", res.stdout)

    def test_closure_kills_stalled_solver(self):
        # 静默不等于「在慢慢下」：run 41007425145 在 files=0 上静默 50 分钟，
        # 只能等 step 上限被取消，日志里既没有失败原因也看不出卡在哪一步。
        # 静默达到上限就终止本次求解并换根，把等待从分钟级上限收敛到秒级。
        self.tools()
        self.stock()
        res = self.build("--arch", "x86_64", "--closure",
                         FAKE_DNF_MODE="hang", FAKE_DNF_SLEEP="30",
                         CLOSURE_MIRRORS="http://mirror.one/oe",
                         CLOSURE_STALL="2", CLOSURE_TRY="1",
                         CLOSURE_WAIT="0")
        self.assertEqual(res.returncode, 6)
        self.assertIn("判定挂死", res.stderr)
        self.assertIn("跳过重试换下一个根", res.stderr)

    def test_mkksiso_fail(self):
        self.tools()
        self.stock()
        res = self.build(FAKE_MKKSISO_MODE="fail")
        self.assertEqual(res.returncode, 6)

    def test_dest_exists(self):
        self.tools()
        self.stock()
        self.assertEqual(self.build("--arch", "x86_64").returncode, 0)
        self.assertEqual(self.build("--arch", "x86_64").returncode, 2)

    def test_build_success(self):
        self.tools()
        self.stock()
        self.write_rpm(self.rpms / "nested", "airymaxos-agent-1.0.0-1.x86_64.rpm")
        res = self.build("--arch", "x86_64")
        self.assertEqual(res.returncode, 0, res.stderr)
        pkgdir = self.out / "payload" / "airymax" / "Packages"
        self.assertTrue((pkgdir / "airymaxos-agent-1.0.0-1.x86_64.rpm").is_file())
        self.assertTrue((pkgdir / "repodata" / "repomd.xml").is_file())
        self.assertEqual(
            gzip.decompress((pkgdir / "repodata" / "comps.xml.gz").read_bytes()),
            COMPS.read_bytes())
        manifest = (self.out / "payload" / "airymax" /
                    "payload-manifest.txt").read_text(encoding="utf-8")
        self.assertIn("arch=x86_64", manifest)
        self.assertIn(f"count={len(CLOSURE) + 1}", manifest)
        self.assertRegex(manifest, r"comps [0-9a-f]{64} comps/airymaxos-comps\.xml")
        self.assertIn("kernel-core", manifest)
        iso = self.iso()
        self.assertTrue(iso.is_file())
        digest = hashlib.sha256(iso.read_bytes()).hexdigest()
        self.assertEqual((iso.parent / f"{iso.name}.sha256").read_text(
            encoding="utf-8"), f"{digest}  {iso.name}\n")
        body = fakes.iso_payload(iso)
        self.assertIn(b"=== /airymax/payload-manifest.txt", body)
        self.assertIn(b"=== /airymax/Packages/repodata/repomd.xml", body)
        app = iso.read_bytes()[APP_OFF:APP_OFF + 512].decode("latin-1")
        self.assertRegex(app, r"ISO MD5SUM = [0-9a-f]{32}")

    def test_extra_add(self):
        self.tools()
        self.stock()
        extra = self.root / "extra.txt"
        extra.write_text("extra payload\n", encoding="utf-8")
        res = self.build("--arch", "x86_64", "--add", str(extra))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn(b"=== /extra.txt", fakes.iso_payload(self.iso()))


class ClosureSlowTest(unittest.TestCase):
    """cl_slow 的换根判据：尾段放行，爬行的根仍被淘汰。

    判据从「窗口速率低于下限」改为「剩余量按观测吞吐无法在 CL_ETA 内写完」，
    因为前者会把已完成大半、只剩尾段的大闭包判成慢根并换掉。
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.log = self.root / "dnf.log"

    def tearDown(self):
        self._tmp.cleanup()

    def slow(self, mark, rate, log_text, **extra):
        self.log.write_text(log_text, encoding="utf-8")
        script = ('. "$1"; shift; '
                  'cl_slow "$DNF_LOG" 300 "$1" 180 0 "$2" && echo slow '
                  '|| echo keep')
        env = dict(os.environ, DNF_LOG=str(self.log), **extra)
        return subprocess.run(
            [BASH, "-c", script, "bash", str(LIB), str(mark), str(rate)],
            capture_output=True, text=True, env=env)

    def test_tail_of_big_closure_is_kept(self):
        """1.6 G 事务只剩 400 MiB，百 KiB/s 的尾段不该换根。"""
        res = self.slow(1200 * 1024 * 1024, 103,
                        "Total download size: 1.6 G\n")
        self.assertEqual(res.stdout.strip(), "keep", res.stderr)

    def test_creeping_root_is_dropped(self):
        """2.5 G 事务只下了 53 MiB，29 KiB/s 无法收尾。"""
        res = self.slow(53 * 1024 * 1024, 29,
                        "Total download size: 2.5 G\n")
        self.assertEqual(res.stdout.strip(), "slow", res.stderr)

    def test_total_absent_falls_back_to_average(self):
        """读不到总量时按累计速率判定：8 KiB/s 的根仍被淘汰。"""
        res = self.slow(1024 * 1024, 8, "")
        self.assertEqual(res.stdout.strip(), "slow", res.stderr)

    def test_total_absent_fast_root_passes(self):
        res = self.slow(100 * 1024 * 1024, 853, "")
        self.assertEqual(res.stdout.strip(), "keep", res.stderr)


if __name__ == "__main__":
    unittest.main()
