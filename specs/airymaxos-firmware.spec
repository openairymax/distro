# SPDX-License-Identifier: AGPL-3.0-or-later
# ===========================================================================
# airymaxos-firmware — 与内核 ABI 同源的固件闭包（FW-02）
#
# 为什么要有这个包：0.0.3 的固件直接由基底仓库的 linux-firmware 提供，内核
# 与固件之间的对应关系没有任何一处声明。于是「内核不动、固件滚版本」这类
# 漂移只能靠人记得同时看两端；BE200 缺 gl-c0-fm-c0、regulatory.db 未装，
# 都是装机后读 dmesg 才暴露。
#
# 本包把这条关系写成 rpm 依赖，使求解只有两种结果：
#   · 固件与内核 ABI 对齐，并被依赖闭包点名带进事务；
#   · 构建期就失败。
# 不存在「内核在、固件半套」的中间态——这正是 FW-02 要拦的形态。闭包求解
# 另在 distro/scripts/lib/closure.sh 的 cl_scope（作用域白名单）里逐包点名，
# 配方排除项与播种跳过项都裁不掉它。
#
# 三件事各有唯一事实源，互不手抄：
#   ① ABI：内核配方 %%(kernel_version)，本文件 %%(kernel_abi) 与之逐字一致，
#      由 distro/tests/tools/test_fw_contract.py 断言，漂移即红；
#   ② 提供包：distro/firmware/fw-manifest.txt 第一列。本文件 Requires 逐条
#      对应，同一测试按集合对账，清单加一行而不加 Requires 同样判红；
#   ③ 清单本体：随包落盘 /usr/share/airymaxos/firmware/fw-manifest.txt，装机
#      后 `ci/gates/fw-closure.sh --root /` 与出厂前用同一份数据，这是验收
#      里「清单随 ISO 发布并能回读」的那一半。
#
# 本包不含固件文件本体：固件仍由基底仓库的包提供，重复打包会让同一路径被
# 两个包持有，dnf 事务直接失败。本包只承载「哪个 ABI、哪些固件提供包」。
#
# Author: Liren Wang <wangliren@spharx.cn>
# Version: 0.0.5
# ===========================================================================

%global airy_version 0.0.5
%{!?airy_release:%global airy_release 1}
# 内核 ABI。抬基线时只改这里与内核配方的 %%(kernel_version) 两处，同源断言
# 保证两者不会各自漂移（tests/tools/test_fw_contract.py 的 abi 用例）。
%global kernel_abi 6.6.166

Name:           airymaxos-firmware
Version:        %{airy_version}
Release:        %{airy_release}%{?dist}
Summary:        Firmware closure bound to the AirymaxOS kernel ABI
License:        AGPL-3.0-or-later
URL:            https://atomgit.com/openairymax/agent-linux
Source0:        fw-manifest.txt
# 扁平入口生成器。与清单同包：清单声明「闭包应包含哪些族的文件」，生成器
# 按驱动实际请求名补齐入口，两者是同一件事的声明面与执行面，分开装会让
# 判定与修复各用一份口径。
Source1:        fw-flat.sh
# 豁免台账：驱动会请求、但本版硬件矩阵不支持的器件。生成器在补入口时读它，
# 构建期预演（ci/suites/distro/fw-preflight.sh）透传同一份文件。若只把它留在源码
# 树里，装机期就没有「不支持」与「缺件」的分界，107 条 Wi-Fi 7 家族的请求名
# 会被计成缺件——0.0.4 验收 run 42960420278 的 T26 就是这么红的。
Source2:        fw-exempt.txt
BuildArch:      noarch
# 清单第一列的包逐条显式声明；集合对账在构建前的 spec 门禁里做，而不是在
# 解析期读文件——解析期读源文件会让 spec-lint 与 rpmlint 在缺 _sourcedir
# 的机器上无法解析，判定面反而缩小。
Requires:       linux-firmware
Requires:       wireless-regdb
# %%posttrans 用 modinfo 读驱动声明的固件名。modinfo 属 kmod；没有它时
# 生成器只能退化为「不补入口」，而缺入口正是本包要修的那类缺陷，所以这条
# 依赖是功能依赖，不是便利依赖。
Requires:       kmod
# 内核按 ABI 点名本包；Provides 用同一宏展开，两边天然对齐。
Provides:       airymaxos-firmware-%{kernel_abi} = %{version}-%{release}

%description
Firmware closure of the AirymaxOS kernel ABI. It carries the firmware
manifest that the closure gate reads, and it binds the firmware provider
packages to one kernel ABI so that the two cannot drift apart silently.

%prep
%setup -q -c -T

%build

%install
install -d -m 0755 %{buildroot}%{_datadir}/airymaxos/firmware
install -m 0644 %{SOURCE0} \
    %{buildroot}%{_datadir}/airymaxos/firmware/fw-manifest.txt
