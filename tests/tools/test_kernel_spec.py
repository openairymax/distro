#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# test_kernel_spec.py — 内核配方结构回归测试
#
# 内核构建周期长，配方中的三步法顺序、生成式源码声明、initramfs 安装期
# 契约与包矩阵一旦漂移，只有在真实装机时才会暴露。这里以纯文本断言把
# 这些不变量前移到秒级门禁，避免把问题留到镜像阶段。
#
# Author: Liren Wang <wangliren@spharx.cn>
# Version: 0.0.5
# ===========================================================================

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import fakes
import spec_lint

SPEC = ROOT / "specs" / "kernel" / "airymaxos-kernel.spec"

REQUIRED = (
    "CONFIG_SECURITY=y",
    "CONFIG_SECURITY_AIRY=y",
    "CONFIG_AIRY_SYSCALL=y",
    "CONFIG_AIRY_COREKERN=y",
    "CONFIG_AIRY_LOG=y",
    "CONFIG_AIRY_IPC=y",
    "CONFIG_AIRY_AGENT_TRACING=y",
    "CONFIG_AIRY_CAP_TABLE_SIZE=1024",
    "CONFIG_IO_URING=y",
    # OS-KER-106：探针挂载前置，片段写入后仍可能被 olddefconfig 丢掉。
    "CONFIG_BPF=y",
    "CONFIG_BPF_SYSCALL=y",
    "CONFIG_BPF_JIT=y",
    "CONFIG_BPF_JIT_ALWAYS_ON=y",
    "CONFIG_BPF_EVENTS=y",
    "CONFIG_KPROBES=y",
    "CONFIG_DEBUG_INFO_BTF=y",
)

# 负向判据只给符号名：kconfig 只对可见符号写 "# CONFIG_X is not set"，父符号
# 被关掉时整行不存在，按字面断言会把合规配置判红（riscv64 无 CONFIG_IMA 即此）。
FORBIDDEN = (
    # T23：叶子单元 cgroup 的 RT 预算恒为 0，分组记账一旦回退，
    # rtkit-daemon 每次开机都会刷 err 日志且音频拿不到实时优先级。
    "CONFIG_RT_GROUP_SCHED",
    # T23：产品不发布 /etc/keys/x509_*.der，内建加载路径只会报错。
    "CONFIG_IMA_LOAD_X509",
    "CONFIG_EVM_LOAD_X509",
)


def sections(text):
    out = {}
    for name, arg, num in spec_lint.parse_secs(text.splitlines()):
        out.setdefault((name, arg), num)
    return out


def body(text, sec, arg=""):
    lines = text.splitlines()
    start = None
    for name, found, num in spec_lint.parse_secs(lines):
        if start is not None:
            return "\n".join(lines[start:num - 1])
        if (name, found) == (sec, arg):
            start = num
    return "\n".join(lines[start:]) if start is not None else ""


def norm(text):
    return "\n".join(" ".join(line.split()) for line in text.splitlines())


