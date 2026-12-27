# SPDX-License-Identifier: AGPL-3.0-or-later
# ===========================================================================
# airymaxos-kernel — AirymaxOS 内核配方
#
# 职责：
#   1. 以仓库内 kernel/ 工作树为唯一源码事实源，按 70-build-system/
#      02-kconfig-system.md §7.1 的基线 + 片段合并方式生成 .config；
#   2. 产出可引导镜像、模块树、UAPI 头文件与外部模块开发树；
#   3. 在目标机安装期生成与内核版本严格对应的 initramfs。
#
# 配置基线（0.0.3-2 起）：
#   x86/arm64 取 openeuler_defconfig。此前用 defconfig（x86 即精简的
#   x86_64_defconfig），其中没有 NVMe/IGC，B50 这类 NVMe-only 机器装完
#   无法挂载根分区。openeuler_defconfig 是唯一在这两个架构上同时覆盖
#   NVMe、RTL8852BE（rtw89）与服务器网卡的完整基线。riscv64/loongarch64
#   无该文件，仍取各自架构自带基线。
#
# 源码包：airymaxos-kernel-<kernel_version>.tar.gz 由 scripts/build-kernel.sh
# 从 kernel/ 工作树确定性导出（git archive | gzip -n），不在仓库内落盘，
# 故以 spec-lint 生成式源码声明豁免存在性检查。
#
# BPF 字节码：探针源码在 system/obs/ebpf/，以 source-root 声明为 Source1，
# 由本配方以 clang -target bpf 编译，随 core 子包分发到
# /usr/lib/airymaxos/bpf/（OS-STD-OBS-014）。字节码不含架构偏移，四架构
# 共用同一份对象；加载器 airy-bpf 是出树验证工具，不入镜像。
#
# 与 190-distribution/01-rpm-packaging.md 的口径差异（已在 M-25 注记登记）：
#   - 文档 §3.1 的 Source1/Source2、patches/、services/ 在 kernel/ 中不存在，
#     本配方只消费真实存在的工作树内容；
#   - 文档使用 6.6.0，实际内核 Makefile 的稳定版更高，以工作树为准；
#   - 文档 §1.4 的 debuginfo 包与 §3.1/§3.5 的包矩阵冲突，本配方按后者
#     产出 core/modules/headers/devel/tools，不拆 debuginfo；
#   - initramfs 是安装期产物，任何子包都不拥有它，只由 %%post 生成并校验。
#
# 引导镜像选择：
#   Kbuild 的可引导镜像随配置变化（arm64/riscv 可能是 Image.gz 或
#   vmlinuz.efi，loongarch 可能是 vmlinux.efi 或 vmlinuz.efi），硬编码单一
#   路径必然与配置漂移。本配方统一以 make -s image_name 取当前配置的可引导
#   镜像，安装为 /boot/vmlinuz-<release>。
#
# 交叉构建：
#   调用方以 --define "cross_prefix <前缀>" 传入交叉工具链前缀，配方在各
#   make 调用点条件展开为 CROSS_COMPILE；未定义该宏即原生构建。
#
# 交叉构建的发布边界：
#   Kbuild 的 hostprogs（scripts/ 下的 modpost、unifdef、asn1_compiler 等，
#   以及 objtool、resolve_btfids）由构建机的 HOSTCC 编译，架构与目标包不同。
#   它们装入 devel 树后既无法在目标机执行（Exec format error），又会让
#   brp-strip 以目标 binutils 解析失败。故交叉构建只发布与目标架构一致的
#   内容，这些可执行文件不装入；目标机执行 make modules_prepare 时从随包的
#   scripts/ 源码重建。原生构建不受影响，仍按惯例发布预编译工具。
#
# 工具子包：
#   perf 与 bpftool 需要目标架构的 sysroot，只有在目标架构与构建机一致时
#   才产出 airymaxos-kernel-tools；交叉构建跳过该子包，不产出空壳。
#
# 内核身份声明（M-15）：
#   AirymaxOS 是单内核发行版，二进制包名带 airymaxos- 前缀；而 Anaconda 在
#   bootloader 阶段按 "kernel" 这一包身份挑选要写入引导项的内核，上层包也
#   常以 kernel-headers/kernel-devel 表达构建依赖。故主包声明上游内核身份
#   与 install-only 语义，core/modules/headers 三个子包同构声明 kernel-core
#   /kernel-modules/kernel-headers 身份，使 dnf 在解析这些依赖时命中本包并
#   替换上游对应包，避免同机出现两套内核树或两套 UAPI 头（后者会直接造成
#   /usr/include 文件冲突，使装机事务失败）。
#
# Author: Liren Wang <wangliren@spharx.cn>
# Version: 0.0.5
# ===========================================================================

%global airy_version 0.0.5
%{!?airy_release:%global airy_release 1}
%global kernel_version 6.6.166
# 本地版本里带上构建号。uname -r 是内核在 /boot、/usr/lib/modules 与
# 引导项里的唯一身份：只写 -alk 时，补丁级升级前后 uname -r 完全相同，
# 新包会原地覆盖旧包的同名 vmlinuz 与模块树，旧内核实体不复存在，装机后
# 没有可回退的第二个引导项。带上 %%{airy_release} 后每次构建是一个独立
# 身份，install-only 语义才有意义（旧内核留在盘上，引导菜单可选）。
%global kernel_local -alk.%{airy_release}
%global kernel_release %{kernel_version}%{kernel_local}
# 固件闭包的 ABI 名。派生自 %%(kernel_version)，与 airymaxos-firmware 的
# %%(kernel_abi) 逐字一致，由 tests/tools/test_fw_contract.py 断言。
%global kernel_abi %{kernel_version}
%global ksrc %{_builddir}/airymaxos-kernel-%{kernel_version}
%global debug_package %{nil}

# rpm 在 %%install 收尾执行 __spec_install_post，其中的 brp-strip 按
# `file` 报出的「ELF ... not stripped」选件，内核模块同样命中：strip -g
# 重写 ELF 时把追加在文件尾的 PKCS#7、12 字节 module_signature 与魔数
# 一并丢弃。签名在 %%install 里由 Makefile.modinst 的 sign 步骤正确写入，
# 随即被这一步删掉，%%check 只看到「全部模块无签名尾部」——症状在
# %%check，根因在打包后处理，补签只会被同一步再删一次（0.0.3-7 的补签
# 分支因此无效）。内核自带 scripts/package/kernel.spec 同样覆盖该宏，
# 只保留 brp-compress。此处取 %%nil 一并跳过去符号与字节码编译：本包无
# .py/.a/man，模块在 modules_install 已按 INSTALL_MOD_STRIP=1 去过调试
# 信息，perf 与 bpftool 在 %%install 内显式 strip。
%global __spec_install_post %{nil}
%global native %(test "%{_target_cpu}" = "$(uname -m)" && echo 1 || echo 0)

%ifarch x86_64
%global karch x86
%global kdir x86
%global kbase openeuler_defconfig
%endif