install -d -m 0755 %{buildroot}%{_libexecdir}/airymaxos
install -m 0755 %{SOURCE1} %{buildroot}%{_libexecdir}/airymaxos/fw-flat.sh
# 豁免台账与生成器同目录层：%%posttrans 按固定路径读它，路径不随 release 漂移。
install -m 0644 %{SOURCE2} \
    %{buildroot}%{_datadir}/airymaxos/firmware/fw-exempt.txt
# ABI 标记与 Provides 同源：装机后不必解包 rpm 就能读出「这台机器的固件
# 闭包对应哪个内核」。fw-closure.sh --root 用它核对镜像与清单是否同代。
printf '%s\n' '%{kernel_abi}' \
    > %{buildroot}%{_datadir}/airymaxos/firmware/kernel-abi
chmod 0644 %{buildroot}%{_datadir}/airymaxos/firmware/kernel-abi
# 安装期自证日志所在目录。%%files 用 %%dir 声明它，rpmbuild 会在 buildroot
# 里校验该路径存在；只在目标机 %%posttrans 里 mkdir 不够，构建期就直接失败。
install -d -m 0755 %{buildroot}%{_localstatedir}/log/airymaxos

%check
# 清单是判定面唯一的输入，格式错会让门禁静默少判，故在这里逐行验形：
# 三段式、类别只允许小写与连字符、路径必须落在 /usr/lib/firmware 下。
#
# 关掉通配展开：清单第三段允许 glob（iwlwifi-*.ucode* 这类整族声明），而
# set -- ${line} 会先做路径展开——一行 glob 被展开成上百个字段，三段式判定
# 随即失败。展开还取决于构建机 /usr/lib/firmware 的当前内容，同一份清单在
# 不同机器上结论不同。这里只按空白切分，路径形态由下面的 case 判定。
set -f
manifest=%{buildroot}%{_datadir}/airymaxos/firmware/fw-manifest.txt
test -s "${manifest}"
rows=0
while IFS= read -r line; do
    case "${line}" in
    ''|'#'*) continue ;;
    esac
    set -- ${line}
    [ "$#" -eq 3 ] || {
        echo "清单行不是三段式: ${line}" >&2
        exit 1
    }
    case "$2" in
    *[!a-z0-9-]*|'')
        echo "器件类别非法: ${line}" >&2
        exit 1
        ;;
    esac
    case "$3" in
    /usr/lib/firmware/*) ;;
    *)
        echo "固件路径不在 /usr/lib/firmware 下: ${line}" >&2
        exit 1
        ;;
    esac
    rows=$(( rows + 1 ))
done <"${manifest}"
[ "${rows}" -gt 0 ] || {
    echo "清单没有任何数据行" >&2
    exit 1
}
# ABI 标记与 Provides 必须逐字一致，否则内核点名的名字与包提供的名字分叉。
test "$(cat %{buildroot}%{_datadir}/airymaxos/firmware/kernel-abi)" = \
    '%{kernel_abi}'
# 生成器必须随包落盘且语法可解析：%%posttrans 里再发现写错，代价是一台装完
# 没有无线的机器。这里只验形（sh -n），行为用例在
# tests/tools/test_fw_flat.py 里用夹具树跑。
flat='%{buildroot}%{_libexecdir}/airymaxos/fw-flat.sh'
test -x "${flat}"
sh -n "${flat}"
# 豁免表是判据的分类依据，空格或半张表会让本版不支持的器件重新计成缺件。
# 只验形：非空、每行数据行两段式、通配非空。行为用例在
# tests/tools/test_fw_flat.py 的 exempt 组里跑。
exempt='%{buildroot}%{_datadir}/airymaxos/firmware/fw-exempt.txt'
test -s "${exempt}"
exempt_rows=0
while IFS= read -r line; do
    case "${line}" in
    ''|'#'*) continue ;;
    esac
    set -- ${line}
    [ "$#" -ge 2 ] || {
        echo "豁免行缺原因: ${line}" >&2
        exit 1
    }
    exempt_rows=$(( exempt_rows + 1 ))
done <"${exempt}"
[ "${exempt_rows}" -gt 0 ] || {
    echo "豁免表没有数据行" >&2
    exit 1
}

%posttrans
# 扁平入口。本内核（6.6.166-alk）的 iwlwifi 只按裸文件名取固件——
# `modinfo -F firmware iwlwifi` 列出的都是 iwlwifi-<家族>-<版本>.ucode 与
# .pnvm，没有任何目录前缀；而基底 openEuler 24.03 LTS-SP3 的 linux-firmware
# 已按上游新布局把 Intel Wi-Fi 固件移进 intel/iwlwifi/，顶层不再留同名文件。
# 两者的交集为空：驱动逐个文件报 "Direct firmware load ... failed with
# error -2"，收束于 "no suitable firmware found"。此时 lspci 有卡、rfkill
# 全开、固件包也装了，只有 NetworkManager 报「未发现 Wi-Fi 设备」。
# 2026-11-06 在 285H（BE200，8086:272b）上以补齐 13 个扁平链接做加减对照
# 复现并闭环。
#
# 这里不再列厂商目录：请求名由驱动自己声明，brcmfmac、ath11k、mt76、rtw88、
# i915、amdgpu 以及 ARM/RISC-V 的主用无线都走 fw-flat.sh 的同一条路径。
# 用 %%posttrans 而不是 %%post：rpm 按包顺序执行「装文件→%%post」，固件包
# 先于 linux-firmware 落地时 %%post 看不到目标文件，只能静默跳过。
#
# 链接在安装事务里生成而不是打进包体：目标文件属 linux-firmware，若把链接
# 作为本包的文件声明，同一路径会被两个包持有，dnf 事务直接失败。
#
# 每次调用把自证行追加到 /var/log/airymaxos/firmware-flat.log。0.0.4-2 的
# 验收（run 42527984078）里目标系统固件根没有任何扁平入口，而 %%posttrans 的
# stdout 不进 install.log、清单又没随证据采集，只能靠「入口不存在」反推本节
# 跑没跑——这正是 W-N1「失败必须自证」缺的半边。落盘后 T26 的失败行直接带
# 安装期事实（flat=/miss=/fail=）。
mkdir -p %{_localstatedir}/log/airymaxos
{
    printf '%s fw-flat apply\n' "$(date -u '+%%Y-%%m-%%dT%%H:%%M:%%SZ')"
    sh %{_libexecdir}/airymaxos/fw-flat.sh apply %{_prefix}/lib/firmware \
        --list %{_datadir}/airymaxos/firmware/firmware-flat.list \
        --modules %{_prefix}/lib/modules \
        --exempt %{_datadir}/airymaxos/firmware/fw-exempt.txt
} >>%{_localstatedir}/log/airymaxos/firmware-flat.log 2>&1 || :
exit 0

%files
%defattr(-, root, root, -)
%dir %{_datadir}/airymaxos/firmware
%{_datadir}/airymaxos/firmware/fw-manifest.txt
%{_datadir}/airymaxos/firmware/fw-exempt.txt
%{_datadir}/airymaxos/firmware/kernel-abi
# 运行时生成：由 %%posttrans 按本机模块与实际固件树写出，不入包体。
%ghost %{_datadir}/airymaxos/firmware/firmware-flat.list
%{_libexecdir}/airymaxos/fw-flat.sh
# 安装期自证：%%posttrans 每次补入口追加一行（flat=/miss=/fail=）。目录由本
# 包持有，避免把安装期事实留成无主文件。
%dir %{_localstatedir}/log/airymaxos
%ghost %{_localstatedir}/log/airymaxos/firmware-flat.log

%changelog
* Sun Dec 27 2026 SPHARX <dev@spharx.com> - 0.0.5-22
- firmware：内核 ABI 随内核稳定基线由 6.6.161 抬到 6.6.166，与内核配方
  的 %%global kernel_version 同源；发行号随发行包前进到 22
* Thu Nov 19 2026 SPHARX <dev@spharx.com> - 0.0.5-1
- 版本基线抬到 0.0.5，与发行包同源；发行号在新基线上从 1 重新计，本包
  只随身份号调整
* Wed Nov 11 2026 SPHARX <dev@spharx.com> - 0.0.4-4
- firmware：豁免台账随包落盘，%%posttrans 的补链调用带 --exempt。构建期
  预演早就按 distro/firmware/fw-exempt.txt 放行，装机期却没有这份表，把
  107 条本版硬件矩阵之外的 Wi-Fi 7 请求名计成缺件，T26 于 run 42960420278
  判负；补链实现与预演改为读同一份表、同一套判据
* Mon Nov 09 2026 SPHARX <dev@spharx.com> - 0.0.4-3
- firmware：%%posttrans 的自证行落盘 /var/log/airymaxos/firmware-flat.log。
  0.0.4-2 的验收（run 42527984078）里目标系统固件根没有扁平入口，但
  install.log 只留安装器 %%pre 的输出，本节跑没跑、跑出什么无从判断；
  同 NEVRA 不同内容在升级路径上无法区分，抬 release
* Sat Nov 07 2026 SPHARX <dev@spharx.com> - 0.0.4-2
- firmware：补齐 iwlwifi 扁平入口链接后抬一次 release。0.0.4-1 已按
  intel/iwlwifi/ 布局发布，本内核驱动按裸名取固件，两者交集为空；同
  NEVRA 不同内容在升级路径上无法区分，现场安装的 0.0.4-1 机器也就
  看不出差异
* Wed Nov 04 2026 SPHARX <dev@spharx.com> - 0.0.4-1
- Ship the firmware closure of the kernel ABI: the package Provides
  airymaxos-firmware-<abi> and the kernel Requires that name, so a
  firmware set can no longer be half-installed next to a kernel
- Carry fw-manifest.txt inside the image so the closure gate can read
  the same manifest after install instead of only before release