class KernelSpecTest(unittest.TestCase):
    def setUp(self):
        self.text = SPEC.read_text(encoding="utf-8")
        self.macros = spec_lint.collect_macros(self.text.splitlines())
        self.tags = spec_lint.parse_tags(self.text.splitlines())

    def test_lint_clean(self):
        self.assertEqual(spec_lint.lint_spec(SPEC, ROOT), [])

    def test_package_matrix(self):
        names = [arg for sec, arg in sections(self.text) if sec == "package"]
        self.assertEqual(names, ["core", "modules", "headers", "devel",
                                 "tools"])

    def test_version_matches_os_release(self):
        raw = self.tags["Version"][1]
        self.assertEqual(spec_lint.expand(raw, self.macros),
                         fakes.osrel("VERSION_ID"))

    def test_generated_source_declared(self):
        """归档名由宏派生，声明也按同一张宏表展开后比对。"""
        source = spec_lint.expand(self.tags["Source0"][1], self.macros)
        declared = {spec_lint.expand(item, self.macros)
                    for item in spec_lint.parse_gen(self.text.splitlines())}
        self.assertIn(source, declared)

    def test_three_step_config(self):
        build = body(self.text, "build")
        order = [build.find("%{kmake} %{kbase}"),
                 build.find("merge_config.sh -m .config"),
                 build.find("%{kmake} olddefconfig")]
        self.assertEqual(order, sorted(order))
        self.assertNotIn(-1, order)

    def test_kbase_per_arch(self):
        # 基线按架构取包内已有的配置文件：x86 上 `make defconfig` 只会
        # 落到 x86_64_defconfig，缺 NVMe/igc/rtw89，装机根文件系统不可见。
        for arch, base in (("x86_64", "openeuler_defconfig"),
                           ("aarch64", "openeuler_defconfig"),
                           ("riscv64", "defconfig"),
                           ("loongarch64", "loongson3_defconfig")):
            block = self.text.partition("%%ifarch %s\n" % arch)[2]
            block = block.partition("%%endif")[0]
            self.assertIn("%%global kbase %s\n" % base, block)

    def test_fragment_paths(self):
        # 片段路径相对内核树根。曾误写成 kernel/configs/defconfig-agent，
        # 该路径在内核树里不存在，%prep 直接 cp 失败，而只有真跑构建
        # 才会暴露；这里把路径钉住。
        prep = body(self.text, "prep")
        self.assertIn("cp configs/defconfig-agent airymax-agent.fragment",
                      prep)
        self.assertIn("cp arch/%{kdir}/configs/airy_defconfig "
                      "airymax-local.fragment", prep)
        self.assertNotIn("cp kernel/configs/", prep)

    def test_make_macro(self):
        self.assertIn("%global kenv ARCH=%{karch} "
                      "%{?cross_prefix:CROSS_COMPILE=%{cross_prefix}}",
                      self.text)
        self.assertIn("%global kmake make -C %{ksrc} %{kenv}", self.text)

    def test_cross_strip(self):
        head = self.text.partition("%description")[0]
        start = head.index("%if %{?cross_prefix:1}%{!?cross_prefix:0}")
        block = head[start:head.index("%endif", start)]
        self.assertIn("%global __strip %{cross_prefix}strip", block)
        self.assertIn("%global __objdump %{cross_prefix}objdump", block)

    def test_cross_no_host_progs(self):
        inst = body(self.text, "install")
        start = inst.index("%if !%{native}")
        block = inst[start:inst.index("%endif", start)]
        self.assertIn('"$ksrc_devel/scripts"', block)
        self.assertIn("-perm -u+x", block)
        self.assertIn("7f454c46", block)
        start = inst.index("%if %{native}")
        block = inst[start:inst.index("%endif", start)]
        self.assertIn("tools/objtool/objtool", block)

    def test_tools_deps(self):
        head = self.text.partition("%description")[0]
        start = head.index("%if %{native}")
        block = head[start:head.index("%endif", start)]
        for dep in ("llvm", "elfutils-devel", "libcap-devel",
                    "numactl-devel", "systemtap-sdt-devel"):
            self.assertIn("BuildRequires:  " + dep, block)

    def test_bpf_build_deps(self):
        """字节码在四架构都要编，clang 与 python3 不能只在原生段声明。"""
        head = self.text.partition("%description")[0]
        common = head[:head.index("%if %{native}")]
        for dep in ("clang", "python3"):
            self.assertIn("BuildRequires:  " + dep, common)
        self.assertNotIn("libbpf-devel", common)

    def test_bpf_uapi_hermetic(self):
        """字节码的 include 面必须自洽，不能落到宿主 UAPI 上。

        -target bpf 让 clang 丢掉目标三元组，默认搜索面没有多架构目录；
        只声明 tools/lib 时 <linux/bpf.h> 会解析到宿主的 /usr/include，
        随后 <linux/types.h> 找不到 <asm/types.h>。宿主编译器装了什么版本
        于是成了隐式构建输入，换一台构建机就可能失败或换一份 ABI。
        """
        build = body(self.text, "build")
        export = build.find("headers_install INSTALL_HDR_PATH=%{ksrc}/_uapi")
        compile_at = build.find("clang -g -O2 -target bpf")
        self.assertNotIn(-1, (export, compile_at))
        self.assertLess(export, compile_at)
        self.assertIn("-I %{ksrc}/_uapi/include", build)
        self.assertIn("-I %{ksrc}/tools/lib", build)
        self.assertNotIn("-I /usr/include", build)
        # 缺头时要在编译前给出可读的一句话
        for hdr in ("linux/bpf.h", "linux/types.h", "asm/types.h"):
            self.assertIn('"%{ksrc}/_uapi/include/${hdr}"', build)

    def test_bpf_object_packaged(self):
        """OS-STD-OBS-014：字节码随 core 分发，四处必须同时成立。"""
        self.assertIn("# spec-lint: source-root ../../../system/obs/ebpf",
                      self.text)
        self.assertIn("Source1:        airy_probe.bpf.c", self.text)
        self.assertIn("-target bpf", body(self.text, "build"))
        self.assertIn("/usr/lib/airymaxos/bpf/",
                      norm(body(self.text, "install")))
        self.assertIn("/usr/lib/airymaxos/bpf/",
                      body(self.text, "files", "core"))
        check = body(self.text, "check")
        self.assertIn("7f454c460201010000000000000000000100f700", check)
        self.assertIn(r"'\.BTF'", check)

    def test_localversion(self):
        self.assertIn('CONFIG_LOCALVERSION="%{kernel_local}"', self.text)
        self.assertIn("%global kernel_local -alk.%{airy_release}", self.text)
        self.assertIn("%global kernel_release %{kernel_version}"
                      "%{kernel_local}", self.text)

    def test_initramfs_contract(self):
        post = body(self.text, "post", "core")
        self.assertIn("dracut --force "
                      "/boot/initramfs-%{kernel_release}.img", post)
        self.assertIn("exit 1", post)
        self.assertIn("rm -f /boot/initramfs-%{kernel_release}.img",
                      body(self.text, "preun", "core"))

    def test_boot_entry_converges(self):
        """升级后必须有引导项：kernel-install 缺失时不能只剩静默跳过。"""
        post = body(self.text, "post", "core")
        tail = body(self.text, "posttrans", "core")
        self.assertIn("airy_args=/usr/lib/airymaxos/boot/grub_args.sh", tail)
        self.assertIn('"${airy_args}" --require-entry %{kernel_release}', tail)
        self.assertIn("no boot entry for %{kernel_release}", tail)
        self.assertIn("boot config not converged", tail)
        # 旧 airymaxos-release 的脚本不认识该选项（用法错误退 2），同一事务里
        # 本包可能先装，此时只能报告不能中止
        self.assertIn("grub_args.sh lacks --require-entry", tail)
        # 收敛要在删掉旧包文件之后做，否则菜单会写下一条随后消失的条目
        self.assertNotIn("grub_args.sh", post)
        # 断言在 initramfs 之后：此时重生成的菜单行才带正确的 initrd
        self.assertIn("dracut --force", post)

    def test_orphan_initramfs_swept(self):
        """旧内核的 initramfs 不随旧包删除，不清会在 /boot 里越积越多。"""
        post = body(self.text, "post", "core")
        tail = body(self.text, "posttrans", "core")
        self.assertIn("for img in /boot/initramfs-*.img; do", tail)
        self.assertIn("rel=${img##*/initramfs-}", tail)
        # kdump 镜像与内核镜像同名前缀，去掉后缀才落在同一个判据上
        self.assertIn("*kdump) rel=${rel%kdump} ;;", tail)
        self.assertIn('[ -e "/boot/vmlinuz-${rel}" ] || rm -f "${img}"', tail)
        # 判据是「同名 vmlinuz 是否还在」：这只有删完旧包文件才成立
        self.assertNotIn("initramfs-*.img", post)

    def test_initramfs_unowned(self):
        lines = self.text.splitlines()
        secs = spec_lint.parse_secs(lines)
        for pos, (name, _arg, num) in enumerate(secs):
            if name != "files":
                continue
            end = secs[pos + 1][2] - 1 if pos + 1 < len(secs) else len(lines)
            self.assertNotIn("initramfs", "\n".join(lines[num:end]))

    def test_check_required_configs(self):
        check = body(self.text, "check")
        for item in REQUIRED:
            self.assertIn("assert_cfg '%s'" % item, check)

    def test_check_forbidden_configs(self):
        check = body(self.text, "check")
        for item in FORBIDDEN:
            self.assertIn("assert_cfg_off %s" % item, check)
            self.assertNotIn("assert_cfg '# %s is not set'" % item, check)
        # 判定必须落在赋值行上：两种合规形态（not set 行、整行不存在）都放过，
        # 只有真正写进 .config 的 =y/=m/=n/字符串才算启用。
        self.assertIn('grep -q "^$1=" %{ksrc}/.config', check)

    def test_check_names_failures(self):
        check = body(self.text, "check")
        self.assertIn("check: config assertion failed: %s", check)
        self.assertIn("check: %s must not be enabled", check)
        self.assertIn("check: missing or empty: %s", check)
        self.assertNotIn("\ntest -s ", "\n" + check)

    def test_check_reads_vmlinux(self):
        check = body(self.text, "check")
        self.assertIn("readelf -h %{ksrc}/vmlinux", check)
        self.assertNotIn("readelf -h %{buildroot}", check)

    def test_headers_layout(self):
        self.assertNotIn("/usr/include/uapi", self.text)
        self.assertIn("%{_includedir}/*", body(self.text, "files", "headers"))

    def test_kernel_identity(self):
        main = norm(self.text.split("%package core")[0])
        core = norm(body(self.text, "package", "core"))
        modules = norm(body(self.text, "package", "modules"))
        self.assertIn("Provides: kernel = %{kernel_version}", main)
        self.assertIn("Provides: installonlypkg(kernel)", main)
        self.assertIn("Obsoletes: kernel", main)
        self.assertIn("Provides: kernel-core = %{kernel_version}", core)
        self.assertIn("Provides: kernel-uname-r = %{kernel_release}", core)
        self.assertIn("Obsoletes: kernel-core", core)
        self.assertIn("Provides: kernel-modules = %{kernel_version}", modules)
        self.assertIn("Obsoletes: kernel-modules", modules)

    def test_installonly_on_owner(self):
        """install-only 必须同时落在 core 与 modules 上。

        只在主包声明时，dnf 只把主包当 install-only：升级时旧主包留在盘上并
        仍要求旧 core，而 core 可被替换，事务解析判冲突（0.0.4-12 的 285H
        现场）。三者同批 install-only 才能让新旧内核并行、升级成立。
        """
        core = norm(body(self.text, "package", "core"))
        modules = norm(body(self.text, "package", "modules"))
        self.assertIn("Provides: installonlypkg(kernel)", core)
        self.assertIn("Provides: installonlypkg(kernel)", modules)

    def test_no_debuginfo(self):
        self.assertIn("%global debug_package %{nil}", self.text)


if __name__ == "__main__":
    unittest.main()