%ifarch aarch64
%global karch arm64
%global kdir arm64
%global kbase openeuler_defconfig
%endif

%ifarch riscv64
%global karch riscv
%global kdir riscv
%global kbase defconfig
%endif

# loongarch 上游不提供 arch/loongarch/configs/defconfig，`make defconfig`
# 在该架构上必然失败，取唯一可用的通用基线 loongson3_defconfig。
%ifarch loongarch64
%global karch loongarch
%global kdir loongarch
%global kbase loongson3_defconfig
%endif

# 所有内核 make 调用统一走 kmake：架构与交叉前缀只在此处定义一次。
%global kenv ARCH=%{karch} %{?cross_prefix:CROSS_COMPILE=%{cross_prefix}}
%global kmake make -C %{ksrc} %{kenv}

# 打包后处理已整体关掉（见文件头 __spec_install_post），brp-strip 不再运行；
# __strip 的唯一消费者是 %%install 末尾对 airymax-perf 与 airymax-bpftool 的
# 显式去符号。工具变量仍随交叉前缀切换，使两种构建取同一个变量名而不是
# 各自写死 /usr/bin/strip。
%if %{?cross_prefix:1}%{!?cross_prefix:0}
%global __strip %{cross_prefix}strip
%global __objdump %{cross_prefix}objdump
%endif

Name:           airymaxos-kernel
Version:        %{airy_version}
Release:        %{airy_release}%{?dist}
Summary:        AirymaxOS kernel with the airy security subsystem
License:        GPL-2.0-only OR AGPL-3.0-or-later
URL:            https://atomgit.com/openairymax/agent-linux
ExclusiveArch:  x86_64 aarch64 riscv64 loongarch64

# spec-lint: generated-source airymaxos-kernel-%{kernel_version}.tar.gz
Source0:        airymaxos-kernel-%{kernel_version}.tar.gz

# spec-lint: source-root ../../../system/obs/ebpf
Source1:        airy_probe.bpf.c

BuildRequires:  bc
BuildRequires:  bison
# clang 在四架构都需要：BPF 字节码（Source1）以 -target bpf 编译，产物与
# 宿主架构无关，交叉构建同样执行；python3 运行 scripts/bpf_doc.py 生成
# bpf_helper_defs.h，字节码因此与内核 UAPI 同源，不依赖宿主 libbpf 版本。
BuildRequires:  clang
BuildRequires:  elfutils-libelf-devel
BuildRequires:  flex
BuildRequires:  gcc
BuildRequires:  libtraceevent-devel
BuildRequires:  make
BuildRequires:  openssl-devel
BuildRequires:  python3
BuildRequires:  python3-devel
BuildRequires:  rsync
BuildRequires:  zlib-devel
# tools 子包只在本机架构构建：bpftool 的 skeleton 通过 clang 编译并以
# llvm-strip 瘦身，perf 依赖 libcap/libnuma/sdt/libdw。交叉构建不产出
# tools，故这些依赖随之只在原生构建时声明。
%if %{native}
BuildRequires:  elfutils-devel
BuildRequires:  libcap-devel
BuildRequires:  llvm
BuildRequires:  numactl-devel
BuildRequires:  systemtap-sdt-devel
%endif
Requires:       airymaxos-kernel-core = %{version}-%{release}
Requires:       airymaxos-kernel-modules = %{version}-%{release}
# 固件闭包与内核 ABI 同源（FW-02）。此前固件只由基底仓库的 linux-firmware
# 提供，内核与固件的对应关系没有一处声明，固件滚动后谁都不红：BE200 缺
# gl-c0-fm-c0、regulatory.db 未装都到装机后读 dmesg 才发现。库内包
# airymaxos-firmware 提供这个名字，它同时 Requires 清单里的固件提供包，
# 于是“内核在、固件半套”在事务阶段就不成立。
Requires:       airymaxos-firmware-%{kernel_abi}
Provides:       kernel = %{kernel_version}
Provides:       installonlypkg(kernel)
Obsoletes:      kernel

%description
AirymaxOS kernel package. It carries the upstream 6.6 longterm tree plus the
airy security subsystem, and it is the only kernel that AirymaxOS images
install.

%package core
Summary:        AirymaxOS kernel image
Requires(post): dracut
# initramfs 由 core 的 %%post 生成，生成时必须已经能看见本版本的模块树。
# 若只依赖主包的 Requires，core 与 modules 之间没有先后约束，装机事务里
# 二者谁先落盘由 rpm 自行排序：modules 后到时 initramfs 里没有本版本的
# 模块，装机后首次启动即找不到根设备。把顺序写成显式依赖，事务排序就
# 不再是实现细节。
Requires:       airymaxos-kernel-modules = %{version}-%{release}
Provides:       kernel-core = %{kernel_version}
Provides:       kernel-uname-r = %{kernel_release}
# install-only 必须落在真正持有内核二进制的子包上。此前只由主包声明，dnf
# 就只把主包当 install-only：升级时旧主包留在盘上、其精确依赖仍要求旧
# core = 旧 NEVR，而 core 又不在 install-only 之列，于是 dnf 一边要换掉
# 旧 core、一边要满足旧主包，两条同时成立即判冲突，0.0.4-12 的
# `dnf upgrade` 因此在事务解析阶段就失败。core 与 modules 一并声明后，
# 新旧两套并行存在，旧主包的依赖由旧 core 满足，升级才成立。
Provides:       installonlypkg(kernel)
Obsoletes:      kernel-core

%description core
Bootable kernel image for AirymaxOS. Installation generates the matching
initramfs and converges the boot menu onto it. The package also carries the
compiled eBPF probe object under /usr/lib/airymaxos/bpf/.

%package modules
Summary:        AirymaxOS kernel modules
Requires(post): kmod
Provides:       kernel-modules = %{kernel_version}
# 与 core 同批 install-only：模块树按 uname-r 分目录，旧内核要能回退，
# 它那一套模块就必须同时在盘上。理由见 core 段对升级冲突的说明。
Provides:       installonlypkg(kernel)
Obsoletes:      kernel-modules

%description modules
Loadable modules matching the AirymaxOS kernel image.

%package headers
Summary:        AirymaxOS kernel UAPI headers
# 内核身份声明（M-15）的 headers 腿：glibc-devel 等上层包以
# "kernel-headers" 表达构建依赖，若本包不声明该身份，dnf 会把上游
# kernel-headers 一并纳入事务，两份 /usr/include/linux/* 直接文件冲突，
# anaconda 在事务阶段转入交互问句直至超时。声明身份并 Obsoletes 上游
# 包，与 core/modules 的做法保持一致，保证同机只有一套 UAPI 头。
Provides:       kernel-headers = %{kernel_version}
Obsoletes:      kernel-headers

%description headers
User space API headers exported by the AirymaxOS kernel.

%package devel
Summary:        AirymaxOS kernel development tree
Requires:       airymaxos-kernel-headers = %{version}-%{release}

