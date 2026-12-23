#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# test_system_pkg.py — 系统包交付完整性
#
# 配方把源码树里的命令、单元与 Python 包逐个搬到构建根，漏一条不会在
# 打包期报错：RPM 只校验「装了什么」，不校验「源码树下还有什么」。缺口
# 因此一路走到装机，表现是 %post 启用单元时 not-found，或者命令 203/EXEC。
#
# 判据取源码树事实：bin 下每个可执行文件、units 下每个单元、ops 与
# services/daemons 下每个带 __init__.py 的包，都必须出现在配方的安装清单
# 里。目标目录写成「以 / 结尾」时沿用源文件名，写成完整路径时按目标名。
#
# Author: Liren Wang <wangliren@spharx.cn>
# Version: 0.0.5
# ===========================================================================

import re
import unittest
from pathlib import Path

DISTRO = Path(__file__).resolve().parents[2]
ROOT = DISTRO.parent
SPEC = DISTRO / "specs" / "airymaxos-system.spec"
UNIT_SUFFIX = (".service", ".timer", ".target", ".slice", ".socket", ".path")
MACROS = ("%{_bindir}", "%{_unitdir}", "%{_tmpfilesdir}")
SRC_REF = re.compile(r"%\{SOURCE(\d+)\}")
SYSCTL_DIR = DISTRO / "sysctl"
SYSCTL_FILES = (
    "00-system-default.conf",
    "50-kernel-tuning.conf",
    "99-airymaxos-microcorert.conf",
)
TUNING_KEYS = {
    "kernel.panic": "10",
    "kernel.sysrq": "1",
    "kernel.hardlockup_panic": "1",
    "kernel.softlockup_panic": "1",
    "kernel.nmi_watchdog": "1",
}
MICROCORERT_KEYS = {
    "kernel.sched_rt_runtime_us": "950000",
    "vm.swappiness": "10",
    "vm.max_map_count": "262144",
    "vm.watermark_scale_factor": "150",
    "vm.overcommit_memory": "1",
    "kernel.msgmax": "8192",
    "kernel.msgmni": "32768",
    "kernel.shmmax": "68719476736",
    "net.core.somaxconn": "4096",
    "net.ipv4.tcp_max_syn_backlog": "8192",
    "fs.file-max": "1048576",
    "fs.inotify.max_user_watches": "524288",
}
DEAD_KEYS = ("kernel.sched_latency_ns", "kernel.sched_min_granularity_ns")


def spec_text():
    return SPEC.read_text(encoding="utf-8")


def sources(text):
    return dict(re.findall(r"(?m)^Source(\d+):\s*(\S+)\s*$", text))


def section(text, head, tail):
    return text.split(head, 1)[1].split(tail, 1)[0]


def install_rows(text):
    """（安装目录, 安装名）对：按 install 指令的每个源文件展开。"""
    srcs = sources(text)
    body = section(text, "%install", "%files").replace("\\\n", " ")
    rows = []
    for line in body.splitlines():
        words = line.split()
        if len(words) < 2 or words[0] != "install":
            continue
        dest = words[-1].replace("%{buildroot}", "")
        for word in words[1:-1]:
            for num in SRC_REF.findall(word):
                name = Path(srcs.get(num, "")).name
                if not name:
                    continue
                head, _, tail = dest.rpartition("/")
                rows.append((head, tail or name))
    return rows


def installed(text, macro):
    return {name for head, name in install_rows(text) if head == macro}


def files_entries(text):
    return set(section(text, "%files", "%changelog").split())


def sysctl_keys(path):
    pairs = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, _, value = line.partition("=")
        pairs.append((key.strip(), value.strip()))
    return pairs


class SysctlTest(unittest.TestCase):
    def test_layers_shipped(self):
        text = spec_text()
        have = installed(text, "%{_sysconfdir}/sysctl.d")
        self.assertEqual(sorted(have), sorted(SYSCTL_FILES))
        entries = files_entries(text)
        for name in SYSCTL_FILES:
            entry = f"%{{_sysconfdir}}/sysctl.d/{name}"
            self.assertIn(entry, entries)
            self.assertIn(f"%config(noreplace) {entry}", text)
        self.assertIn("source-root ../../distro/sysctl", text)

    def test_keys_match_contract(self):
        got = {}
        for name in SYSCTL_FILES:
            for key, value in sysctl_keys(SYSCTL_DIR / name):
                self.assertNotIn(key, got, f"跨文件重复声明 {key}")
                got[key] = value
        self.assertEqual(got, {**TUNING_KEYS, **MICROCORERT_KEYS})
        for key in DEAD_KEYS:
            self.assertNotIn(key, got)

    def test_applied_at_install_and_upgrade(self):
        spec = spec_text()
        post = section(spec, "%post\n", "%postun")
        self.assertIn("systemctl restart systemd-sysctl", post)
        for name in ("airymaxos-workstation.ks", "airymaxos-minimal.ks"):
            ks = (DISTRO / "kickstart" / name).read_text(encoding="utf-8")
            body = ks.split("%post --log=/root/airymax-post.log", 1)[1]
            self.assertIn("sysctl --system", body, name)
            self.assertIn("airy_fail INSTALL sysctl-apply", body, name)


class SystemPkgTest(unittest.TestCase):
    def setUp(self):
        self.text = spec_text()

    def test_bins_shipped(self):
        have = installed(self.text, "%{_bindir}")
        miss = sorted(p.name for p in (ROOT / "system/bin").iterdir()
                      if p.is_file() and p.stat().st_mode & 0o111
                      and p.name not in have)
        self.assertEqual(miss, [])

    def test_units_shipped(self):
        have = installed(self.text, "%{_unitdir}")
        miss = sorted(p.name for p in (ROOT / "system/units").iterdir()
                      if p.is_file() and p.name.endswith(UNIT_SUFFIX)
                      and p.name not in have)
        self.assertEqual(miss, [])

    def test_py_packages_shipped(self):
        entries = files_entries(self.text)
        miss = []
        for base in (ROOT / "system/ops", ROOT / "system/services/daemons"):
            for pkg in sorted(base.iterdir()):
                if not (pkg / "__init__.py").is_file():
                    continue
                if f"%{{python3_sitelib}}/{pkg.name}" not in entries:
                    miss.append(pkg.name)
        self.assertEqual(miss, [])

    def test_files_covers_installed(self):
        entries = files_entries(self.text)
        miss = []
        for macro in ("%{_bindir}", "%{_tmpfilesdir}"):
            for name in sorted(installed(self.text, macro)):
                if f"{macro}/{name}" not in entries:
                    miss.append(f"{macro}/{name}")
        self.assertEqual(miss, [])


if __name__ == "__main__":
    unittest.main()