%description devel
Headers, scripts and symbol maps needed to build external kernel modules
against the AirymaxOS kernel.

%if %{native}
%package tools
Summary:        AirymaxOS kernel performance and BPF tools

%description tools
Perf and bpftool built from the AirymaxOS kernel tree.
%endif

%prep
%setup -q -n airymaxos-kernel-%{kernel_version}
cp configs/defconfig-agent airymax-agent.fragment
cp arch/%{kdir}/configs/airy_defconfig airymax-local.fragment
printf 'CONFIG_LOCALVERSION="%{kernel_local}"\n' >> airymax-local.fragment

%build
cd %{ksrc}
SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-1468923400}"
export SOURCE_DATE_EPOCH
export KBUILD_BUILD_USER=airymax
export KBUILD_BUILD_HOST=build
export KBUILD_BUILD_TIMESTAMP
KBUILD_BUILD_TIMESTAMP="$(date -u -d "@${SOURCE_DATE_EPOCH}" \
    '+%%Y-%%m-%%d %%H:%%M:%%S')"
export KCFLAGS="-ffile-prefix-map=%{ksrc}=."

%{kmake} %{kbase}
sh scripts/kconfig/merge_config.sh -m .config airymax-agent.fragment
sh scripts/kconfig/merge_config.sh -m .config airymax-local.fragment
%{kmake} olddefconfig
%{kmake} %{?_smp_mflags} all modules
# OS-STD-OBS-014：字节码随 core 分发，供 Agent 重载时引用。交叉构建走同一
# 条命令：clang 的 bpf 目标只产出字节码，四架构得到同一份对象。
#
# 头文件必须取自本内核导出的 UAPI。-target bpf 让 clang 丢掉目标三元组，
# 默认搜索面里没有 Debian 系的多架构目录；只给 tools/lib 时 <linux/bpf.h>
# 会落到宿主的 /usr/include，随后 <linux/types.h> 找不到 <asm/types.h> 而
# 中断打包（宿主装的是哪一版 linux-libc-dev 也就成了隐式构建输入）。
# headers_install 是内核自己导出 UAPI 的规范途径，按各架构 Kbuild 的
# mandatory-y 生成 asm/types.h；tools/lib 让 <bpf/bpf_helpers.h> 解析到
# 树内同名头。两者合起来，字节码只与本内核的 UAPI 对齐，宿主装没装 libbpf、
# 装的是哪个版本，都不改变打包结果。debug 前缀映射去掉构建机路径。
#
# 导出目录先自查再编译：缺头时在这里给出可读的一句话，而不是让 clang 在
# 四十分钟后抛一串 include 栈。
%{kmake} headers_install INSTALL_HDR_PATH=%{ksrc}/_uapi
for hdr in linux/bpf.h linux/types.h asm/types.h; do
    test -f "%{ksrc}/_uapi/include/${hdr}" || {
        printf 'build: 缺少导出的 UAPI 头 %s\n' "${hdr}" >&2
        exit 1
    }
done
python3 %{ksrc}/scripts/bpf_doc.py --header \
    --file %{ksrc}/tools/include/uapi/linux/bpf.h \
    > %{ksrc}/tools/lib/bpf/bpf_helper_defs.h
clang -g -O2 -target bpf -I %{ksrc}/_uapi/include -I %{ksrc}/tools/lib \
    -fdebug-prefix-map=%{ksrc}=. -fdebug-prefix-map=%{_sourcedir}=. \
    -c %{SOURCE1} -o %{ksrc}/airy_probe.bpf.o
%if %{native}
# 目标机与构建机的运行库版本并不相同：构建机若自动探测到 python3.12
# 或 libLLVM 18，产物会带上目标机没有的 DT_NEEDED，包在 285H 上因
# 依赖不可满足而无法安装（实测 tools 子包依赖 libpython3.12 与
# libLLVM.so.18.1，而目标机是 libstdc++ 12 / OpenSSL 3.0 / elfutils 0.190）。
# perf 不启用 python/perl 脚本扩展。bpftool 只保留 libcap 与 CO-RE 探测：
# 特性探测的「全特性」捷径会把 llvm/libbfd 一并记为可用，单改 LLVM_CONFIG
# 拦不住它，随后代码按 HAVE_LLVM_SUPPORT 编译却拿不到头文件而中断；即便
# 编过也会链上构建机的 libbfd，与目标机 binutils 的 soname 不一致。显式列出
# FEATURE_TESTS 让 llvm 与 libbfd 都走「未探测」分支，反汇编能力按设计缺席，
# 其余 btf/prog/map 能力不依赖它们。检查阶段禁止这些宿主运行库回流。
make -C tools/perf %{?_smp_mflags} NO_LIBPYTHON=1 NO_LIBPERL=1
make -C tools/bpf/bpftool %{?_smp_mflags} \
    FEATURE_TESTS='clang-bpf-co-re libcap'
%endif

%install
img="$(%{kmake} -s image_name)"
install -d -m 0755 %{buildroot}/boot
install -m 0755 "%{ksrc}/${img}" %{buildroot}/boot/vmlinuz-%{kernel_release}
# 内核身份三件套（D-12）：/boot 只有 vmlinuz 时，目标机上核对「跑的是不是
# 这个内核、配置是否与包一致」只剩 /proc/config.gz 一条路，缺符号表也没有
# crash/kdump 与 ftrace 的现场取证依据。发行版惯例是同名的 config-<release>
# 与 System.map-<release>，随 core 子包发布。
install -m 0644 %{ksrc}/.config \
    %{buildroot}/boot/config-%{kernel_release}
install -m 0644 %{ksrc}/System.map \
    %{buildroot}/boot/System.map-%{kernel_release}

%{kmake} INSTALL_MOD_PATH=%{buildroot}/usr INSTALL_MOD_STRIP=1 \
    modules_install
# 此处不再补签。scripts/Makefile.modinst 在 CONFIG_MODULE_SIG_ALL=y 时已按
# install → strip → sign 的顺序调用 scripts/sign-file，签名随模块一同装入；
# 0.0.3-7 的补签分支依据 readelf -S 找 .module_sig 段，而真实签名是追加在
# 文件尾部的 PKCS#7 + module_signature + 魔数，该判据恒为假，补签反而会在已
# 签模块上再叠一份 PKCS#7。签名是否齐全由 %%check 按尾部结构判定。
# 曾被误判为「未签名」的第二个原因在打包后处理：brp-strip 会把这里的签名
# 整段剥掉，已在文件头以 __spec_install_post 关掉，补签在此处写什么都没有
# 意义——它同样逃不过那一步。
rm -f %{buildroot}/usr/lib/modules/%{kernel_release}/build \
      %{buildroot}/usr/lib/modules/%{kernel_release}/source

# OS-STD-OBS-014：字节码与 vmlinuz 同包分发，路径取设计锚点给定的
# /usr/lib/airymaxos/bpf/，Agent 重载探针时按该路径取对象。
install -d -m 0755 %{buildroot}/usr/lib/airymaxos/bpf
install -m 0644 %{ksrc}/airy_probe.bpf.o \
    %{buildroot}/usr/lib/airymaxos/bpf/

%{kmake} INSTALL_HDR_PATH=%{buildroot}/usr headers_install
rm -f %{buildroot}/usr/.install

ksrc_devel=%{buildroot}/usr/src/kernels/%{kernel_release}
install -d -m 0755 "$ksrc_devel"
for file in Makefile .config System.map Module.symvers; do
    install -m 0644 "%{ksrc}/${file}" "$ksrc_devel/${file}"
done
cp -a %{ksrc}/include "$ksrc_devel/include"
cp -a %{ksrc}/scripts "$ksrc_devel/scripts"
%if !%{native}
# 构建机 ELF 不随交叉包发布：目标机无法执行，单个工具就是数兆的载荷。
find "$ksrc_devel/scripts" -type f -perm -u+x |
while IFS= read -r prog; do
    if [ "$(od -An -tx1 -N4 "$prog" | tr -d ' \n')" = 7f454c46 ]; then
        rm -f "$prog"
    fi
done
%endif
install -d -m 0755 "$ksrc_devel/arch/%{kdir}"
cp -a %{ksrc}/arch/%{kdir}/include "$ksrc_devel/arch/%{kdir}/include"
install -m 0644 %{ksrc}/arch/%{kdir}/Makefile \
    "$ksrc_devel/arch/%{kdir}/Makefile"
%if %{native}
for tool in tools/objtool/objtool tools/bpf/resolve_btfids/resolve_btfids; do
    if [ -x "%{ksrc}/${tool}" ]; then
        install -D -m 0755 "%{ksrc}/${tool}" "$ksrc_devel/${tool}"
    fi
done
%endif
find "$ksrc_devel" -type f \( -name '*.o' -o -name '*.o.*' \
    -o -name '*.ko' -o -name '*.cmd' -o -name '*.a' -o -name '*.mod' \
    -o -name '*.mod.*' \) -delete

%if %{native}
install -d -m 0755 %{buildroot}%{_bindir}
install -m 0755 %{ksrc}/tools/perf/perf \
    %{buildroot}%{_bindir}/airymax-perf
install -m 0755 %{ksrc}/tools/bpf/bpftool/bpftool \
    %{buildroot}%{_bindir}/airymax-bpftool
# 打包后处理已被关掉（见文件头 __spec_install_post 的说明），这两个二进制
# 的调试信息改为在此处去除：它们进 ISO 载荷，未去符号时单个 perf 就多出
# 数十兆。
%{__strip} -g %{buildroot}%{_bindir}/airymax-perf \
    %{buildroot}%{_bindir}/airymax-bpftool
%endif

ln -sfn /usr/src/kernels/%{kernel_release} \
    %{buildroot}/usr/lib/modules/%{kernel_release}/build
ln -sfn /usr/src/kernels/%{kernel_release} \
    %{buildroot}/usr/lib/modules/%{kernel_release}/source

%check
# 断言必须自带失败原因：grep/test 的静默失败在 CI 只呈现为一行
# "Bad exit status (%%check)"，配合 log_tail 的截尾窗口，定位只能靠重跑。
# 两个辅助函数成功时零输出，失败时把判据写到 stderr 再退出，
# 不依赖 rpm 给 scriptlet 传的 -e。
assert_cfg()
{
    if ! grep -qxE "$1" %{ksrc}/.config; then
        printf 'check: config assertion failed: %s\n' "$1" >&2
        exit 1
    fi
}

# 负向断言按「未启用」判定，不按字面行判定。kconfig 只对**可见**符号写
# "# CONFIG_X is not set"；父符号被关掉时整行不存在，字面断言就成了假失败，
# 而配置其实完全符合要求。riscv64 的发布腿正是这样断的：基线 defconfig 没有
# CONFIG_IMA，IMA_LOAD_X509 随 IMA 整块不可见，产物「没开」却被判成「没关」。
assert_cfg_off()
{
    if grep -q "^$1=" %{ksrc}/.config; then
        printf 'check: %s must not be enabled\n' "$1" >&2
        exit 1
    fi
}

assert_file()
{
    if [ ! -s "$1" ]; then
        printf 'check: missing or empty: %s\n' "$1" >&2
        exit 1
    fi
}

assert_cfg 'CONFIG_SECURITY=y'
# Landlock 沙箱前置（P-19/CA-076）：CONFIG_LSM 里早已列出 landlock，但
# 缺这一项时内核根本不编入 Landlock，装机后 airy-landlock 只能报 abi=0。
assert_cfg 'CONFIG_SECURITY_LANDLOCK=y'
assert_cfg 'CONFIG_SECURITY_AIRY=y'
assert_cfg 'CONFIG_AIRY_SYSCALL=y'
assert_cfg 'CONFIG_AIRY_COREKERN=y'
assert_cfg 'CONFIG_AIRY_LOG=y'
assert_cfg 'CONFIG_AIRY_IPC=y'
assert_cfg 'CONFIG_AIRY_AGENT_TRACING=y'
assert_cfg 'CONFIG_AIRY_CAP_TABLE_SIZE=1024'
assert_cfg 'CONFIG_IO_URING=y'
assert_cfg 'CONFIG_USER_NS=y'
assert_cfg 'CONFIG_LOCALVERSION="%{kernel_local}"'
# 非特权 BPF 门禁（T23）：x86 的 spectre_v2_select_mitigation() 在 eIBRS
# 生效且 unprivileged_ebpf_enabled() 为真时打印一条 Spectre V2 告警。该行
# 在 0.06 s 由内核自己发出，早于任何 sysctl.d，运行期写 sysctl 消除不掉；
# 只能由编译期默认值决定（=y 使初值为 2，永久关闭）。非特权 BPF 本身就是
# 可利用的攻击面，关闭是加固而不是掩盖。基线若把这一项改回 not set，必须
# 在此处中断打包，而不是留到装机后的启动日志里。
assert_cfg 'CONFIG_BPF_UNPRIV_DEFAULT_OFF=y'
# 可编程探针前置（OS-KER-106）：这七项在四架构片段里都已写入，但 merge_config
# 之后若依赖不满足会被 olddefconfig 丢掉。缺失时字节码照样进镜像、探针却挂不
# 上去，故障要留到 285H 才显形；因此在打包阶段中断。
assert_cfg 'CONFIG_BPF=y'
assert_cfg 'CONFIG_BPF_SYSCALL=y'
assert_cfg 'CONFIG_BPF_JIT=y'
assert_cfg 'CONFIG_BPF_JIT_ALWAYS_ON=y'
assert_cfg 'CONFIG_BPF_EVENTS=y'
assert_cfg 'CONFIG_KPROBES=y'
assert_cfg 'CONFIG_DEBUG_INFO_BTF=y'
# 实时带宽门禁（T23）：RT_GROUP_SCHED=y 时 systemd 把叶子单元的
# cpu.rt_runtime_us 置 0，rtkit-daemon 连自己的 canary/watchdog 线程都提不到
# SCHED_RR，每次开机刷二十余条 err 日志，桌面音频也拿不到实时优先级。
# 该项回退必须在打包阶段中断，而不是留到装机后的启动日志里。
assert_cfg_off CONFIG_RT_GROUP_SCHED
# 完整性内建密钥门禁（T23）：产品不发布 /etc/keys/x509_ima.der 与
# x509_evm.der，打开 LOAD_X509 只会让内核在 ima_init()/evm_init() 各打印
# 一条 "integrity: Unable to open file"。密钥链到位前这两项必须关闭。
# riscv64/loongarch64 的基线 defconfig 不含 CONFIG_IMA，这两个符号在那里不可见，
# 故判据只能落在「未启用」。两架构缺 IMA 是与 x86/arm64 的真实差异，0.0.5 需
# 裁定是补齐三架构的 INTEGRITY/IMA，还是统一关闭；本版只记录差异、不动基线
# （铁律①：内核配置变更一律顺延；唯一例外是下面触控板那条 LPSS ID 补丁，
# 由用户裁定在本版交付），也不在此处用断言把差异抹平。
assert_cfg_off CONFIG_IMA_LOAD_X509
assert_cfg_off CONFIG_EVM_LOAD_X509
# 引导期驱动门禁（OP-P0-01）：B50 为 NVMe-only 存储，缺 NVMe 时装载后的
# 系统无法挂载根分区；I226-V 有线走 igc，RTL8852BE 无线走 rtw89_8852be。
# 基线回退（如误改回 defconfig）必须在此处中断打包，而不是留到装机现场。
%ifarch x86_64
assert_cfg '^CONFIG_BLK_DEV_NVME=[ym]$'
assert_cfg '^CONFIG_IGC=[ym]$'
assert_cfg '^CONFIG_RTW89_8852BE=[ym]$'
# 触控板门禁（ARL-H 平台）：触控板 ELAN06FA 挂在 \_SB.PC00.I2C0，
# 即 PCI 00:15.0（8086:7778）。该功能由 intel-lpss-pci 认领并创建 platform
# 设备，再由 i2c-designware-platform 绑定，i2c_hid_acpi 才有适配器可挂。
# 基线已给出前两段（=y 与 =m）；实测缺的是 intel_lpss_pci_ids[] 里的 ARL-H
# 条目：lspci -k 对 00:15.x/00:19.x 五个功能全部「Kernel driver in use」
# 为空，/sys/bus/i2c/devices 只剩一个 DMI 适配器，/proc/bus/input/devices
# 没有触控板条目。该 ID 表是本树维护的补丁，换基线时最容易整段丢，故配置
# 两段与源码条目都在此断言。打开 CONFIG_I2C_DESIGNWARE_PCI 不是修法：它的
# ID 表没有任何 Intel 条目，认领不到这几个功能，只会让人误以为已修。
assert_cfg '^CONFIG_MFD_INTEL_LPSS_PCI=y$'
assert_cfg '^CONFIG_I2C_DESIGNWARE_PLATFORM=[ym]$'
if ! grep -q 'PCI_VDEVICE(INTEL, 0x7778)' %{ksrc}/drivers/mfd/intel-lpss-pci.c
then
    printf 'check: intel-lpss 缺 ARL-H 的 8086:7778 条目（补丁在换基线时丢了）\n' >&2
    exit 1
fi
# 显示通路门禁（真机缺陷 D-06/D-08）：没有 i915/xe 时，simpledrm 是唯一
# 能提供 /dev/dri 的驱动，merge_config 若因依赖不满足把这两项丢掉，
# 装机后桌面会退到 efifb 且无法再被发现。
# CONFIG_DRM 也要守：DRM_SIMPLEDRM 是 tristate 且 depends on DRM，base
# defconfig 里 DRM=m 时 =y 会被静默压成 =m，simpledrm 又因缺 modalias
# 无法被 udev 加载，等于整条显示通路失效。
assert_cfg 'CONFIG_DRM=y'
assert_cfg 'CONFIG_SYSFB_SIMPLEFB=y'
assert_cfg 'CONFIG_DRM_SIMPLEDRM=y'
%endif
assert_file %{buildroot}/boot/vmlinuz-%{kernel_release}
assert_file %{buildroot}/boot/config-%{kernel_release}
assert_file %{buildroot}/boot/System.map-%{kernel_release}
assert_file %{ksrc}/System.map
if ! readelf -h %{ksrc}/vmlinux >/dev/null 2>&1; then
    printf 'check: unreadable ELF: %s\n' %{ksrc}/vmlinux >&2
    exit 1
fi
# OS-STD-OBS-014：字节码随 core 分发，装机后由 Agent 按固定路径加载。
bpf_obj=%{buildroot}/usr/lib/airymaxos/bpf/airy_probe.bpf.o
assert_file "$bpf_obj"
# e_ident 16 字节 + e_type(ET_REL) + e_machine(EM_BPF=247) 固定为这一串；
# clang 若退回宿主目标（x86/aarch64/riscv/loongarch 的 ELF），此处即断。
if [ "$(od -An -tx1 -N20 "$bpf_obj" | tr -d ' \n')" \
    != 7f454c460201010000000000000000000100f700 ]; then
    printf 'check: not a BPF object: %s\n' "$bpf_obj" >&2
    exit 1
fi
# .BTF 是 285H 侧 bpftool 与 Agent 解析 map、程序类型、类型布局的前提。
if ! readelf -S "$bpf_obj" | grep -q '\.BTF'; then
    printf 'check: no .BTF section: %s\n' "$bpf_obj" >&2
    exit 1
fi
# 模块签名门禁：签名不是 ELF 段。scripts/sign-file 把 PKCS#7、12 字节
# module_signature 与魔数 "~Module signature appended~\n" 依次追加在 .ko
# 尾部，kernel/module/signing.c 的 module_sig_check() 按同一顺序读取；以
# readelf -S 找 .module_sig 段的判据对真实模块恒为假，缺一个就中断打包。
# 签名缺失只在装机后以 taint 8192 显形，打开 SIG_FORCE 后则表现为全部模块
# 拒载。结构自洽与运行期污染位由 ci/gates/module-signature.sh 在镜像树上
# 复核，两处判据同源。
if grep -qx 'CONFIG_MODULE_SIG_ALL=y' %{ksrc}/.config; then
    unsigned=0
    total=0
    # 按行读取而非 -print0 + read -d ''，也不用进程替换：scriptlet 由
    # /bin/sh 执行（rpm 默认，构建机上即 dash），这些是 bash 扩展，
    # dash 直接语法错误。kbuild 生成的模块路径只含 [A-Za-z0-9_./+-]，
    # 无换行，按行不丢不重；find 先写临时文件，循环重定向进当前 shell，
    # 计数器在循环之后仍然可用（管道会把计数器丢在子 shell 里）。
    kolist="$(mktemp)"
    find %{buildroot}/usr/lib/modules/%{kernel_release} \
        -name '*.ko' > "${kolist}"
    while IFS= read -r ko; do
        total=$((total + 1))
        # tr 先去掉二进制字节里的 NUL 再进命令替换：未签名的模块尾部是
        # 任意字节，直接替换会让 bash 对每个模块打一行「ignored null byte」，
        # 两千余条告警把「哪几个模块没签」埋掉。去掉 NUL 不影响判定——魔数
        # 本身不含 NUL。
        if [ "$(tail -c 28 "${ko}" | tr -d '\000')" \
            != '~Module signature appended~' ]; then
            unsigned=$((unsigned + 1))
            if [ "${unsigned}" -le 3 ]; then
                echo "unsigned module: ${ko}"
            fi
        fi
    done < "${kolist}"
    rm -f "${kolist}"
    echo "module signatures: $((total - unsigned))/${total} signed"
    if [ "${total}" -le 0 ]; then
        printf 'check: no modules under %s\n' \
            %{buildroot}/usr/lib/modules/%{kernel_release} >&2
        exit 1
    fi
    if [ "${unsigned}" -ne 0 ]; then
        printf 'check: %s of %s modules unsigned\n' \
            "${unsigned}" "${total}" >&2
        exit 1
    fi
fi
%if %{native}
assert_file %{ksrc}/tools/perf/perf
assert_file %{ksrc}/tools/bpf/bpftool/bpftool
for tool in %{ksrc}/tools/perf/perf %{ksrc}/tools/bpf/bpftool/bpftool; do
    if readelf -d "${tool}" | grep -qE 'libpython|libLLVM|libbfd'; then
        printf 'check: %s 依赖构建机独有的运行库\n' "${tool}" >&2
        exit 1
    fi
done
%endif

%post core
# 引导项落地。本产品未启用 BLS，菜单由 grub2-mkconfig 扫描 /boot 现生成，
# 收敛与断言在 %%posttrans core 里做（见该段注释：%%post 时旧包文件尚未删除）。
# 本段只负责让 initramfs 先就位。
#
# 早期 udevd 在装载规则时就解析 GROUP=，组不在库里即丢弃整条赋值并留一行
# "Unknown group"（50-udev-default.rules 的 sgx 即此，285H 与 run
# 41951370779 都在 initramfs 阶段留下这两行）。dracut 的组库是目标根
# /etc/group 按 sysusers 名单过滤出的副本，而组由 sysusers.d 定义、首启才
# 落到 /etc/group；内核 %%post 在事务内生成 initramfs，此时目标根还没有这些
# 组，于是每次开机都在最早期报一次。生成前先把 sysusers.d 落一份，initramfs
# 与最终系统因此共用同一份组数据库。
if command -v systemd-sysusers >/dev/null 2>&1; then
    systemd-sysusers --root=/ || :
fi
# 每次安装都重建。判据不能是「文件是否已存在」：同一 NVR 的重装走同一个
# 路径，旧 initramfs 会被当成「已经有了」而整段跳过。285H 上出现过
# /boot/initramfs-6.6.161-alk.img 仍是上一构建的 11 MiB 旧文件、里面没有
# 新内核才加入的 LPSS 模块链，触控板在内核已修好的情况下依旧不工作；手工
# dracut 后同一路径变成 29 MiB 才恢复。initramfs 与 vmlinuz 必须同源，这个
# 等价关系只能由本事务直接保证。
dracut --force /boot/initramfs-%{kernel_release}.img %{kernel_release}
if [ ! -s /boot/initramfs-%{kernel_release}.img ]; then
    echo "airymaxos-kernel: initramfs generation failed" >&2
    exit 1
fi
# initramfs 已就位。菜单收敛不在这里做，见下面的 %%posttrans core。

%posttrans core
# 旧版本的 initramfs 不属于任何包（安装期生成，见 %%post），rpm 删旧包时
# 不会带走它，每升一次内核就在 /boot 留一份 35 MiB 的孤儿。974 MiB 的
# /boot 四五次升级即满，之后的包事务会因空间不足失败。%%posttrans 时本事务
# 的文件已定稿：没有同名 vmlinuz 的 initramfs 不可能再被任何引导项用到。
# kdump 镜像名为 initramfs-<release>kdump.img，去掉该后缀后按同一判据处理，
# 仍在盘上的内核其 kdump 镜像因此不受影响。
for img in /boot/initramfs-*.img; do
    [ -e "${img}" ] || continue
    rel=${img##*/initramfs-}
    rel=${rel%.img}
    case "${rel}" in
    *kdump) rel=${rel%kdump} ;;
    esac
    [ -e "/boot/vmlinuz-${rel}" ] || rm -f "${img}"
done
# 引导菜单的收敛放在事务末尾，而不是 %%post：rpm 的顺序是「新包 %%post →
# 删旧包文件 → %%posttrans」。在 %%post 里扫 /boot 时旧内核的 vmlinuz 还在，
# 生成的菜单会写下一条随后被删掉的条目。0.0.4-9 升 0.0.4-10 的 285H 现场即
# 如此：vmlinuz-6.6.161-alk.9 已随旧包删除，菜单第二项仍指向它，默认项之外
# 那条回退路径是坏的。%%posttrans 看到的是本事务结束后的 /boot，扫描结果与
# 盘上事实一致，同时旧条目随重生成自然消失。
#
# 此时本版本 initramfs 与模块树都已就位，断言才有意义。收敛成功而菜单里没有
# 本版本，说明生成输入或 /boot 视图已不对，放行等于交付一台升级后不可引导
# 的机器；收敛本身失败（无 /etc/default/grub、无 grub2-mkconfig、ESP 未挂）
# 则只报告不中止——新装机器的引导项由安装器的 bootloader 阶段在包事务之后
# 写入，在这里中断会让整台机器装不完。
# 注册职责也不挂在 kernel-install 上：它在就照旧调用，但菜单能不能引导只由
# 这里的收敛与断言说话。kernel-install 属 systemd 可选组件，285H 上
# `command -v kernel-install` 为空，此前唯一那条注册分支被「when available」
# 静默跳过，升级后菜单里没有任何本版本条目。
airy_args=/usr/lib/airymaxos/boot/grub_args.sh
if command -v kernel-install >/dev/null 2>&1; then
    kernel-install add %{kernel_release} /boot/vmlinuz-%{kernel_release} || :
fi
if [ -x "${airy_args}" ]; then
    if "${airy_args}"; then
        "${airy_args}" --require-entry %{kernel_release}
        airy_rc=$?
        case "${airy_rc}" in
        0) ;;
        # 2 是用法错误：脚本来自尚未升级的 airymaxos-release，还不认识这个
        # 选项。同一事务里本包可能先于 release 包安装，此时断言无从谈起，
        # 报告后放行——收敛那一步已生效，引导项是按本版本生成的。
        2) echo "airymaxos-kernel: grub_args.sh lacks --require-entry" >&2 ;;
        *)
            echo "airymaxos-kernel: no boot entry for %{kernel_release}" >&2
            exit 1
            ;;
        esac
    else
        echo "airymaxos-kernel: boot config not converged" >&2
    fi
fi

%preun core
if [ "$1" -eq 0 ]; then
    if command -v kernel-install >/dev/null 2>&1; then
        kernel-install remove %{kernel_release} || :
    fi
    rm -f /boot/initramfs-%{kernel_release}.img
fi

%post modules
depmod -a %{kernel_release}

%files
%license COPYING

%files core
/boot/vmlinuz-%{kernel_release}
/boot/config-%{kernel_release}
/boot/System.map-%{kernel_release}
/usr/lib/airymaxos/bpf/

%files modules
%exclude /usr/lib/modules/%{kernel_release}/build
%exclude /usr/lib/modules/%{kernel_release}/source
/usr/lib/modules/%{kernel_release}/

%files headers
%{_includedir}/*

%files devel
/usr/src/kernels/%{kernel_release}/
/usr/lib/modules/%{kernel_release}/build
/usr/lib/modules/%{kernel_release}/source

%if %{native}
%files tools
%{_bindir}/airymax-perf
%{_bindir}/airymax-bpftool
%endif

%changelog
* Sun Dec 27 2026 SPHARX <dev@spharx.com> - 0.0.5-22
- kernel：内核稳定基线由 6.6.161 抬到 6.6.166，配方 %%global
  kernel_version 与 kernel/ 树 Makefile 同步；ABI 名随基线前进，固件配方
  同步更新，发行号随发行包前进到 22
* Wed Dec 16 2026 SPHARX <dev@spharx.com> - 0.0.5-20
- kernel：Airy 徽章改从 io_uring SQE 命令区读取，无 SQE 或空槽零标签
  走失败关闭，注入通道与策略求值在同一来源上闭合；发行号随发行包前进
  到 20
* Thu Nov 19 2026 SPHARX <dev@spharx.com> - 0.0.5-1
- kernel：版本基线抬到 0.0.5，与发行包同源；供应商版本号的次版本随基线
  抬到 5，uname 与生成头里的版本码同批更新。发行号在新基线上从 1 重新计
* Sun Nov 15 2026 SPHARX <dev@spharx.com> - 0.0.4-13
- kernel：core 与 modules 子包补 installonlypkg(kernel) 身份。此前只有主包
  带该身份，dnf 便只把主包当 install-only：285H 上 0.0.4-11 升 0.0.4-12 时
  旧主包留在盘上、其精确依赖仍要求 core = 0.0.4-11，而 core 不在 install-only
  之列，dnf 一边要换掉旧 core、一边要满足旧主包，事务解析直接判冲突
  （cannot install both ... 与 problem with installed package），装不上去。
  三包同批 install-only 后新旧两套并行存在，旧主包的依赖由旧 core 满足，
  installonly_limit 负责回收超出份数的旧内核
* Sun Nov 15 2026 SPHARX <dev@spharx.com> - 0.0.4-12
- kernel：%%posttrans core 清掉旧 release 的 initramfs。该文件由 %%post 在
  安装期生成、不属于任何包，rpm 删旧包时不带走它；285H 升级到 0.0.4-11 后
  /boot 里同时留着 alk、alk.9、alk.10 三份 35 MiB 的孤儿与两份 41 MiB 的
  kdump 镜像，974 MiB 的 /boot 四五次升级即满，之后的包事务会因空间不足
  失败。判据是「没有同名 vmlinuz」，kdump 镜像去掉该后缀后同一判据，
  仍在盘上的内核其镜像不受影响
* Sun Nov 15 2026 SPHARX <dev@spharx.com> - 0.0.4-11
- kernel：菜单收敛与断言从 %%post core 移到 %%posttrans core。rpm 的顺序是
  「新包 %%post → 删旧包文件」，0.0.4-9 升 0.0.4-10 的 285H 现场因此在菜单
  里留下一条指向已删除 vmlinuz-6.6.161-alk.9 的条目：收敛时旧文件还在，扫描
  结果与事务结束后的 /boot 不一致。移到 %%posttrans 后扫描看到的是最终视图，
  过期条目随重生成消失，默认项之外的回退路径不再是坏的
* Sun Nov 15 2026 SPHARX <dev@spharx.com> - 0.0.4-10
- kernel：%%post core 不再把引导项注册押在 kernel-install 上。该工具属
  systemd 的可选组件，285H 上不存在（command -v 为空），唯一的注册分支被
  「when available」静默跳过：升级完成后菜单里没有任何本版本条目，而
  rpm -U 已删掉旧包的 vmlinuz，第一条指向不存在的文件，重启即 file not
  found。改为不论该工具是否存在都由 grub_args.sh 收敛（重生成 cfg 并同步
  品牌副本），随后以 --require-entry 断言活动配置里有本版本的 linux 行，
  缺失即中断事务；收敛本身失败时只报告不阻断，新装机器的引导项由安装器
  的 bootloader 阶段在包事务之后写入
* Sun Nov 15 2026 SPHARX <dev@spharx.com> - 0.0.4-8
- kernel：i915 认领 Arrow Lake-H/U/S 的核显设备，并去掉 mtl_info 上的
  require_force_probe。Intel 把 ARL 的显示设备挂在 MTL 那一行设备表上，
  该行带 force-probe 门禁，于是 ARL 平台的 00:02.0 核显从开机起没有
  驱动：/dev/dri 不存在、firmware 内置面板只有 2880x1800 一种模式、
  背光与 kscreen 后端全部落到空实现。补丁本身此前已落在 ALK-6.6-dev
  （4eea4aa6141a），但子模块指针仍指向它的父提交，发行内核因此没带上；
  本次同时把指针与配方发布号一起推进，装机后以模块别名与驱动绑定核对
* Sun Nov 08 2026 SPHARX <dev@spharx.com> - 0.0.4-7
- kernel：%%post core 每次安装都重建 initramfs，并用显式依赖把
  airymaxos-kernel-modules 排在本包之前。两者都不做时，「同名 initramfs
  已存在」会让整段生成被跳过：release 字符串由上游版本与 -alk 后缀拼成，
  补丁级升级两者都不变，于是 0.0.4-6 装上后 /boot/initramfs-6.6.161-alk.img
  还是上一构建的 11 MiB 旧文件，缺少新内核才加入的 LPSS 模块链，触控板
  在内核已修好的前提下依旧不工作；手工 dracut 后同一路径变成 29 MiB 才
  恢复。core 与 modules 之间原本没有先后约束，装机事务里谁先落盘由 rpm
  自行排序，先落 core 时生成的 initramfs 里没有本版本模块，首次启动即
  找不到根设备
* Sat Nov 07 2026 SPHARX <dev@spharx.com> - 0.0.4-6
- kernel：intel_lpss_pci 认领 Arrow Lake-H 的 LPSS PCI ID（00:15.0
  [8086:7778]）。缺这条 ID 时驱动不绑定，i2c-designware 没有平台设备，
  触控板的 i2c-hid 设备无处枚举：lspci 有总线、dmesg 无 lpss 行、
  /dev/input 下只有键盘。285H 实机以补 ID 前后对照闭环
* Thu Nov 05 2026 SPHARX <dev@spharx.com> - 0.0.4-5
- kernel：生成 initramfs 前先执行 systemd-sysusers --root=/。dracut 的
  inst_rule_group_owner 只按 udev 规则里的 GROUP= 从目标根 /etc/group 抄行
  进 initramfs，组在目标根缺失时整条赋值被丢弃，早期 udevd 每次开机留一行
  "Unknown group 'sgx', ignoring."（50-udev-default.rules:63/64）。组由
  sysusers.d 定义、首启才落到 /etc/group，而 %%post 在事务内生成 initramfs，
  此时目标根尚无这些组；先落一份 sysusers，initramfs 与最终系统共用同一份
  组数据库。285H 的日志把这两行定位在 initramfs 阶段（15:22:39.93 报，
  15:22:40.67 才 switch root），run 41951370779 的验收镜像同样带着这一对
  行
* Tue Nov 03 2026 SPHARX <dev@spharx.com> - 0.0.4-4
- kernel：覆盖 __spec_install_post，阻止 brp-strip 在 %%install 收尾去掉
  模块尾部签名。0.0.4-2 认定「MODULE_SIG_ALL=y 时签名随模块装入」本身
  没错，但签名之后 rpm 还会对 buildroot 里所有「ELF 且未去符号」的文件
  跑 strip -g，.ko 在其选件范围内，追加在文件尾的 PKCS#7 与魔数被整段
  丢弃，于是 %%check 的尾部判据在每一轮都报全部模块未签名（run
  41643135179）。内核自带 scripts/package/kernel.spec 同样以该宏去掉
  brp-strip，本次沿用。perf 与 bpftool 改为在 %%install 内显式 strip，
  避免关掉后处理后退回未去符号的大二进制
* Tue Nov 03 2026 SPHARX <dev@spharx.com> - 0.0.4-3
- kernel：内核基线随 kernel/ 工作树推进到 6.6.161-alk，%%global
  kernel_version 同步，源码归档名仍由该宏派生。此前工作树已并入上游
  6.6.161，配方停在 6.6.157，build-kernel 的版本漂移检查在镜像组装阶段
  才失败；生成式源码声明也改为引用 %%{kernel_version}，此后抬基线只动
  这一行
* Mon Nov 02 2026 SPHARX <dev@spharx.com> - 0.0.4-2
- kernel：删掉 modules_install 之后的补签分支，%%check 的模块签名判据改按
  文件尾部结构。签名是追加在 .ko 尾部的 PKCS#7 + 12 字节
  module_signature + 28 字节魔数，不是 ELF 段；0.0.3-7 以 readelf -S 找
  .module_sig 段，对真实模块恒为假，使 %%check 必然失败、补签分支必然触发
  并在已签模块上再叠一份 PKCS#7。MODULE_SIG_ALL=y 时 Makefile.modinst 已在
  strip 之后签名，补签没有存在前提
* Mon Nov 02 2026 SPHARX <dev@spharx.com> - 0.0.4-1
- 产品版本抬到 0.0.4，内核基线不变（仍为 6.6.157-alk），本包无内容变化；
  版本号随发行版整体走，装机侧 airy-kernel 与 os-release 的 VERSION_ID
  才能同属一个发行版，不必再靠 Release 号推断镜像批次
* Sat Oct 31 2026 SPHARX <dev@spharx.com> - 0.0.3-7
- kernel：modules_install 之后补一次签名检测，漏签就地对已安装模块执行
  modules_sign，%%check 增加全量 .module_sig 门禁。0.0.3 装机实测模块只带
  .modinfo/.BTF，内核被标 TAINT_UNSIGNED_MODULE（8192）；签名是判断模块
  是否本发行版产出的唯一凭据，缺失后打开 SIG_FORCE 会拒载全部模块
* Mon Oct 26 2026 SPHARX <dev@spharx.com> - 0.0.3-6
- security/airy：AIRY_KUNIT 依赖收紧为 KUNIT=y。该符号是 bool，会把测试
  目标直接链入 vmlinux；原先 depends on KUNIT 在 KUNIT=m 时仍成立，
  allmodconfig 遂把测试目标建入 vmlinux 而 KUnit 核心留在 kunit.ko，
  vmlinux 链接因 kunit_* 未定义引用失败
- kernel/corekern/memory：删除未被调用且无原型的 airy_mem_tier_of() 及其
  从未被读取的分层表 airy_mem_tier_shift[]；clang -Werror 下该内部声明
  不可省略。分配路径走 GFP_KERNEL 从不咨询层级，故连同 Kbuild 项移除
* Sun Oct 25 2026 SPHARX <dev@spharx.com> - 0.0.3-5
- security/airy：补充钩子改由 airy_init() 与核心钩子表相邻注册，修复
  /sys/kernel/security/lsm 中 "airy" 被登记两次的问题。security_add_hooks()
  会把模块名追加进 LSM 注册表，而 lsm_append() 只与末尾名字去重；原先在
  superv 的 late_initcall 里以同名二次注册时 "airy" 已不是末尾项，注册表
  出现重复项。distro 冒烟新增 T7 断言该表内 airy 恰好一次、airy_lockdown
  在位
* Sun Oct 25 2026 SPHARX <dev@spharx.com> - 0.0.3-4
- core 子包补齐内核身份三件套：/boot/config-<release> 与
  /boot/System.map-<release> 与此前的 vmlinuz-<release> 同置。/boot 只有
  镜像时，目标机无法在本地核对「配置是否与包一致」，缺符号表也没有
  crash/kdump 与 ftrace 的取证依据；distro 冒烟新增 T6 断言三者齐全、
  运行内核带 -alk 后缀且 CONFIG_SECURITY_AIRY=y
* Sun Oct 25 2026 SPHARX <dev@spharx.com> - 0.0.3-3
- headers 子包补齐内核身份声明（Provides/Obsoletes: kernel-headers）。
  缺此声明时 glibc-devel 的 kernel-headers 依赖会把上游包拉进同一事务，
  与 airymaxos-kernel-headers 发生 /usr/include 文件冲突，装机事务失败
* Sat Oct 24 2026 SPHARX <dev@spharx.com> - 0.0.3-2
- x86/arm64 内核基线由 defconfig 改为 openeuler_defconfig，恢复 NVMe、
  igc、rtw89 支持；NVMe 内建于 vmlinuz，并在 %%check 中加驱动门禁
* Sat Oct 17 2026 SPHARX <dev@spharx.com> - 0.0.3-1
- Initial kernel package for AirymaxOS 0.0.3
