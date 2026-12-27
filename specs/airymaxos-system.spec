# SPDX-License-Identifier: AGPL-3.0-or-later
# ===========================================================================
# airymaxos-system — AirymaxOS 系统编排包
#
# 职责：
#   1. 部署 agentrt.target 及其 12 个 daemon 单元、事件模板、首启初始化、
#      启动自检，以及数据分区挂载与健康检查单元；
#   2. 部署 /usr/lib/airymaxos/scripts 下的运行时脚本；
#   3. 部署 /usr/bin/airy-disk 与 airydisk Python 包，装机、升级与
#      门禁因此共用同一份磁盘判定实现（DISK-01）；
#   4. 部署 /usr/bin/airy-update、airyupdate Python 包与每日检查定时器，
#      升级通道与装机共用同一份版本身份实现（V-14）；
#   5. 部署 /usr/bin/airy-model、airyllm Python 包与推理服务单元，模型
#      资产通道、状态查询与启动判定共用同一份运行层实现（K-20/K-21）；
#   6. 部署 /usr/bin/airy-rt-cap、airymax_rt Python 包、实时带宽与换页上限
#      两个单元及上限的重写定时器，启动期分配与人工排查共用同一份带宽判定
#      实现（X-01）；
#   7. 部署 /usr/bin/airy-power、airymax_power Python 包、电源档位单元
#      与周期重评定时器，启动期落档、周期复核与人工排查共用同一份判定；
#   8. 部署 /usr/bin/airy-probe 与 airymax_probe Python 包，十条追踪通道、
#      两条注入通道与三处静态计数的清点共用同一份证据实现（X-02）；
#   9. 部署 airymax_observe Python 包，供 airy-observe 的 hardware 与
#      firmware 两个子命令调用；整机硬件清点只读 sysfs，固件清点把模块
#      自报的期望文件名与本次开机日志对起来，缺失、无证据与在位三种结论
#      共用同一份判定（I-24）。命令本身归发行包，本包不再安装同名入口；
#  10. 部署 airy-rt-coexist 单元对，把桌面 slice 的运行时权重从基线
#      抬到保护档，使实时负载与桌面负载按 PSI 证据共存（X-05）；
#  11. 部署 /usr/lib/airymaxos/boot-set，声明开机必须启用的单元清单；
#  12. 部署 airy-boot-mount 单元与 boot_mount.sh，在数据分区之前报出根
#      是否只读、/boot 与 ESP 是否独立挂载，装机与引导修复的现场诊断
#      因此不依赖事后翻 fstab 与 mount 输出；
#  13. 部署 /usr/bin/airy-bright 与 airybright Python 包：屏幕与键盘背光
#      的调节入口。判定与写入分属 device/plan/policy，命令行只做分派，
#      因此在没有背光设备的机器上退 4 而不是报成功（I-25）；
#  14. 部署 /usr/bin/airy-deb 与 airydeb Python 包：把 deb 现场转成 RPM 后
#      交给 dnf 安装，不依赖 dpkg 与 alien；维护者脚本默认拒绝执行，data
#      成员的绝对路径与越界链接在落盘前判死；
#  15. 部署 /usr/bin/airy-pkg 与 airypkg Python 包：本地包按后缀分派，
#      .deb 转发 airy-deb，.rpm 交 dnf；回显、确认与提权复用 airydeb.interact，
#      桌面双击与终端命令只走这一条入口；
#  16. 在 %%post/%%postun 内刷新 systemd 单元缓存，在 %%posttrans 内按
#      该清单启用并启动单元；
#  17. 部署 ukui-compat.sh 并在 %%posttrans 内补齐 ukui 服务声明与二进制
#      落点之间的差：ukui-interface 的 D-Bus 服务文件写
#      Exec=/usr/libexec/ukui-*server，二进制却在 /usr/bin，激活时按绝对
#      路径 execve 失败，控制中心各模块打开即空。清单从实际存在的二进制
#      推导，不维护第二份文件名表（DESKTOP-UKUI-01）；
#  18. 部署引导期会话选择的两个单元、桌面侧的两处前置判据与判据/状态写入
#      两条 helper：选择器在 120 秒窗口内把结论写成 desired，GUI 链路与 TUI
#      各自按同一份判据决定是否启动（U-09）。boot-tui 没有 [Install]，只由
#      选择器显式 start，故不进启用清单；调用方与实现同包，升级时不会出现
#      「单元已换、判据还是旧的」。
#  19. 部署六个 TUI 二进制（boot-ime、boot-tui、airy-session-pick、
#      airy-session-mode、asr-gateway、airy-tui-exec）与 TUI 主题：单元
#      ExecStart 指向的路径必须由本包自己交付。boot-ime 是引导期输入法守护，
#      在 sysinit.target 拉起并在 /run/airy 下建套接字；boot-tui 只做客户端；
#      asr-gateway 是语音识别网关，与 boot-ime 同批、同目录建套接字，模型缺失
#      时报 asr=unavailable 而不是让客户端撞上连接被拒绝；airy-tui-exec 是
#      root 常驻的执行面前端，只收动作名与追踪号、实参由注册表给出，套接字
#      0660 由 root:amuser 持有。0.0.5 的一处真实事故正是单元先于二进制进入
#      镜像——session-choice 在 4 秒内以 203/EXEC 失败，开机降级为 degraded，
#      而打包清单与单元分属两处，谁都没报错。二进制按架构编译，放进 noarch
#      的发行包会把 ELF 标错架构，因此落在本包。
#
# 单元启用（systemctl enable）只有一条实现：读 /usr/lib/airymaxos/boot-set。
# 装机由 kickstart 按清单下启用位（镜像内无法启用未来会在目标机跑的单元），
# 已运行机器升级由 %%posttrans 按同一份清单补启用并启动（OS-OPS-010）。
# 两处各写一份清单必然漂移，症状是「某台机器治理静默缺席」——换页无上界、
# 电源与热治理不接管，从任何服务状态都看不出来。
#
# 随包落盘两份 preset：
# 90-airymax.preset 把自有栈钉在 disabled，防止 systemctl preset-all 的
# 默认 enable 语义提前拉起尚未交付二进制的单元；99-airymax-default-disable.preset
# 补齐上游 openEuler-release 被 Obsoletes 接管后丢失的「默认关闭」兜底，
# 避免第三方单元按未命中即 enable 的语义被拉起。
#
# 构建约束：单元、脚本与入口脚本为仓库内裸露文件名，由构建流水线 staging
# 到 _sourcedir 后 rpmbuild；三个 Python 包以整目录归档交付，归档由驱动按
# `<目录名>-<Version>.tar.gz` 现场生成。TUI 源码同样整目录归档，配方内的
# 唯一生成物是四个 TUI 二进制（输入法守护与会话入口）；离线编译依赖归档
# 内 vendor/，不访问网络。
#
# 同批构建的配方共用一个 _sourcedir，故每个文件都按 SOURCE 编号逐个落盘，
# 不用通配符：airymaxos-release 也往同一目录暂存 .sh 与 .service，通配会
# 把别的包的文件收进本包，安装时表现为两个包同持一条路径。
# ===========================================================================

# spec-lint: source-root ../../system/units
# spec-lint: source-root ../../system/scripts
# spec-lint: source-root ../../system/bin
# spec-lint: source-root ../../distro/desktop
# spec-lint: source-root ../../system/udev
# spec-lint: source-root ../../distro/sysctl
# spec-lint: source-bundle ../../system/services/airydisk
# spec-lint: source-bundle ../../system/services/airyllm
# spec-lint: source-bundle ../../system/services/airyupdate
# spec-lint: source-bundle ../../system/services/airymax_rt
# spec-lint: source-bundle ../../system/services/airymax_power
# spec-lint: source-bundle ../../system/services/airymax_probe
# spec-lint: source-bundle ../../system/services/airymax_observe
# spec-lint: source-bundle ../../system/services/airybright
# spec-lint: source-bundle ../../system/services/airydeb
# spec-lint: source-bundle ../../system/services/airypkg
# spec-lint: source-bundle ../../system/services/airylocale
# spec-lint: source-bundle ../../system/services/airycharset
# spec-lint: source-bundle ../../system/services/airylib
# spec-lint: source-bundle ../../system/tui
# spec-lint: source-bundle ../../services
# spec-lint: source-bundle ../../kernel/include
# spec-lint: source-bundle ../../system/ops/backup
# spec-lint: source-bundle ../../system/ops/incident
# spec-lint: source-bundle ../../system/ops/agent
# spec-lint: source-bundle ../../system/ops/memory
# spec-lint: source-bundle ../../system/ops/devstation
# spec-lint: source-bundle ../../system/services/daemons/alert_d
# spec-lint: source-bundle ../../security
# spec-lint: source-bundle ../../cloudnative
# spec-lint: source-bundle ../../cognition
# spec-lint: source-bundle ../../system/obs
# spec-lint: source-bundle ../../system/services/configcheck

%global airy_version 0.0.5
%{!?airy_release:%global airy_release 1}
%{!?_unitdir:%global _unitdir /usr/lib/systemd/system}
%{!?_presetdir:%global _presetdir /usr/lib/systemd/system-preset}
%{!?_tmpfilesdir:%global _tmpfilesdir /usr/lib/tmpfiles.d}

Name:           airymaxos-system
Version:        %{airy_version}
Release:        %{airy_release}%{?dist}
Summary:        AirymaxOS systemd units, targets and runtime scripts
License:        AGPL-3.0-or-later
URL:            https://atomgit.com/openairymax/agent-linux
ExclusiveArch:  x86_64 aarch64

Source0:        agentrt.target
Source1:        agentrt-firstboot.service
Source2:        agentrt-health-check.service
Source3:        agentrt-gateway.service
Source4:        agentrt-sched.service
Source5:        agentrt-cogn.service
Source6:        agentrt-dev.service
Source7:        agentrt-net.service
Source8:        agentrt-mem.service
Source9:        agentrt-sec.service
Source10:       agentrt-audit.service
Source11:       agentrt-logger.service
Source12:       agentrt-macro-superv.service
Source13:       agentrt-vfs.service
Source14:       agentrt-config.service
Source15:       agentrt-dsl.target
Source16:       airy-incident@.service
Source17:       firstboot.sh
Source18:       health_check.sh
Source19:       90-airymax.preset
Source20:       99-airymax-default-disable.preset
Source21:       airy-disk
Source22:       airy-update
Source23:       airymax-update-check.service
Source24:       airymax-update-check.timer
Source25:       airydisk-%{version}.tar.gz
Source26:       airyupdate-%{version}.tar.gz
Source27:       airy-llm.service
Source28:       airy-model
Source29:       airyllm-%{version}.tar.gz
Source30:       airy-disk-mount.service
Source31:       airy-disk-health.service
Source32:       airy-disk-health.timer
Source33:       airy-rt-cap
Source34:       airymax_rt-%{version}.tar.gz
Source35:       airy-rt-bandwidth.service
Source36:       airy-power
Source37:       airy-power.service
Source38:       airy-power.timer
Source39:       airymax_power-%{version}.tar.gz
Source40:       airy-probe
Source41:       airymax_probe-%{version}.tar.gz
Source42:       airy-rt-coexist.service
Source43:       airy-rt-coexist.timer
Source44:       airy-rt-lat.c
Source45:       airymax-agent.slice
Source46:       50-airymax-memory.conf
Source48:       airymax_observe-%{version}.tar.gz
Source49:       boot-set
Source50:       boot_set.sh
Source51:       airy-rt-memcap.service
Source52:       airy-rt-memcap.timer
Source53:       ui.sh
Source54:       stage_run.sh
Source55:       airy-boot-mount.service
Source56:       boot_mount.sh
Source57:       airy-bright
Source58:       airybright-%{version}.tar.gz
Source59:       boot_watch.sh
Source60:       airy-boot-watch.service
Source61:       airy-boot-watch.timer
Source62:       con.sh
Source63:       airymax-net-doctor.service
Source64:       net_doctor.sh
Source65:       airy-deb
Source66:       airydeb-%{version}.tar.gz
Source67:       50-console-ascii.conf
Source68:       10-airymax-listen-reset.conf
Source69:       20-airymax-listen-run.conf
Source70:       airy-pkg
Source71:       airypkg-%{version}.tar.gz
Source72:       ukui-compat.sh
Source73:       airymax-llm.conf
Source74:       airy-session-choice.service
Source75:       boot-tui.service
Source76:       10-airymax-session-choice.conf
Source77:       20-airymax-session-mode.conf
Source78:       airy-session-cond.sh
Source79:       airy-session-state
Source80:       airy-session-switch@.service
Source81:       airy-session-cleanup.sh
Source82:       tui-%{version}.tar.gz
Source83:       airy-locale
Source84:       airylocale-%{version}.tar.gz
Source85:       airy-charset
Source86:       airycharset-%{version}.tar.gz
Source87:       airylib-%{version}.tar.gz
Source88:       services-%{version}.tar.gz
Source89:       include-%{version}.tar.gz
Source90:       60-airymax.rules
Source91:       airy-alert
Source92:       airy-alertd
Source93:       airy-backup
Source94:       airy-incident
Source95:       airy-alert.service
Source96:       airymax-backup.service
Source97:       airymax-backup.timer
Source98:       backup-%{version}.tar.gz
Source99:       incident-%{version}.tar.gz
Source100:      alert_d-%{version}.tar.gz
Source101:      airy-agent
Source102:      agent-%{version}.tar.gz
Source103:      airy-memory
Source104:      memory-%{version}.tar.gz
Source105:      airy-station
Source106:      devstation-%{version}.tar.gz
Source107:      security-%{version}.tar.gz
Source108:      cloudnative-%{version}.tar.gz
Source109:      cognition-%{version}.tar.gz
Source110:      boot-ime.service
Source111:      asr-gateway.service
Source112:      airy-tui-exec.service
Source113:      airymax-session.conf
Source114:      10-airymax-plymouth-quit.conf
Source115:      airy-session-logout.path
Source116:      obs-%{version}.tar.gz
Source117:      00-system-default.conf
Source118:      50-kernel-tuning.conf
Source119:      99-airymaxos-microcorert.conf
Source120:      airymaxos-config-check
Source121:      configcheck-%{version}.tar.gz
Source122:      50-airymax-kdump-nice.conf

BuildRequires:  cargo
BuildRequires:  cmake
BuildRequires:  gcc
BuildRequires:  python3-devel
BuildRequires:  rust
# alsa-utils 由镜像 %%packages 显式声明，不用包依赖表达：它的 %%pre 用
# mkdir 建 /etc/alsa，而 anaconda 的事务排序不保证 coreutils 已落盘；一旦
# 依赖边把这个包提到 coreutils 之前，PREIN 非零退出会直接终止装机。缺
# arecord 时 asr-gateway 按 asr=unavailable 降级，不阻断启动。
Requires:       bash
Requires:       binutils
Requires:       dnf
Requires:       ncurses-libs
Requires:       procps-ng
Requires:       python3
Requires:       rpm
Requires:       rpm-build
Requires:       systemd
Requires:       xz
Requires:       zstd
Requires(pre):  shadow-utils
Requires(post): systemd
Requires(postun): systemd

%description
AirymaxOS system orchestration package. It owns the agentrt.target
aggregate, the twelve daemon units, the incident template, the first
boot initialization gate, the boot health self-test, the data
partition mount and health units with their daily timer, the runtime
scripts they execute, the airy-disk command with its Python package,
and the airy-model command with the local model runtime package and
service unit. The airy-rt-cap command with its RT bandwidth package
and the boot unit that applies the budget before the audio daemons
share one verdict implementation. The memory and swap ceiling is a unit
of its own rather than a post step of the bandwidth unit: it only needs
the slice directories, which exist at boot, while the bandwidth budget
needs the desktop slice, which only exists after login, so a partial
budget used to skip the ceiling entirely and leave swap unbounded. The
ceiling is also the one value systemd resets to infinity on reload, so a
timer rewrites it every minute and retries what a busy slice rejected at
boot. The
airy-rt-coexist unit pair raises
the desktop slice weight on a runtime property when the CPU pressure
crosses the threshold and leaves the static baseline alone, so a boot
without a daemon to explain it comes back at the baseline weight. The
airy-power command with its power and thermal package applies the
platform profile, CPU governor and energy preference on boot and on a
one-minute timer, so the verdict shown by hand is the verdict the boot
applied. The airy-probe command with its trace package reports the ten
agent tracepoints, the two injection channels and the three static
counters, so an acceptance run has one evidence source instead of three
ad hoc reads. The airy-observe command's hardware subcommand, backed by the
survey package, reports what the machine actually has: a class with no sysfs
node is absent, a device state is copied verbatim, and an rfkill switch left
off is blocked, with cpu, block and net mandatory and every other class
optional. Its firmware subcommand compares the file names the loaded modules
declare against this boot's kernel log and keeps three states apart, so a
driver that loaded without finding its blob is missing rather than ok and a
file with no log line is unknown rather than loaded. The airy-rt-lat command
measures wake-up latency from a FIFO periodic thread, so the real-time
acceptance gate runs on a machine that only installed this package. The
airy-thinkdual command with its decision core scores task complexity and
switches between the fast and the slow thinking modes, hot-reloading its
policy without disturbing running tasks. The airy-cogflow command runs the
three-phase cognitive loop on top of that decision, guarding plan depth and
permissions, compensating completed nodes on failure and retrying at most
once before recording the outcome. Units
are installed disabled; the installer enables them explicitly so that
server and desktop profiles can opt out without editing the payload.

%prep
%setup -q -c -T
install -m 0644 %{SOURCE44} airy-rt-lat.c
tar -xzf %{SOURCE82}
# services 的 CMake 以 ../kernel/include/uapi 引用契约头，因此把 UAPI 归档
# 还原到内核树相对位置，而不是把整棵内核源码塞进源码包。
mkdir -p kernel
tar -xzf %{SOURCE89} -C kernel
tar -xzf %{SOURCE88}
# security 用户态有两套产物（Landlock 沙箱、IPC 对账），共用同一棵源码树与
# 同一个 CMake 根：整目录交付后，出树构建一次编出两个 CLI，避免为每个子目录
# 各维护一份构建入口。
tar -xzf %{SOURCE107}
# 云原生用户态只有一棵源码树：CRD 校验/规划与 JSON 读取件共用同一 CMake
# 根，清单随包安装到固定目录，供集群侧 apply 与人工核对。
tar -xzf %{SOURCE108}
# 认知用户态只编 Thinkdual 一个 CLI；它经默认相对路径读取上面还原的
# kernel/include/uapi，不复制任何 [SC] 枚举取值。
tar -xzf %{SOURCE109}
# 三个观测 CLI（token/mem/perf）同属 system/obs：整目录交付后各自出树构建，
# token/mem 复用上面还原的 kernel/include/uapi 契约头，perf 不读内核头。
tar -xzf %{SOURCE116}

%build
gcc %{optflags} -std=c11 -Wall -Wextra -Werror -o airy-rt-lat \
    airy-rt-lat.c -lpthread
# 三个守护与单元同包交付；BUILD_TESTING=OFF 只编产物，单测在 CI 门禁里跑。
cmake -S services -B services-build -DCMAKE_BUILD_TYPE=Release \
    -DBUILD_TESTING=OFF
cmake --build services-build -j "$(nproc 2>/dev/null || printf '1')" \
    --target config_d logger_d macro_d
# Landlock 沙箱与 IPC 对账同在 security 根下构建；BUILD_TESTING=OFF 只编产物，
# 单测由 CI 门禁在源码树上跑；构建目录留在源码树外，避免污染归档内容。
cmake -S security -B security-build -DCMAKE_BUILD_TYPE=Release \
    -DBUILD_TESTING=OFF
cmake --build security-build -j "$(nproc 2>/dev/null || printf '1')" \
    --target airy-landlock airy-reconcile
# CRD 校验、规划、shim 运行时、CNI 链式插件与 agentctl 共用同一棵源码树；
# agentctl 只读 [SC] 契约头，构建入口未传 AIRY_HDR_ROOT 时默认取 %%prep 还原
# 的 kernel/include/uapi，并以 -idirafter 排在系统目录之后；其余目标不读内核头。
cmake -S cloudnative -B cloudnative-build -DCMAKE_BUILD_TYPE=Release \
    -DBUILD_TESTING=OFF
cmake --build cloudnative-build -j "$(nproc 2>/dev/null || printf '1')" \
    --target airy-crdctl airy-shim airy-cni airy-supernode agentctl
# Thinkdual 的复杂度评分与模式判定只读 UAPI 契约头；构建入口按默认相对
# 路径找到 %%prep 还原的 kernel/include/uapi，不传额外变量。
cmake -S cognition/thinkdual -B cognition-build -DCMAKE_BUILD_TYPE=Release \
    -DBUILD_TESTING=OFF
cmake --build cognition-build -j "$(nproc 2>/dev/null || printf '1')" \
    --target airy-thinkdual
# 认知数据流在同一棵契约树上复用 td 静态库，构建入口自行以相对路径找到
# %%prep 还原的 kernel/include/uapi；先装上游再装下游，避免并行目标竞争。
cmake -S cognition/flow -B cognition-flow-build -DCMAKE_BUILD_TYPE=Release \
    -DBUILD_TESTING=OFF
cmake --build cognition-flow-build -j "$(nproc 2>/dev/null || printf '1')" \
    --target airy-cogflow
# 三个观测 CLI 共用 system/obs 的公共解析层，各自独立出树构建。token/mem 的
# 构建入口未传 AIRY_HDR_ROOT 时默认取 %%prep 还原的 kernel/include/uapi，并以
# -idirafter 排在系统目录之后；perf 不读内核头，无需额外变量。
cmake -S obs/token -B obs-token-build -DCMAKE_BUILD_TYPE=Release
cmake --build obs-token-build -j "$(nproc 2>/dev/null || printf '1')" \
    --target airy-token
cmake -S obs/mem -B obs-mem-build -DCMAKE_BUILD_TYPE=Release
cmake --build obs-mem-build -j "$(nproc 2>/dev/null || printf '1')" \
    --target airy-mem
cmake -S obs/perf -B obs-perf-build -DCMAKE_BUILD_TYPE=Release
cmake --build obs-perf-build -j "$(nproc 2>/dev/null || printf '1')" \
    --target airy-perf
# 会话入口与桌面共用同一份 TUI 工作区：按键判定、状态写入与渲染都在库里，
# 三个入口只做进程边界。归档内 vendor/ 是唯一依赖来源，离线编译，构建机
# 不访问 crates.io；CARGO_HOME 落进构建目录，避免写用户家目录。
cd tui
CARGO_HOME="$PWD/.cargo-home" CARGO_NET_OFFLINE=true \
    cargo build --release --locked --offline
# 词表是构建期资产：编译成 AIRYIME1 随包分发，运行期不再需要生成器。
# 输入固定为仓库内 data/words.tsv，输出落 target/，与二进制同一清理边界。
target/release/dict-build crates/boot-ime/data/words.tsv target/base.dict

%install
install -d -m 0755 %{buildroot}%{_unitdir}
install -m 0644 %{SOURCE1} %{SOURCE2} %{SOURCE3} %{SOURCE4} %{SOURCE5} \
    %{SOURCE6} %{SOURCE7} %{SOURCE8} %{SOURCE9} %{SOURCE10} %{SOURCE11} \
    %{SOURCE12} %{SOURCE13} %{SOURCE14} %{SOURCE16} \
    %{SOURCE23} %{SOURCE24} %{SOURCE27} \
    %{SOURCE30} %{SOURCE31} %{SOURCE32} %{SOURCE35} %{SOURCE51} %{SOURCE52} \
    %{SOURCE37} %{SOURCE38} %{SOURCE42} %{SOURCE43} %{SOURCE45} \
    %{SOURCE55} %{SOURCE60} %{SOURCE61} %{SOURCE63} %{SOURCE74} %{SOURCE75} \
    %{SOURCE80} %{SOURCE110} %{SOURCE111} %{SOURCE112} %{SOURCE95} %{SOURCE96} \
    %{SOURCE97} \
    %{buildroot}%{_unitdir}/
# 注销回落的触发面单独落一条安装规则：发版 gate 的交付路径表按绝对路径
# 逐条核对，批量 install 的 Source 列表展开不出文件名（§17.19.30）。
install -m 0644 %{SOURCE115} \
    %{buildroot}%{_unitdir}/airy-session-logout.path
install -m 0644 %{SOURCE0} %{SOURCE15} %{buildroot}%{_unitdir}/
install -d -m 0755 %{buildroot}%{_unitdir}/user.slice.d
install -m 0644 %{SOURCE46} \
    %{buildroot}%{_unitdir}/user.slice.d/50-airymax-memory.conf
install -d -m 0755 %{buildroot}%{_unitdir}/systemd-fsck-root.service.d \
    %{buildroot}%{_unitdir}/systemd-fsck@.service.d
install -m 0644 %{SOURCE67} \
    %{buildroot}%{_unitdir}/systemd-fsck-root.service.d/50-console-ascii.conf
install -m 0644 %{SOURCE67} \
    %{buildroot}%{_unitdir}/systemd-fsck@.service.d/50-console-ascii.conf
install -d -m 0755 %{buildroot}%{_unitdir}/dbus.socket.d
install -m 0644 %{SOURCE68} \
    %{buildroot}%{_unitdir}/dbus.socket.d/10-airymax-listen-reset.conf
install -m 0644 %{SOURCE69} \
    %{buildroot}%{_unitdir}/dbus.socket.d/20-airymax-listen-run.conf
install -d -m 0755 %{buildroot}%{_unitdir}/lightdm.service.d \
    %{buildroot}%{_unitdir}/airymax-desktop-ready.service.d \
    %{buildroot}%{_unitdir}/plymouth-quit.service.d \
    %{buildroot}%{_unitdir}/kdump.service.d
install -m 0644 %{SOURCE76} \
    %{buildroot}%{_unitdir}/lightdm.service.d/10-airymax-session-choice.conf
install -m 0644 %{SOURCE77} \
    %{buildroot}%{_unitdir}/airymax-desktop-ready.service.d/20-airymax-session-mode.conf
install -m 0644 %{SOURCE114} \
    %{buildroot}%{_unitdir}/plymouth-quit.service.d/10-airymax-plymouth-quit.conf
install -m 0644 %{SOURCE122} \
    %{buildroot}%{_unitdir}/kdump.service.d/50-airymax-kdump-nice.conf
# 判据与状态写入跟调用它们的单元同包：两者同属一个安装事务，升级时不会出现
# 「单元已经换成新版、判据还是旧的」。两处都以绝对路径调用，落点固定。
install -d -m 0755 %{buildroot}/usr/lib/airymaxos/desktop
install -m 0755 %{SOURCE78} \
    %{buildroot}/usr/lib/airymaxos/desktop/airy-session-cond.sh
install -m 0755 %{SOURCE79} \
    %{buildroot}/usr/lib/airymaxos/desktop/airy-session-state
# 注销钩子由 lightdm 以 root 在会话结束后执行，只提交切换作业；它与切换单元
# 同包，避免出现「钩子已装、单元还没装」的升级窗口。
install -m 0755 %{SOURCE81} \
    %{buildroot}/usr/lib/airymaxos/desktop/airy-session-cleanup.sh
install -d -m 0755 %{buildroot}/usr/lib/airymaxos/scripts
install -m 0755 %{SOURCE17} %{SOURCE18} %{SOURCE50} %{SOURCE53} \
    %{SOURCE54} %{SOURCE56} %{SOURCE59} %{SOURCE62} %{SOURCE64} \
    %{SOURCE72} %{buildroot}/usr/lib/airymaxos/scripts/
install -d -m 0755 %{buildroot}%{_presetdir}
install -m 0644 %{SOURCE19} %{SOURCE20} %{buildroot}%{_presetdir}/
install -d -m 0755 %{buildroot}%{_tmpfilesdir}
install -m 0644 %{SOURCE73} %{buildroot}%{_tmpfilesdir}/airymax-llm.conf
install -m 0644 %{SOURCE113} %{buildroot}%{_tmpfilesdir}/airymax-session.conf
install -m 0644 %{SOURCE49} %{buildroot}/usr/lib/airymaxos/boot-set
install -d -m 0755 %{buildroot}%{_bindir}
install -m 0755 %{SOURCE21} %{buildroot}%{_bindir}/airy-disk
install -m 0755 %{SOURCE22} %{buildroot}%{_bindir}/airy-update
install -m 0755 %{SOURCE28} %{buildroot}%{_bindir}/airy-model
install -m 0755 %{SOURCE33} %{buildroot}%{_bindir}/airy-rt-cap
install -m 0755 %{SOURCE36} %{buildroot}%{_bindir}/airy-power
install -m 0755 %{SOURCE40} %{buildroot}%{_bindir}/airy-probe
install -m 0755 %{SOURCE57} %{buildroot}%{_bindir}/airy-bright
install -m 0755 %{SOURCE65} %{buildroot}%{_bindir}/airy-deb
install -m 0755 %{SOURCE70} %{buildroot}%{_bindir}/airy-pkg
install -m 0755 %{SOURCE83} %{buildroot}%{_bindir}/airy-locale
install -m 0755 %{SOURCE85} %{buildroot}%{_bindir}/airy-charset
install -m 0755 %{SOURCE120} %{buildroot}%{_bindir}/airymaxos-config-check
install -m 0755 %{SOURCE91} %{buildroot}%{_bindir}/airy-alert
install -m 0755 %{SOURCE92} %{buildroot}%{_bindir}/airy-alertd
install -m 0755 %{SOURCE93} %{buildroot}%{_bindir}/airy-backup
install -m 0755 %{SOURCE94} %{buildroot}%{_bindir}/airy-incident
install -m 0755 %{SOURCE101} %{buildroot}%{_bindir}/airy-agent
install -m 0755 %{SOURCE103} %{buildroot}%{_bindir}/airy-memory
install -m 0755 %{SOURCE105} %{buildroot}%{_bindir}/airy-station
install -m 0755 security-build/landlock/airy-landlock \
    %{buildroot}%{_bindir}/airy-landlock
# 出厂策略给出默认可写根与只读系统路径；管理员在本机副本上增删规则，
# 路径处于数据目录而不是配置目录，便于只读挂载时仍可读取。
install -d -m 0755 %{buildroot}%{_datadir}/airymax/landlock
install -m 0644 security/landlock/policies/agent.conf \
    %{buildroot}%{_datadir}/airymax/landlock/agent.conf
install -m 0755 airy-rt-lat %{buildroot}%{_bindir}/airy-rt-lat
# 三个观测 CLI 与其它入口同放 /usr/bin：token/mem 读 /proc/airy，perf 编排上游 perf。
install -m 0755 obs-token-build/airy-token %{buildroot}%{_bindir}/airy-token
install -m 0755 obs-mem-build/airy-mem %{buildroot}%{_bindir}/airy-mem
install -m 0755 obs-perf-build/airy-perf %{buildroot}%{_bindir}/airy-perf
# 六条路径由单元 ExecStart 直接给出，缺一条就是开机降级；安装时不改名、
# 不建软链，保持与单元文本逐字一致。
for tui_bin in boot-ime boot-tui airy-session-pick airy-session-mode asr-gateway airy-tui-exec; do
    install -m 0755 "tui/target/release/${tui_bin}" \
        "%{buildroot}%{_bindir}/${tui_bin}"
done
# 模型目录随包交付空目录；模型资产由可选的 airy-asr-model 包落到这里。
# 缺失时网关照常监听并报 asr=unavailable，故目录存在但不预置任何文件。
install -d -m 0755 %{buildroot}%{_datadir}/airymaxos/asr
# 基础词典是 boot-ime 的唯一数据源；缺包时守护仍启动并回 ime=no-dict。
install -d -m 0755 %{buildroot}%{_datadir}/airymaxos/ime
install -m 0644 tui/target/base.dict \
    %{buildroot}%{_datadir}/airymaxos/ime/base.dict
install -d -m 0755 %{buildroot}%{_datadir}/airymaxos/system/tui/themes
install -m 0644 tui/themes/*.toml \
    %{buildroot}%{_datadir}/airymaxos/system/tui/themes/
# 审批目录由 airy-tui-exec 在运行时读取，目录本身随包交付；内容由管理员填写。
install -d -m 0755 %{buildroot}%{_sysconfdir}/airymaxos/system/tui/approvals.d
install -d -m 0755 %{buildroot}%{python3_sitelib}
tar -C %{buildroot}%{python3_sitelib} -xzf %{SOURCE25}
tar -C %{buildroot}%{python3_sitelib} -xzf %{SOURCE26}
tar -C %{buildroot}%{python3_sitelib} -xzf %{SOURCE29}
tar -C %{buildroot}%{python3_sitelib} -xzf %{SOURCE34}
tar -C %{buildroot}%{python3_sitelib} -xzf %{SOURCE39}
tar -C %{buildroot}%{python3_sitelib} -xzf %{SOURCE41}
tar -C %{buildroot}%{python3_sitelib} -xzf %{SOURCE48}
tar -C %{buildroot}%{python3_sitelib} -xzf %{SOURCE58}
tar -C %{buildroot}%{python3_sitelib} -xzf %{SOURCE66}
tar -C %{buildroot}%{python3_sitelib} -xzf %{SOURCE71}
tar -C %{buildroot}%{python3_sitelib} -xzf %{SOURCE84}
tar -C %{buildroot}%{python3_sitelib} -xzf %{SOURCE86}
tar -C %{buildroot}%{python3_sitelib} -xzf %{SOURCE87}
tar -C %{buildroot}%{python3_sitelib} -xzf %{SOURCE98}
tar -C %{buildroot}%{python3_sitelib} -xzf %{SOURCE99}
tar -C %{buildroot}%{python3_sitelib} -xzf %{SOURCE100}
# 默认抑制规则是运维可覆盖的配置数据，按 CMake 的安装布局落到 share，
# 不随 Python 包留在 site-packages：守护的 DEFAULT_RULES 只认 share 与
# /etc 两处，数据留在包内时守护起得来却加载不到规则，CLI 也会以
# 「no rules directory found」告终。
install -d -m 0755 %{buildroot}%{_datadir}/airymax/alert/rules.d
install -m 0644 %{buildroot}%{python3_sitelib}/alert_d/rules/10-default.json \
    %{buildroot}%{_datadir}/airymax/alert/rules.d/10-default.json
rm -rf %{buildroot}%{python3_sitelib}/alert_d/rules
tar -C %{buildroot}%{python3_sitelib} -xzf %{SOURCE102}
tar -C %{buildroot}%{python3_sitelib} -xzf %{SOURCE104}
tar -C %{buildroot}%{python3_sitelib} -xzf %{SOURCE106}
tar -C %{buildroot}%{python3_sitelib} -xzf %{SOURCE121}
# 编码策略模板随工具包交付，装机时落成一次配置：%%config(noreplace) 保留现场
# 改动，模板本身是默认值的唯一事实源，工具不内建第二份。
install -d -m 0755 %{buildroot}%{_sysconfdir}/agentrt
install -m 0640 %{buildroot}%{python3_sitelib}/airycharset/charset.conf \
    %{buildroot}%{_sysconfdir}/agentrt/charset.conf
# 工作站的出厂配置同样由包内的唯一事实源落成，%%check 会把它与内建默认值
# 逐项比对；控制台因此在没有本地改动的机器上也有一份可读的配置基线。
install -m 0640 %{buildroot}%{python3_sitelib}/devstation/default.conf \
    %{buildroot}%{_sysconfdir}/agentrt/devstation.conf
# 守护二进制与单元在同一次安装事务里：单元 ExecStart 已经指向
# /usr/sbin/*_d，二进制晚一个包交付就是开机 203/EXEC。设备规则同理——
# 字符设备默认 0600 root:root，非 root 守护没有属组规则就打不开。
install -d -m 0755 %{buildroot}%{_sbindir}
install -m 0755 services-build/daemons/config_d/config_d \
    services-build/daemons/logger_d/logger_d \
    services-build/daemons/macro_d/macro_d %{buildroot}%{_sbindir}/
install -m 0755 security-build/ipc/airy-reconcile \
    %{buildroot}%{_sbindir}/airy-reconcile
install -m 0755 cloudnative-build/crd/airy-crdctl \
    %{buildroot}%{_sbindir}/airy-crdctl
install -m 0755 cloudnative-build/shim/airy-shim \
    %{buildroot}%{_sbindir}/airy-shim
install -m 0755 cloudnative-build/cni/airy-cni \
    %{buildroot}%{_sbindir}/airy-cni
install -m 0755 cloudnative-build/supernode/airy-supernode \
    %{buildroot}%{_sbindir}/airy-supernode
install -m 0755 cloudnative-build/agentctl/agentctl \
    %{buildroot}%{_bindir}/agentctl
install -m 0755 cognition-build/airy-thinkdual \
    %{buildroot}%{_sbindir}/airy-thinkdual
install -m 0755 cognition-flow-build/airy-cogflow \
    %{buildroot}%{_sbindir}/airy-cogflow
# 清单与示例随包落成：集群侧 apply 与人工核对都以安装后的这份为准，
# 不在仓库外另存副本，避免两处声明各自漂移。
install -d -m 0755 %{buildroot}%{_datadir}/airymax/crd/manifests \
    %{buildroot}%{_datadir}/airymax/crd/examples
install -m 0644 cloudnative/crd/manifests/*.yaml \
    %{buildroot}%{_datadir}/airymax/crd/manifests/
install -m 0644 cloudnative/crd/examples/*.yaml \
    %{buildroot}%{_datadir}/airymax/crd/examples/
install -m 0640 services/daemons/config_d/etc/agentrt.conf \
    services/daemons/config_d/etc/airy_ipc.conf \
    services/daemons/logger_d/etc/logger.conf \
    services/daemons/macro_d/etc/macro-superv.conf \
    %{buildroot}%{_sysconfdir}/agentrt/
install -d -m 0755 %{buildroot}/usr/lib/udev/rules.d
install -m 0644 %{SOURCE90} %{buildroot}/usr/lib/udev/rules.d/60-airymax.rules
# sysctl 跨内核版本共享：airymaxos-kernel 是 install-only 包，多版本并行时
# 不能由它持有 /etc 文件（旧版本卸载会误删或覆盖），统一由非 install-only
# 的 airymaxos-system 交付（OS-OPS-105）。
install -d -m 0755 %{buildroot}%{_sysconfdir}/sysctl.d
install -m 0644 %{SOURCE117} %{SOURCE118} %{SOURCE119} \
    %{buildroot}%{_sysconfdir}/sysctl.d/

%check
# 单元的 SuccessExitStatus 一行可以列多个码，断言的是「码集包含 N」而不是
# 「整行相等」。整行相等等于把单元内容抄进配方，单元增删一个码断言就假红
# （run 42817932668：单元已写成 `=10 2`，配方仍在找 `=10`）。
uc_ok()
{
    sed -n 's/^SuccessExitStatus=//p' "$1" | tr ' ' '\n' | grep -qx "$2"
}
test -x %{buildroot}/usr/lib/airymaxos/scripts/firstboot.sh
test -x %{buildroot}%{_sbindir}/airy-reconcile
test -x %{buildroot}%{_sbindir}/airy-crdctl
test -x %{buildroot}%{_sbindir}/airy-shim
test -x %{buildroot}%{_sbindir}/airy-cni
test -x %{buildroot}%{_sbindir}/airy-supernode
test -x %{buildroot}%{_bindir}/agentctl
test -x %{buildroot}%{_sbindir}/airy-thinkdual
test -x %{buildroot}%{_sbindir}/airy-cogflow
test -x %{buildroot}/usr/lib/airymaxos/scripts/health_check.sh
test -x %{buildroot}/usr/lib/airymaxos/scripts/boot_set.sh
test -x %{buildroot}/usr/lib/airymaxos/scripts/ui.sh
test -x %{buildroot}/usr/lib/airymaxos/scripts/stage_run.sh
test -x %{buildroot}/usr/lib/airymaxos/scripts/boot_mount.sh
test -x %{buildroot}/usr/lib/airymaxos/scripts/boot_watch.sh
test -x %{buildroot}/usr/lib/airymaxos/scripts/net_doctor.sh
bash -n %{buildroot}/usr/lib/airymaxos/scripts/net_doctor.sh
bash -n %{buildroot}/usr/lib/airymaxos/scripts/boot_set.sh
bash -n %{buildroot}/usr/lib/airymaxos/scripts/ui.sh
bash -n %{buildroot}/usr/lib/airymaxos/scripts/stage_run.sh
bash -n %{buildroot}/usr/lib/airymaxos/scripts/boot_mount.sh
bash -n %{buildroot}/usr/lib/airymaxos/scripts/boot_watch.sh
bash -n %{buildroot}/usr/lib/airymaxos/scripts/con.sh
# ukui 兼容链接的判据是「链接落在 /usr/bin，且重复执行不再新建」。用临时树
# 验证：对构建机的 /usr/libexec 真建链需要 root，也会污染构建环境。
test -x %{buildroot}/usr/lib/airymaxos/scripts/ukui-compat.sh
bash -n %{buildroot}/usr/lib/airymaxos/scripts/ukui-compat.sh
ukui_root="$(mktemp -d)"
install -d -m 0755 "${ukui_root}/usr/bin"
# 桩直接写成脚本，不借 `command -v true` 取可执行文件：true 是 shell 内建，
# command -v 对它回的是名字 "true" 而不是路径，install 于是去 stat 当前目录
# 下的文件 true，%%check 在容器里必然失败（run 42815827730）。桩只需要「存在
# 且可执行」，内容是什么与判据无关。
for ukui_stub in ukui-touchpadserver ukui-mouseserver not-a-ukui-tool; do
    printf '#!/bin/sh\nexit 0\n' > "${ukui_root}/usr/bin/${ukui_stub}"
    chmod 0755 "${ukui_root}/usr/bin/${ukui_stub}"
done
bash %{buildroot}/usr/lib/airymaxos/scripts/ukui-compat.sh "${ukui_root}" >/dev/null
test "$(readlink "${ukui_root}/usr/libexec/ukui-touchpadserver")" \
    = /usr/bin/ukui-touchpadserver
test "$(readlink "${ukui_root}/usr/libexec/ukui-mouseserver")" \
    = /usr/bin/ukui-mouseserver
test ! -e "${ukui_root}/usr/libexec/not-a-ukui-tool"
test -z "$(bash %{buildroot}/usr/lib/airymaxos/scripts/ukui-compat.sh \
    "${ukui_root}")"
rm -rf "${ukui_root}"
test "$(bash -c '. %{buildroot}/usr/lib/airymaxos/scripts/ui.sh; ui_total')" = 9
# 阶段行与卡点报告共用 con.sh 的通道判据；source 失败时 ui_total 仍能打印，
# 上面那条断言看不出缺失，故这里直接断言判据函数确实被引入。
test "$(bash -c '. %{buildroot}/usr/lib/airymaxos/scripts/ui.sh;
    declare -F con_sink >/dev/null && echo ok')" = ok
test -x %{buildroot}%{_bindir}/airy-disk
test -x %{buildroot}%{_bindir}/airy-update
test -x %{buildroot}%{_bindir}/airy-model
test -x %{buildroot}%{_bindir}/airy-rt-cap
test -x %{buildroot}%{_bindir}/airy-power
test -x %{buildroot}%{_bindir}/airy-probe
test -x %{buildroot}%{_bindir}/airy-bright
test -x %{buildroot}%{_bindir}/airy-deb
test -x %{buildroot}%{_bindir}/airy-pkg
test -x %{buildroot}%{_bindir}/airy-locale
test -x %{buildroot}%{_bindir}/airy-charset
test -x %{buildroot}%{_bindir}/airymaxos-config-check
test -x %{buildroot}%{_bindir}/airy-alert
test -x %{buildroot}%{_bindir}/airy-alertd
test -x %{buildroot}%{_bindir}/airy-backup
test -x %{buildroot}%{_bindir}/airy-incident
test -x %{buildroot}%{_bindir}/airy-agent
test -x %{buildroot}%{_bindir}/airy-memory
test -x %{buildroot}%{_bindir}/airy-station
test -x %{buildroot}%{_bindir}/airy-rt-lat
test -x %{buildroot}%{_bindir}/airy-token
test -x %{buildroot}%{_bindir}/airy-mem
test -x %{buildroot}%{_bindir}/airy-perf
# 守护二进制、出厂配置与设备规则必须一起落盘：单元只引用路径，三件缺
# 任何一件都要等到开机才暴露，且症状是 inactive 而不是安装失败。
for airy_daemon in config_d logger_d macro_d; do
    airy_dbin="%{buildroot}%{_sbindir}/${airy_daemon}"
    test -x "${airy_dbin}"
    test ! -L "${airy_dbin}"
    test "$(od -An -tx1 -N4 "${airy_dbin}" | tr -d ' \n')" = 7f454c46
done
for airy_conf in agentrt.conf airy_ipc.conf logger.conf macro-superv.conf \
    devstation.conf charset.conf; do
    test -s "%{buildroot}%{_sysconfdir}/agentrt/${airy_conf}"
done
grep -qx 'header_size = 128' \
    %{buildroot}%{_sysconfdir}/agentrt/airy_ipc.conf
grep -qx 'device = /dev/airy_superv' \
    %{buildroot}%{_sysconfdir}/agentrt/macro-superv.conf
grep -q 'KERNEL=="airy_log", GROUP="airy-log", MODE="0660"' \
    %{buildroot}/usr/lib/udev/rules.d/60-airymax.rules
grep -q 'KERNEL=="airy_superv", GROUP="airy", MODE="0660"' \
    %{buildroot}/usr/lib/udev/rules.d/60-airymax.rules
PYTHONPATH=%{buildroot}%{python3_sitelib} python3 -B -c '
import airydisk.cli
import airyupdate.cli
import airyllm.cli
import airymax_rt.cli
import airymax_power.cli
import airymax_probe.cli
import airymax_observe.cli
import airybright.cli
import airydeb.cli
import airypkg.cli
import airylocale.cli
import airycharset.cli
import airylib.cli
import backup.cli
import incident.cli
import agent.cli
import memory.cli
import devstation.cli
import alert_d.cli
import configcheck.cli'
PYTHONPATH=%{buildroot}%{python3_sitelib} python3 -B -c \
    'from devstation import config; got = config.load("%{buildroot}%{_sysconfdir}/agentrt/devstation.conf"); assert got == dict(config.DEFAULTS)'
PYTHONPATH=%{buildroot}%{python3_sitelib} python3 -B \
    %{buildroot}%{_bindir}/airy-locale check --matrix-only |
    grep -q 'AIRYMAX-LOCALE-CHECK ok locales=8 p0=2'
PYTHONPATH=%{buildroot}%{python3_sitelib} python3 -B \
    %{buildroot}%{_bindir}/airy-charset show \
    --conf %{buildroot}%{_sysconfdir}/agentrt/charset.conf |
    grep -q 'AIRYMAX-CHARSET-SHOW ok enc=UTF-8 sources=5'
PYTHONPATH=%{buildroot}%{python3_sitelib} python3 -B -m airymax_observe --help >/dev/null
test -f %{buildroot}%{_unitdir}/agentrt.target
test -f %{buildroot}%{_unitdir}/agentrt-firstboot.service
test -f %{buildroot}%{_unitdir}/airy-incident@.service
grep -qxF 'ConditionPathExists=/usr/bin/airy-incident' \
    %{buildroot}%{_unitdir}/airy-incident@.service
grep -qF 'ExecStart=/usr/bin/airy-incident create --severity P2' \
    %{buildroot}%{_unitdir}/airy-incident@.service
! grep -qF '/usr/sbin/airyctl' %{buildroot}%{_unitdir}/airy-incident@.service
test -f %{buildroot}%{_unitdir}/airy-alert.service
test -f %{buildroot}%{_unitdir}/airymax-backup.service
test -f %{buildroot}%{_unitdir}/airymax-backup.timer
grep -qxF 'ExecStart=/usr/bin/airy-alertd' \
    %{buildroot}%{_unitdir}/airy-alert.service
test -s %{buildroot}%{_datadir}/airymax/alert/rules.d/10-default.json
PYTHONPATH=%{buildroot}%{python3_sitelib} python3 -B -c '
from alert_d.rules import load_rules
got = load_rules("%{buildroot}%{_datadir}/airymax/alert/rules.d")
assert got, "default rules empty"'
grep -qxF 'ExecStart=/usr/bin/airy-backup --actor systemd auto' \
    %{buildroot}%{_unitdir}/airymax-backup.service
test -f %{buildroot}%{_unitdir}/airymax-update-check.timer
grep -qxF 'OnCalendar=daily' \
    %{buildroot}%{_unitdir}/airymax-update-check.timer
uc_ok %{buildroot}%{_unitdir}/airymax-update-check.service 10
test -f %{buildroot}%{_unitdir}/airy-llm.service
grep -qxF 'ExecStart=/usr/bin/airy-model serve' \
    %{buildroot}%{_unitdir}/airy-llm.service
grep -qxF 'StateDirectory=airy-llm' \
    %{buildroot}%{_unitdir}/airy-llm.service
grep -qxF 'StateDirectoryMode=0755' \
    %{buildroot}%{_unitdir}/airy-llm.service
grep -qxF 'User=airy' %{buildroot}%{_unitdir}/airy-llm.service
grep -qxF 'SupplementaryGroups=airy-cogn' \
    %{buildroot}%{_unitdir}/airy-llm.service
test -f %{buildroot}%{_tmpfilesdir}/airymax-llm.conf
grep -qxF 'd /var/lib/airy-llm 0755 airy airy -' \
    %{buildroot}%{_tmpfilesdir}/airymax-llm.conf
test -f %{buildroot}%{_tmpfilesdir}/airymax-session.conf
grep -qxF 'd /run/airymaxos/tui 0755 amuser amuser -' \
    %{buildroot}%{_tmpfilesdir}/airymax-session.conf
grep -qxF 'd /var/lib/airy/agents 0755 airy airy -' \
    %{buildroot}%{_tmpfilesdir}/airymax-session.conf
grep -qxF 'ConditionPathExists=/var/lib/airy-llm/manifest.json' \
    %{buildroot}%{_unitdir}/airy-llm.service
grep -qxF 'Slice=airymax-agent.slice' \
    %{buildroot}%{_unitdir}/airy-llm.service
test -f %{buildroot}%{_unitdir}/airymax-agent.slice
grep -qxF 'MemoryMax=90%' \
    %{buildroot}%{_unitdir}/airymax-agent.slice
grep -qxF 'MemorySwapMax=10%' \
    %{buildroot}%{_unitdir}/airymax-agent.slice
test -f %{buildroot}%{_unitdir}/user.slice.d/50-airymax-memory.conf
grep -qxF 'MemoryMax=85%' \
    %{buildroot}%{_unitdir}/user.slice.d/50-airymax-memory.conf
grep -qxF 'MemorySwapMax=15%' \
    %{buildroot}%{_unitdir}/user.slice.d/50-airymax-memory.conf
test -f %{buildroot}%{_unitdir}/systemd-fsck-root.service.d/50-console-ascii.conf
test -f %{buildroot}%{_unitdir}/systemd-fsck@.service.d/50-console-ascii.conf
grep -qxF 'Environment=LANG=C LC_ALL=C' \
    %{buildroot}%{_unitdir}/systemd-fsck@.service.d/50-console-ascii.conf
test -f %{buildroot}%{_unitdir}/dbus.socket.d/10-airymax-listen-reset.conf
grep -qxF 'ListenStream=' \
    %{buildroot}%{_unitdir}/dbus.socket.d/10-airymax-listen-reset.conf
test -f %{buildroot}%{_unitdir}/dbus.socket.d/20-airymax-listen-run.conf
grep -qxF 'ListenStream=/run/dbus/system_bus_socket' \
    %{buildroot}%{_unitdir}/dbus.socket.d/20-airymax-listen-run.conf
# 引导期会话选择：窗口必须留足、选择器必须能独占 tty1；两者任一写错的表现
# 都是「倒计时没走完就回到登录提示」或「按键被 getty 抢走」，从服务状态上
# 看不出来。首次开机等 120 秒；此后按记住的选择只留 5 秒，少了按键来不及，
# 多了每次开机都白等。boot-tui 不得带 [Install]：它由选择器显式 start，被
# 固定拉起就等于没有选择。drop-in 的判据逐行断言，改错一个字会让 GUI 在选了
# TUI 的机器上照样启动。
test -f %{buildroot}%{_unitdir}/airy-session-choice.service
grep -qxF 'ExecStart=/usr/bin/airy-session-pick --timeout 120 --default gui --repeat-timeout 5' \
    %{buildroot}%{_unitdir}/airy-session-choice.service
grep -qxF 'TimeoutStartSec=150' \
    %{buildroot}%{_unitdir}/airy-session-choice.service
grep -qxF 'Conflicts=getty@tty1.service rescue.target' \
    %{buildroot}%{_unitdir}/airy-session-choice.service
test -f %{buildroot}%{_unitdir}/boot-tui.service
grep -qxF 'ExecStart=/usr/bin/boot-tui' \
    %{buildroot}%{_unitdir}/boot-tui.service
grep -qxF 'ExecStartPost=-+/usr/lib/airymaxos/desktop/airy-session-state tui' \
    %{buildroot}%{_unitdir}/boot-tui.service
# 会话入口要在共用目录里 bind /run/airy/input.sock：目录 0770、Preserve=yes
# 缺一不可——前者决定能不能 bind，后者决定退出 TUI 时会不会连带删掉另外
# 三条守护套接字，让再切回 TUI 时无入口可用。
grep -qxF 'RuntimeDirectory=airy' \
    %{buildroot}%{_unitdir}/boot-tui.service
grep -qxF 'RuntimeDirectoryMode=0770' \
    %{buildroot}%{_unitdir}/boot-tui.service
grep -qxF 'Group=amuser' %{buildroot}%{_unitdir}/boot-tui.service
# 帧缓冲 /dev/fb0 属 root:video 0660：单元缺 video 属组就打不开它，汉字会
# 退回 VT 字形表显示成方块，而服务状态仍然正常，只能靠装后检查拦住。
grep -qxF 'SupplementaryGroups=video' \
    %{buildroot}%{_unitdir}/boot-tui.service
# systemd 按 TTYReset=yes 在启动后复位终端，会把 boot-tui 设好的 KD_GRAPHICS
# 打回 KD_TEXT 并让 fbcon 重绘清空帧缓冲，标题栏与顶部初始行永久缺失；终端
# 恢复由 boot-tui 自己负责，退出后 getty@tty1 会再清一次。
grep -qxF 'TTYReset=no' %{buildroot}%{_unitdir}/boot-tui.service
! grep -q '^\[Install\]' %{buildroot}%{_unitdir}/boot-tui.service
# 输入法守护：套接字目录必须由 systemd 建在 /run/airy，且必须早于选择器与
# 会话入口——顺序写反的表现是首帧中文输入撞上「socket 还没建好」，从单元
# 状态上看不出来。词典缺失时守护继续服务（ime=no-dict），故 Restart 只覆盖
# 进程失败，不把这条降级路径变成反复重启。
test -f %{buildroot}%{_unitdir}/boot-ime.service
grep -qxF 'ExecStart=/usr/bin/boot-ime' \
    %{buildroot}%{_unitdir}/boot-ime.service
grep -qxF 'RuntimeDirectory=airy' \
    %{buildroot}%{_unitdir}/boot-ime.service
# 共用 /run/airy 的四个单元以不同用户运行，目录与套接字都必须放行属组
# amuser：目录 0770 让会话入口能在其中 bind，套接字 0660 让同组客户端能
# 连。mode 若退回 0755/0600，症状是连接 EACCES，单元状态却仍是 active。
grep -qxF 'RuntimeDirectoryMode=0770' \
    %{buildroot}%{_unitdir}/boot-ime.service
grep -qxF 'Group=amuser' %{buildroot}%{_unitdir}/boot-ime.service
grep -qxF 'Before=airy-session-choice.service boot-tui.service' \
    %{buildroot}%{_unitdir}/boot-ime.service
grep -qxF 'WantedBy=sysinit.target' \
    %{buildroot}%{_unitdir}/boot-ime.service
# 语音识别网关：与输入法守护同批，同样在 /run/airy 建套接字并早于选择器。
# 单元只放行 AF_UNIX 且不得 PrivateDevices——采集走 /dev/snd，隐藏设备会让
# arecord 打不开而门禁却仍报 ready，故障只在首次识别时冒出来。组 audio 是
# 设备访问的硬依赖：amuser 的附加组只有 wheel 与 nopasswdlogin。
test -f %{buildroot}%{_unitdir}/asr-gateway.service
grep -qxF 'ExecStart=/usr/bin/asr-gateway' \
    %{buildroot}%{_unitdir}/asr-gateway.service
grep -qxF 'RuntimeDirectory=airy' \
    %{buildroot}%{_unitdir}/asr-gateway.service
grep -qxF 'RuntimeDirectoryMode=0770' \
    %{buildroot}%{_unitdir}/asr-gateway.service
grep -qxF 'Group=amuser' %{buildroot}%{_unitdir}/asr-gateway.service
grep -qxF 'Before=airy-session-choice.service boot-tui.service' \
    %{buildroot}%{_unitdir}/asr-gateway.service
grep -qxF 'SupplementaryGroups=audio' \
    %{buildroot}%{_unitdir}/asr-gateway.service
grep -qxF 'WantedBy=sysinit.target' \
    %{buildroot}%{_unitdir}/asr-gateway.service
! grep -q '^PrivateDevices=' %{buildroot}%{_unitdir}/asr-gateway.service
test -d %{buildroot}%{_datadir}/airymaxos/asr
# 特权执行面：root 常驻守护，帧内没有实参通道；ProtectSystem=full 而非
# strict——被调前端要写 /var，strict 会让它们直接失败；不设 PrivateDevices
# 是只读探测要枚举设备。两条都是有意选择，用负向断言钉住，防止下一次
# 「加固」把它们改坏。
test -f %{buildroot}%{_unitdir}/airy-tui-exec.service
grep -qxF 'ExecStart=/usr/bin/airy-tui-exec' \
    %{buildroot}%{_unitdir}/airy-tui-exec.service
grep -qxF 'User=root' %{buildroot}%{_unitdir}/airy-tui-exec.service
grep -qxF 'Group=amuser' %{buildroot}%{_unitdir}/airy-tui-exec.service
grep -qxF 'RuntimeDirectory=airy' \
    %{buildroot}%{_unitdir}/airy-tui-exec.service
grep -qxF 'RuntimeDirectoryMode=0770' \
    %{buildroot}%{_unitdir}/airy-tui-exec.service
grep -qxF 'Before=airy-session-choice.service boot-tui.service' \
    %{buildroot}%{_unitdir}/airy-tui-exec.service
grep -qxF 'ProtectSystem=full' %{buildroot}%{_unitdir}/airy-tui-exec.service
grep -qxF 'WantedBy=sysinit.target' \
    %{buildroot}%{_unitdir}/airy-tui-exec.service
! grep -q '^PrivateDevices=' %{buildroot}%{_unitdir}/airy-tui-exec.service
# 词典四项缺一不可：magic、version、词条数与 crc32。只断言「文件存在」会让
# 写了一半或版本漂移的坏词典随包出厂，运行期只剩 ime=no-dict 而无人发现。
test -f tui/target/base.dict
test "$(head -c 8 tui/target/base.dict)" = "AIRYIME1"
test "$(od -An -tu2 -j8 -N2 tui/target/base.dict | tr -d ' ')" = "1"
python3 - <<'PY'
import struct
import zlib
with open("tui/target/base.dict", "rb") as fh:
    blob = fh.read()
count, pool_n, crc = struct.unpack_from("<III", blob, 12)
assert count > 60000, count
assert 24 + 12 * count + pool_n <= len(blob), "pool"
assert zlib.crc32(blob[24:]) & 0xFFFFFFFF == crc, "crc32"
PY
test -f %{buildroot}%{_unitdir}/lightdm.service.d/10-airymax-session-choice.conf
grep -qxF 'ExecCondition=/usr/lib/airymaxos/desktop/airy-session-cond.sh gui lightdm.service' \
    %{buildroot}%{_unitdir}/lightdm.service.d/10-airymax-session-choice.conf
test -f %{buildroot}%{_unitdir}/airymax-desktop-ready.service.d/20-airymax-session-mode.conf
grep -qxF 'ExecCondition=/usr/lib/airymaxos/desktop/airy-session-cond.sh gui airymax-desktop-ready.service' \
    %{buildroot}%{_unitdir}/airymax-desktop-ready.service.d/20-airymax-session-mode.conf
grep -qxF 'ExecStartPost=-+/usr/lib/airymaxos/desktop/airy-session-state gui' \
    %{buildroot}%{_unitdir}/airymax-desktop-ready.service.d/20-airymax-session-mode.conf
test -f %{buildroot}%{_unitdir}/plymouth-quit.service.d/10-airymax-plymouth-quit.conf
grep -qxF 'ConditionPathExists=/run/plymouth/pid' \
    %{buildroot}%{_unitdir}/plymouth-quit.service.d/10-airymax-plymouth-quit.conf
test -f %{buildroot}%{_unitdir}/kdump.service.d/50-airymax-kdump-nice.conf
grep -qxF 'Nice=19' \
    %{buildroot}%{_unitdir}/kdump.service.d/50-airymax-kdump-nice.conf
grep -qxF 'IOSchedulingClass=idle' \
    %{buildroot}%{_unitdir}/kdump.service.d/50-airymax-kdump-nice.conf
# 判据与状态写入必须是可执行脚本：缺可执行位时 systemd 只报 203/EXEC，从单元
# 状态上看不出是权限问题。三个出口在此复跑：无 desired 放行（没有选择器的
# 机器保持原行为）、desired=tui 时 gui 判据必须拒绝、参数非法必须拒绝。
test -x %{buildroot}/usr/lib/airymaxos/desktop/airy-session-cond.sh
test -x %{buildroot}/usr/lib/airymaxos/desktop/airy-session-state
sh -n %{buildroot}/usr/lib/airymaxos/desktop/airy-session-cond.sh
sh -n %{buildroot}/usr/lib/airymaxos/desktop/airy-session-state
airy_dir=$(mktemp -d)
AIRY_SESSION_DIR="${airy_dir}" \
    %{buildroot}/usr/lib/airymaxos/desktop/airy-session-cond.sh gui
AIRY_SESSION_DIR="${airy_dir}" \
    %{buildroot}/usr/lib/airymaxos/desktop/airy-session-state tui
test "$(cat "${airy_dir}/mode")" = "tui"
test "$(cat "${airy_dir}/desired")" = "tui"
if AIRY_SESSION_DIR="${airy_dir}" \
    %{buildroot}/usr/lib/airymaxos/desktop/airy-session-cond.sh gui; then
    exit 1
fi
if %{buildroot}/usr/lib/airymaxos/desktop/airy-session-cond.sh desk; then
    exit 1
fi
rm -rf "${airy_dir}"
# 运行期切换：入口只提交本单元的启动作业，真正的停旧／起新／回滚都在这里以
# root 完成。实例占位符必须原样进命令行（换成固定实例名会让另一个方向切不
# 过去）；不设 [Install]，否则开机会先跑一次切换；就绪等待窗口必须覆盖
# 「等 90 秒 + 回滚再等 90 秒」，写小了会在中间态被 systemd 杀掉。
test -f %{buildroot}%{_unitdir}/airy-session-switch@.service
grep -qxF 'ExecStart=/usr/bin/airy-session-mode --switch %%i' \
    %{buildroot}%{_unitdir}/airy-session-switch@.service
grep -qxF 'TimeoutStartSec=300' \
    %{buildroot}%{_unitdir}/airy-session-switch@.service
! grep -q '^\[Install\]' %{buildroot}%{_unitdir}/airy-session-switch@.service
# 注销钩子只在 lightdm 会话结束后跑，写错目标实例名的表现是「注销后仍回
# 桌面」，从日志里看不出。可执行位与语法同判据。
test -f %{buildroot}%{_unitdir}/airy-session-logout.path
grep -qxF 'PathExists=/run/airymaxos/session/logout-request' \
    %{buildroot}%{_unitdir}/airy-session-logout.path
grep -qxF 'Unit=airy-session-switch@tui.service' \
    %{buildroot}%{_unitdir}/airy-session-logout.path
grep -qxF 'WantedBy=multi-user.target' \
    %{buildroot}%{_unitdir}/airy-session-logout.path
grep -qxF 'disable airy-session-logout.path' \
    %{buildroot}%{_presetdir}/90-airymax.preset
# 注销钩子只投递请求、不启动单元：它跑在会话的受限域里，直接 systemctl
# start 会被拒绝；启动由 path 单元在 systemd 自己的域内完成（§17.19.30）。
test -x %{buildroot}/usr/lib/airymaxos/desktop/airy-session-cleanup.sh
sh -n %{buildroot}/usr/lib/airymaxos/desktop/airy-session-cleanup.sh
grep -qxF ': >"$AIRY_SESSION_DIR/.logout-request.new" 2>/dev/null || exit 0' \
    %{buildroot}/usr/lib/airymaxos/desktop/airy-session-cleanup.sh
! grep -q 'systemctl --no-block start airy-session-switch' \
    %{buildroot}/usr/lib/airymaxos/desktop/airy-session-cleanup.sh
test -f %{buildroot}%{_unitdir}/airy-boot-mount.service
grep -qxF 'ExecStart=/usr/lib/airymaxos/scripts/stage_run.sh 基础挂载 3 root,boot,efi /usr/lib/airymaxos/scripts/boot_mount.sh' \
    %{buildroot}%{_unitdir}/airy-boot-mount.service
grep -qxF 'Before=agentrt-firstboot.service airy-disk-mount.service agentrt.target multi-user.target' \
    %{buildroot}%{_unitdir}/airy-boot-mount.service
uc_ok %{buildroot}%{_unitdir}/airy-boot-mount.service 3
grep -qxF 'disable airy-boot-mount.service' \
    %{buildroot}%{_presetdir}/90-airymax.preset
test -f %{buildroot}%{_unitdir}/airy-boot-watch.service
grep -qxF 'ExecStart=/usr/lib/airymaxos/scripts/boot_watch.sh' \
    %{buildroot}%{_unitdir}/airy-boot-watch.service
test -f %{buildroot}%{_unitdir}/airy-boot-watch.timer
grep -qxF 'OnBootSec=60s' \
    %{buildroot}%{_unitdir}/airy-boot-watch.timer
grep -qxF 'Unit=airy-boot-watch.service' \
    %{buildroot}%{_unitdir}/airy-boot-watch.timer
grep -qxF 'disable airy-boot-watch.timer' \
    %{buildroot}%{_presetdir}/90-airymax.preset
test -f %{buildroot}%{_unitdir}/airymax-net-doctor.service
grep -qxF 'ExecStart=-/usr/lib/airymaxos/scripts/net_doctor.sh' \
    %{buildroot}%{_unitdir}/airymax-net-doctor.service
grep -qxF 'After=NetworkManager.service' \
    %{buildroot}%{_unitdir}/airymax-net-doctor.service
grep -qxF 'Before=graphical.target' \
    %{buildroot}%{_unitdir}/airymax-net-doctor.service
grep -qxF 'Type=oneshot' %{buildroot}%{_unitdir}/airymax-net-doctor.service
grep -qxF 'RemainAfterExit=yes' \
    %{buildroot}%{_unitdir}/airymax-net-doctor.service
grep -qxF 'RuntimeDirectory=airymaxos' \
    %{buildroot}%{_unitdir}/airymax-net-doctor.service
grep -qxF 'RuntimeDirectoryMode=0755' \
    %{buildroot}%{_unitdir}/airymax-net-doctor.service
grep -qxF 'disable airymax-net-doctor.service' \
    %{buildroot}%{_presetdir}/90-airymax.preset
test -f %{buildroot}%{_unitdir}/airy-disk-mount.service
grep -qxF 'ExecStart=/usr/lib/airymaxos/scripts/stage_run.sh 数据分区 4 - /usr/bin/airy-disk mount' \
    %{buildroot}%{_unitdir}/airy-disk-mount.service
grep -qxF 'Before=agentrt.target multi-user.target airy-rt-bandwidth.service' \
    %{buildroot}%{_unitdir}/airy-disk-mount.service
test -f %{buildroot}%{_unitdir}/airy-disk-health.service
grep -qxF 'ConditionPathIsMountPoint=/data' \
    %{buildroot}%{_unitdir}/airy-disk-health.service
test -f %{buildroot}%{_unitdir}/airy-disk-health.timer
grep -qxF 'OnCalendar=daily' \
    %{buildroot}%{_unitdir}/airy-disk-health.timer
test -f %{buildroot}%{_unitdir}/airy-rt-bandwidth.service
grep -qxF 'ExecStart=/usr/lib/airymaxos/scripts/stage_run.sh 运行时带宽 3 state,applied /usr/bin/airy-rt-cap apply' \
    %{buildroot}%{_unitdir}/airy-rt-bandwidth.service
uc_ok %{buildroot}%{_unitdir}/airy-rt-bandwidth.service 3
! grep -q '^ExecStartPost=' \
    %{buildroot}%{_unitdir}/airy-rt-bandwidth.service
grep -qxF 'Before=agentrt.target rtkit-daemon.service user@.service display-manager.service airy-rt-memcap.service' \
    %{buildroot}%{_unitdir}/airy-rt-bandwidth.service
test -f %{buildroot}%{_unitdir}/airy-rt-memcap.service
grep -qxF 'ExecStart=/usr/lib/airymaxos/scripts/stage_run.sh 换页上限 3 layout,steps /usr/bin/airy-rt-cap memcap --apply' \
    %{buildroot}%{_unitdir}/airy-rt-memcap.service
uc_ok %{buildroot}%{_unitdir}/airy-rt-memcap.service 3
grep -qxF 'disable airy-rt-memcap.service' \
    %{buildroot}%{_presetdir}/90-airymax.preset
test -f %{buildroot}%{_unitdir}/airy-rt-memcap.timer
grep -qxF 'Unit=airy-rt-memcap.service' \
    %{buildroot}%{_unitdir}/airy-rt-memcap.timer
grep -qxF 'OnUnitInactiveSec=60s' \
    %{buildroot}%{_unitdir}/airy-rt-memcap.timer
grep -qxF 'disable airy-rt-memcap.timer' \
    %{buildroot}%{_presetdir}/90-airymax.preset
! grep -q '^RemainAfterExit=' \
    %{buildroot}%{_unitdir}/airy-rt-memcap.service
test -f %{buildroot}%{_unitdir}/airy-rt-coexist.service
grep -qxF 'ExecStart=/usr/lib/airymaxos/scripts/stage_run.sh 桌面RT共存 - mode,weight,current,applied /usr/bin/airy-rt-cap coexist --apply' \
    %{buildroot}%{_unitdir}/airy-rt-coexist.service
grep -qxF 'Before=agentrt.target display-manager.service' \
    %{buildroot}%{_unitdir}/airy-rt-coexist.service
test -f %{buildroot}%{_unitdir}/airy-rt-coexist.timer
grep -qxF 'OnUnitInactiveSec=60s' \
    %{buildroot}%{_unitdir}/airy-rt-coexist.timer
grep -qxF 'Unit=airy-rt-coexist.service' \
    %{buildroot}%{_unitdir}/airy-rt-coexist.timer
grep -qxF 'disable airy-rt-coexist.service' \
    %{buildroot}%{_presetdir}/90-airymax.preset
grep -qxF 'disable airy-rt-coexist.timer' \
    %{buildroot}%{_presetdir}/90-airymax.preset
test -f %{buildroot}%{_unitdir}/airy-power.service
grep -qxF 'ExecStart=/usr/lib/airymaxos/scripts/stage_run.sh 电源与热治理 3 landed,cap,severity,charge /usr/bin/airy-power apply' \
    %{buildroot}%{_unitdir}/airy-power.service
uc_ok %{buildroot}%{_unitdir}/airy-power.service 3
grep -qxF 'Before=agentrt.target display-manager.service airy-rt-coexist.service' \
    %{buildroot}%{_unitdir}/airy-power.service
grep -qE '^RuntimeDirectory=([^ ]+ +)*airy-power( |$)' \
    %{buildroot}%{_unitdir}/airy-power.service
test -f %{buildroot}%{_unitdir}/airy-power.timer
grep -qxF 'OnUnitInactiveSec=60s' \
    %{buildroot}%{_unitdir}/airy-power.timer
grep -qxF 'Unit=airy-power.service' \
    %{buildroot}%{_unitdir}/airy-power.timer
grep -qxF 'disable airy-power.service' \
    %{buildroot}%{_presetdir}/90-airymax.preset
grep -qxF 'disable airy-power.timer' \
    %{buildroot}%{_presetdir}/90-airymax.preset
grep -qxF 'disable airy-rt-bandwidth.service' \
    %{buildroot}%{_presetdir}/90-airymax.preset
grep -qxF 'disable airy-disk-mount.service' \
    %{buildroot}%{_presetdir}/90-airymax.preset
grep -qxF 'disable airy-disk-health.timer' \
    %{buildroot}%{_presetdir}/90-airymax.preset
grep -qxF 'disable airy-llm.service' \
    %{buildroot}%{_presetdir}/90-airymax.preset
grep -qF 'Requires=sysinit.target ' %{buildroot}%{_unitdir}/agentrt.target
grep -qxF 'Before=airy-disk-mount.service agentrt.target multi-user.target' \
    %{buildroot}%{_unitdir}/agentrt-firstboot.service
test -f %{buildroot}%{_presetdir}/90-airymax.preset
grep -qxF 'disable agentrt.target' \
    %{buildroot}%{_presetdir}/90-airymax.preset
grep -qxF 'disable agentrt-*.service' \
    %{buildroot}%{_presetdir}/90-airymax.preset
test -f %{buildroot}%{_presetdir}/99-airymax-default-disable.preset
grep -qxF 'disable *' \
    %{buildroot}%{_presetdir}/99-airymax-default-disable.preset
# 启用清单只断言格式与本包自有治理项：清单里的兄弟包单元（发行包的
# airymax-desktop-ready、上游的 lightdm 等）在本 buildroot 内不存在，
# 逐项存在性由源码级用例 tests/tools/test_boot_set.py 跨包核对。
test -s %{buildroot}/usr/lib/airymaxos/boot-set
! grep -q "$(printf '\r')" %{buildroot}/usr/lib/airymaxos/boot-set
! grep -q "$(printf '\t')" %{buildroot}/usr/lib/airymaxos/boot-set
! grep -Eqv '^([[:space:]]*(#|$)|[A-Za-z0-9@._-]+\.(service|timer|target|slice|socket|path)([[:space:]]+enable)?)$' \
    %{buildroot}/usr/lib/airymaxos/boot-set
test -z "$(grep -Ev '^[[:space:]]*(#|$)' %{buildroot}/usr/lib/airymaxos/boot-set |
    awk '{print $1}' | sort | uniq -d)"
for unit in airy-rt-bandwidth.service airy-rt-memcap.service \
    airy-rt-memcap.timer airy-power.service airy-power.timer \
    airy-rt-coexist.service airy-rt-coexist.timer airy-disk-mount.service \
    airy-disk-health.timer airymax-update-check.timer \
    airy-boot-mount.service airy-boot-watch.timer \
    airymax-net-doctor.service boot-ime.service asr-gateway.service \
    airy-tui-exec.service airy-session-logout.path; do
    grep -qxF "${unit}" %{buildroot}/usr/lib/airymaxos/boot-set || exit 1
done
# 占用会话终端的单元在升级重放里只下启用位：立即启动会重置并挂断 tty1，
# 把正在显示的会话打掉。这一列丢了，升级本身就会变成一次「会话消失」。
grep -qxF 'airy-session-choice.service enable' \
    %{buildroot}/usr/lib/airymaxos/boot-set
# 单元引用的六条入口必须真的落盘：0.0.5 的 session-choice 在 4 秒内以
# 203/EXEC 失败，正是因为打包清单只核对了单元文本、没有核对二进制。
# 断言四件事：存在、可执行、是 ELF、不是软链（软链会让架构归属失真）。
for tui_bin in boot-ime boot-tui airy-session-pick airy-session-mode asr-gateway airy-tui-exec; do
    tui_path="%{buildroot}%{_bindir}/${tui_bin}"
    test -x "${tui_path}"
    test ! -L "${tui_path}"
    test "$(od -An -tx1 -N4 "${tui_path}" | tr -d ' \n')" = 7f454c46
done
test -s %{buildroot}%{_datadir}/airymaxos/system/tui/themes/airy-dark.toml
test -d %{buildroot}%{_sysconfdir}/airymaxos/system/tui/approvals.d
# sysctl 三层配置：OS-OPS-103/104 下限与手册 §7.1 取证前置都必须落盘
sysctl_dir=%{buildroot}%{_sysconfdir}/sysctl.d
for f in 00-system-default.conf 50-kernel-tuning.conf \
    99-airymaxos-microcorert.conf; do
    test -f "${sysctl_dir}/${f}"
done
grep -qx 'kernel.panic = 10' \
    "${sysctl_dir}/50-kernel-tuning.conf"
grep -qx 'kernel.sysrq = 1' \
    "${sysctl_dir}/50-kernel-tuning.conf"
grep -qx 'vm.max_map_count = 262144' \
    "${sysctl_dir}/99-airymaxos-microcorert.conf"
grep -qx 'kernel.msgmni = 32768' \
    "${sysctl_dir}/99-airymaxos-microcorert.conf"
# 6.6 EEVDF 已移除这两个键，写下会让 sysctl --system 报错
! grep -rqE '^kernel\.sched_(latency_ns|min_granularity_ns) ' \
    "${sysctl_dir}"
# OS-OPS-125：同一键不得跨文件重复声明
! grep -h '^[a-z]' "${sysctl_dir}"/*.conf |
    awk '{print $1}' | sort | uniq -d | grep -q .

%pre
# 服务账户与附属组是单元的硬依赖：User=airy、Group=airy，各单元的
# SupplementaryGroups 覆盖 12 个业务组。账户或组缺失时单元以 217/USER 或
# 216/GROUP 失败，资产装得再全也起不来，且只会在 journal 里留一行——装机
# 时看不出来，装机后表现为整栈永远 inactive。因此这里让事务失败，而不是
# 交付一个「装完即坏」的系统。组清单是 system/tools/units_lint.py 中
# SERVICES[*].groups 的并集，lint 反向核对两者一致；循环建组使新增组不必
# 另抄一行。已存在时不改动，升级路径保持幂等。
for grp in airy airy-cogn airy-net airy-dev airy-sched airy-monitor \
    airy-alert airy-backup airy-memory airy-security airy-log airy-vfs \
    airy-config; do
    getent group "$grp" >/dev/null || groupadd -r "$grp" || exit 1
done
getent passwd airy >/dev/null ||
    useradd -r -g airy -G airy-cogn -d /var/lib/airy-llm -M \
        -s /sbin/nologin -c "AirymaxOS Agent Runtime" airy || exit 1
exit 0

%post
if command -v systemd-tmpfiles >/dev/null 2>&1; then
    systemd-tmpfiles --create %{_tmpfilesdir}/airymax-llm.conf \
        %{_tmpfilesdir}/airymax-session.conf \
        >/dev/null 2>&1 || :
fi
if command -v systemctl >/dev/null 2>&1; then
    systemctl daemon-reload >/dev/null 2>&1 || :
    # OS-OPS-106：升级后重放 sysctl；装机 chroot 没有运行中的 systemd，
    # 由 Kickstart 安装后脚本的 sysctl --system 承担。
    if [ -d /run/systemd/system ]; then
        systemctl restart systemd-sysctl >/dev/null 2>&1 || :
        # OS-OPS-114：升级后校验配置；失败（退出码非 0/1）阻止 daemon
        # 栈启动并已由工具发告警，避免带协议漂移的配置被拉起。
        airy_cfg_rc=0
        /usr/bin/airymaxos-config-check --all >/dev/null 2>&1 ||
            airy_cfg_rc=$?
        if [ "${airy_cfg_rc}" -ne 0 ] && [ "${airy_cfg_rc}" -ne 1 ]; then
            systemctl stop agentrt.target >/dev/null 2>&1 || :
        fi
    fi
fi

%postun
if command -v systemctl >/dev/null 2>&1; then
    systemctl daemon-reload >/dev/null 2>&1 || :
fi

# 升级路径的启用点。preset 只表达默认关闭，装机由 kickstart 调同一个脚本
# 下启用位；已运行机器升级到本版本时没有任何组件碰 systemd，新治理单元
# 装完就是关的，症状是换页无上界、电源与热治理不接管而无人察觉。
# 脚本以 enable --now --no-block 落位，不把事务挂在一个正在启动的单元上；
# 失败不回滚，单元自身会留下 failed 状态供归因。管理员要关掉某项治理应
# mask 单元，enable 对 masked 无效。只有 systemd 在跑时才动作：镜像
# 合成的 chroot 与装机前的 %%posttrans 都不该改启用位。
# ukui 的 D-Bus 服务声明把 Exec 指向 /usr/libexec，二进制却在 /usr/bin，
# 激活即失败，控制中心各模块打开是空的。补齐动作不依赖 systemd 是否在跑：
# 镜像合成与升级都要落链接，否则新装的机器仍要等一次人工干预。
%posttrans
if [ -x /usr/lib/airymaxos/scripts/ukui-compat.sh ]; then
    /usr/lib/airymaxos/scripts/ukui-compat.sh || :
fi
if [ -d /run/systemd/system ] && [ -x /usr/lib/airymaxos/scripts/boot_set.sh ]; then
    /usr/lib/airymaxos/scripts/boot_set.sh || :
fi

%files
%defattr(-, root, root, -)
%dir /usr/lib/airymaxos
%dir /usr/lib/airymaxos/scripts
/usr/lib/airymaxos/scripts/*.sh
%dir /usr/lib/airymaxos/desktop
/usr/lib/airymaxos/desktop/airy-session-cond.sh
/usr/lib/airymaxos/desktop/airy-session-state
/usr/lib/airymaxos/desktop/airy-session-cleanup.sh
/usr/lib/airymaxos/boot-set
%{_unitdir}/*.service
%{_unitdir}/*.slice
%dir %{_unitdir}/user.slice.d
%{_unitdir}/user.slice.d/*.conf
%dir %{_unitdir}/systemd-fsck-root.service.d
%dir %{_unitdir}/systemd-fsck@.service.d
%{_unitdir}/systemd-fsck-root.service.d/*.conf
%{_unitdir}/systemd-fsck@.service.d/*.conf
%dir %{_unitdir}/dbus.socket.d
%{_unitdir}/dbus.socket.d/*.conf
%dir %{_unitdir}/lightdm.service.d
%{_unitdir}/lightdm.service.d/*.conf
%dir %{_unitdir}/airymax-desktop-ready.service.d
%{_unitdir}/airymax-desktop-ready.service.d/*.conf
%dir %{_unitdir}/plymouth-quit.service.d
%{_unitdir}/plymouth-quit.service.d/*.conf
%dir %{_unitdir}/kdump.service.d
%{_unitdir}/kdump.service.d/*.conf
%{_unitdir}/*.target
%{_unitdir}/*.timer
%{_unitdir}/*.path
%{_presetdir}/90-airymax.preset
%{_presetdir}/99-airymax-default-disable.preset
%{_tmpfilesdir}/airymax-llm.conf
%{_tmpfilesdir}/airymax-session.conf
%{_bindir}/airy-disk
%{_bindir}/airy-update
%{_bindir}/airy-model
%{_bindir}/airy-rt-cap
%{_bindir}/airy-power
%{_bindir}/airy-probe
%{_bindir}/airy-bright
%{_bindir}/airy-deb
%{_bindir}/airy-pkg
%{_bindir}/airy-locale
%{_bindir}/airy-charset
%{_bindir}/airymaxos-config-check
%{_bindir}/airy-alert
%{_bindir}/airy-alertd
%{_bindir}/airy-backup
%{_bindir}/airy-incident
%{_bindir}/airy-agent
%{_bindir}/airy-memory
%{_bindir}/airy-station
%{_bindir}/airy-landlock
%{_bindir}/airy-rt-lat
%{_bindir}/airy-token
%{_bindir}/airy-mem
%{_bindir}/airy-perf
%{_sbindir}/config_d
%{_sbindir}/logger_d
%{_sbindir}/macro_d
%{_sbindir}/airy-reconcile
%{_sbindir}/airy-crdctl
%{_sbindir}/airy-shim
%{_sbindir}/airy-cni
%{_sbindir}/airy-supernode
%{_bindir}/agentctl
%{_sbindir}/airy-thinkdual
%{_sbindir}/airy-cogflow
%dir %{_datadir}/airymax/crd
%dir %{_datadir}/airymax/crd/manifests
%dir %{_datadir}/airymax/crd/examples
%{_datadir}/airymax/crd/manifests/*.yaml
%{_datadir}/airymax/crd/examples/*.yaml
%attr(0640, root, airy) %config(noreplace) %{_sysconfdir}/agentrt/agentrt.conf
%attr(0640, root, airy) %config(noreplace) %{_sysconfdir}/agentrt/airy_ipc.conf
%attr(0640, root, airy) %config(noreplace) %{_sysconfdir}/agentrt/logger.conf
%attr(0640, root, airy) %config(noreplace) %{_sysconfdir}/agentrt/devstation.conf
%attr(0640, root, airy) %config(noreplace) %{_sysconfdir}/agentrt/macro-superv.conf
/usr/lib/udev/rules.d/60-airymax.rules
%{_bindir}/boot-ime
%{_bindir}/boot-tui
%{_bindir}/asr-gateway
%{_bindir}/airy-tui-exec
%{_bindir}/airy-session-pick
%{_bindir}/airy-session-mode
%dir %{_datadir}/airymaxos
%dir %{_datadir}/airymaxos/system
%dir %{_datadir}/airymaxos/system/tui
%dir %{_datadir}/airymaxos/system/tui/themes
%{_datadir}/airymaxos/system/tui/themes/*.toml
%dir %{_datadir}/airymaxos/ime
%{_datadir}/airymaxos/ime/base.dict
%dir %{_datadir}/airymaxos/asr
%dir %{_datadir}/airymax
%dir %{_datadir}/airymax/alert
%dir %{_datadir}/airymax/alert/rules.d
%{_datadir}/airymax/alert/rules.d/10-default.json
%dir %{_datadir}/airymax/landlock
%{_datadir}/airymax/landlock/agent.conf
%dir %{_sysconfdir}/airymaxos
%dir %{_sysconfdir}/agentrt
%attr(0640, root, airy) %config(noreplace) %{_sysconfdir}/agentrt/charset.conf
%config(noreplace) %{_sysconfdir}/sysctl.d/00-system-default.conf
%config(noreplace) %{_sysconfdir}/sysctl.d/50-kernel-tuning.conf
%config(noreplace) %{_sysconfdir}/sysctl.d/99-airymaxos-microcorert.conf
%dir %{_sysconfdir}/airymaxos/system
%dir %{_sysconfdir}/airymaxos/system/tui
%dir %{_sysconfdir}/airymaxos/system/tui/approvals.d
%{python3_sitelib}/airydisk
%{python3_sitelib}/airyllm
%{python3_sitelib}/airyupdate
%{python3_sitelib}/airymax_rt
%{python3_sitelib}/airymax_power
%{python3_sitelib}/airymax_probe
%{python3_sitelib}/airymax_observe
%{python3_sitelib}/airybright
%{python3_sitelib}/airydeb
%{python3_sitelib}/airypkg
%{python3_sitelib}/airylocale
%{python3_sitelib}/airycharset
%{python3_sitelib}/airylib
%{python3_sitelib}/configcheck
%{python3_sitelib}/backup
%{python3_sitelib}/incident
%{python3_sitelib}/agent
%{python3_sitelib}/memory
%{python3_sitelib}/devstation
%{python3_sitelib}/alert_d

%changelog
* Sun Dec 27 2026 SPHARX <dev@spharx.com> - 0.0.5-24
- 为 kdump.service 安装 50-airymax-kdump-nice.conf：Nice=19、
  IOSchedulingClass=idle。首启 kdump initramfs 重建在 TCG 验收腿持续约
  330 秒且负载到 18，桌面会话启动与输入法引擎落位被拖慢；降低重建优先级
  不改启用状态与崩溃取证能力，只避免与交互会话争抢 CPU 与块设备带宽
* Wed Dec 23 2026 Decheng Li <lidecheng@spharx.cn> - 0.0.5-21
- 交付 /etc/sysctl.d 三层配置（系统默认、内核取证、MicroCoreRT），
  修复镜像未持久化 kernel.panic/sysrq/看门狗与 vm.max_map_count、
  kernel.msgmni 低于契约下限的问题；升级 %%post 重放 systemd-sysctl，
  装机由 Kickstart sysctl --system 应用。
- 交付 /usr/bin/airymaxos-config-check 与 configcheck 包，闭合 CA-046：
  校验 sysctl 三层、/etc/agentrt 必填项/权限/协议契约、systemd drop-in
  资源下界与用户级强制参数覆盖；新增 airy_ipc.conf 并统一 charset.conf
  为 0640 root:airy，首启与升级 %%post 失败即告警并阻止 daemon 栈启动。
* Wed Dec 16 2026 Liren Wang <wangliren@spharx.cn> - 0.0.5-20
- 内核 Airy 徽章改从 io_uring SQE 命令区读取，空槽零标签走失败关闭，
  注入与策略求值面闭合；引导 TUI 直接写帧缓冲并以内置 CJK 位图显示中文，
  读不到帧缓冲设备时回落 VT；
  系统包补齐等宽 CJK 族规则、统一 Agent 工作根到 /var/lib/airy/agents、
  验收报告以真实 548 往返作为 M1.5 硬判据；CI 套件收归主仓并修复夹具受
  运行环境变量与命名空间策略影响而误判的问题。载荷变化需要新的 NEVRA，
  发行号同步前进到 20。
* Tue Dec 15 2026 Liren Wang <wangliren@spharx.cn> - 0.0.5-19
- 内核配置断言补齐 Landlock，perf/bpftool 构建禁用 Python、Perl、
  LLVM 与 libbfd 探测以免带入目标机缺失的运行库，内核注释不再触发
  静态检查；
  会话脚本优先采用调用方覆盖目录并修正配置缺省形式；系统包安装即
  重放会话 tmpfiles 并断言 Agent 工作目录存在。载荷变化需要新的
  NEVRA，发行号同步前进到 19。
* Mon Dec 14 2026 Liren Wang <wangliren@spharx.cn> - 0.0.5-16
- 内核、系统与服务的 C 函数名缩短并清偿超长名，内核镜像与用户态包字节随
  之变化；验收报告脚本把 M1.5 控制面读数升为硬判据。载荷变化需要新的
  NEVRA，发行号同步前进到 16。
* Sun Dec 13 2026 Liren Wang <wangliren@spharx.cn> - 0.0.5-15
- ukui 兼容脚本改名为 kebab 形式，与 scripts/ 下其余入口同名同形；取源项、
  安装落点、%%check 断言与 %%posttrans 调用一起更新。载荷路径变化需要新的
  NEVRA，发行号同步前进到 15。
* Sat Dec 12 2026 Liren Wang <wangliren@spharx.cn> - 0.0.5-14
- 交付云原生控制面命令行 agentctl：构建入口此前只在传入 AIRY_HDR_ROOT 时
  才加这个目标，而打包构建不传该变量，配方从未编出它，镜像里的云原生命令
  只有 CRD 校验、shim、CNI 与 supernode 四个。现在两条取头入口都成立：
  传了导出根就用它，没传就回落到源码树 kernel/include/uapi 并以 -idirafter
  排在系统目录之后，linux/types.h 仍取系统 UAPI；两路都缺契约头即失败，
  不再静默跳过。安装位置 /usr/bin/agentctl，%%check 增可执行断言。
* Sat Dec 12 2026 Liren Wang <wangliren@spharx.cn> - 0.0.5-5
- 失败处理器改为驱动本包交付的台账。包内全部 OnFailure= 都指向
  airy-incident@，而该模板此前 exec 的是 /usr/sbin/airyctl、又以 airy 身份
  运行：两者都不在本包交付，模板在任何一次 OnFailure 上都只能以 203/EXEC
  失败，把一条失败放大成两条。现在改为本包的 /usr/bin/airy-incident，按该
  命令行的契约给出严重度与类别，检查项与 ExecStart 指向同一个二进制；账户
  与业务组由本包 %%pre 建。台账根 /var/lib/agentrt/incidents 交给
  StateDirectory= 建，首次失败不再依赖该目录已存在。
- 单元契约测试固定两条回归：改回 airyctl、删掉检查项，都判负。
* Sun Nov 29 2026 Liren Wang <wangliren@spharx.cn> - 0.0.5-4
- 三个守护共用 /run/airy 且保留运行目录，崩溃后残留的套接字会让重启时 bind
  得到 EADDRINUSE，再被启动限流打成 failed。启动前先分辨残留与在服务：
  connect 被拒说明上次留下的死套接字，删掉后重绑；连得上说明另一个实例在
  服务，启动失败而不抢占；非套接字文件不删。回收逻辑收进共用 crate run-sock，
  三个守护各自单行调用，单元注释同步订正为与 Preserve=yes 相符的表述。本包
  的单元注释随包重打，release 递增
* Sun Nov 29 2026 Liren Wang <wangliren@spharx.cn> - 0.0.5-3
- 交付特权执行面前端 airy-tui-exec 的守护入口与启动单元：单元以 root 常驻、
  Group=amuser 运行，在 /run/airy/exec.sock 监听，套接字 0660。客户端帧只有
  动作名与追踪号，实参由只读动作表给出，结构上没有 shell 拼接面；未知动作与
  协议级拒绝都不回显请求原文，审计主体取内核 SO_PEERCRED。单元以
  ProtectSystem=full 保留 /var 写入，不设 PrivateDevices；打包侧补 unit 静态
  断言、ELF 落点、boot-set 登记与 preset 的显式 disable，审批目录随包交付
* Sun Nov 29 2026 Liren Wang <wangliren@spharx.cn> - 0.0.5-2
- 交付语音识别网关 asr-gateway 的守护入口与启动单元：网关在 /run/airy/asr.sock
  监听，启动时一次判定模型、设备租约与模板库，三者任一不成立仍照常应答，
  只是门禁降为 asr=unavailable 或 asr=busy。无模型时客户端收到显式失败，
  而不是撞上「连接被拒绝」。采集经 arecord 落 WAV，识别按模型内模板取最近邻，
  结果连同音频摘要与时长回给客户端进入可编辑缓冲区。模型目录
  /usr/share/airymaxos/asr 随包交付空目录，资产由可选包供应。单元补齐
  SupplementaryGroups=audio 与 /dev/snd 访问，只放行 AF_UNIX；打包侧补
  unit 静态断言、ELF 落点与 boot-set 登记
* Thu Nov 19 2026 SPHARX <dev@spharx.com> - 0.0.5-1
- 版本基线抬到 0.0.5，与发行包 0.0.5-1 同源；发行号在新基线上从 1 重新计，
  本包只随身份号调整
- 交付引导期输入法守护 boot-ime 与应答帧：单元在 sysinit.target 拉起，
  RuntimeDirectory=airy 建 /run/airy，早于会话选择与会话入口。守护每条连接
  一个会话，未知帧与超长帧只关该连接；词典缺失时记 ime=no-dict 并用空词典
  继续服务。请求帧不变，新增守护→客户端应答帧使候选可被取回
* Tue Nov 17 2026 Decheng Li <lidecheng@spharx.cn> - 0.0.4-60
- 推理引擎的随行库改由调用方前置到加载路径。285H 以 build 25 重装后，
  airy-model selftest 的冒烟项以退出码 127 失败：引擎二进制以构建机的
  绝对路径作 RUNPATH，随行的 libllama/libggml 在目标机上解析不到，系统
  也没有指向 /usr/libexec/airy-llm 的全局加载路径。自检冒烟与启动器改为
  在同一处把引擎目录前置到 LD_LIBRARY_PATH，既有取值原样保留；库跟着
  可替换的引擎走，不为它写全局 ld.so 配置。新增加载路径三条用例、冒烟
  取到引擎目录一条与启动器一条，引擎相关用例共 44 个全绿
* Tue Nov 17 2026 Decheng Li <lidecheng@spharx.cn> - 0.0.4-59
- 首启联机探针随 airymaxos-release 0.0.4-26 改为快段加慢段。单窗口判定
  在 Wi-Fi 关联慢于 60 秒的机器上必然给出假阴性：285H build 25 的
  AIRYMAX-NET-OFFLINE 在租约到达之前就已落盘，且没有纠正机会。慢段默认
  600 秒继续观察，快段过期只落 AIRYMAX-NET-LATE 边界行，结论行仍只出现
  一次；本包只随身份号调整，探针实现与用例在 release 包内
* Tue Nov 17 2026 Decheng Li <lidecheng@spharx.cn> - 0.0.4-58
- 开机阶段行的 ASCII 折叠改在命令行上钉 locale。_ui_ascii 的 sed 是子进程，
  function 内的 local LC_ALL=C 不导出给它，它继承调用方的 LANG；285H 上
  LANG=zh_CN.UTF-8，方括号区间走排序规则后连 "[ 2/9 ]"、stage 代号与 token
  一并折成 "?"，九阶段行整行不可读（journal 里 216/GROUP 之外的另一处
  「卡住看不出问题在哪」）。改为 LC_ALL=C sed，并把连续非 ASCII 段折成
  一个 "?"：字节语义下一个汉字是三个字节，逐字节替换会把一个词拉成三个
  问号。新增一条源级用例，判据不依赖测试机是否装有排序 locale；285H 以
  zh_CN.UTF-8 实机复验 ok/note/FAIL 三行输出逐字正确
* Mon Nov 16 2026 Decheng Li <lidecheng@spharx.cn> - 0.0.4-57
- 首启只在 agentrt 载荷在位时拉起 agentrt.target，%%pre 建立单元契约声明的
  全部 13 个组。285H 现场：装机后重启 airy-llm，其 Requires 把首启重跑了
  一遍，首启无条件 start agentrt.target，13 个单元全部以 216/GROUP 失败；
  临时补组后再起仍是 203/EXEC——*_d 随 0.1.x 的 airymaxos-services 交付，
  不在 0.0.4 镜像内。缺载荷时启动整栈只会把「这一层还没装」写成一屏
  failed，掩盖真正的故障，因此首启按 airyctl 判据报 target=absent、照常落
  完成标记，与失败模板的 ConditionPathExists 用同一个路径。units_lint 增加
  两条门禁：SERVICES[*].groups 并集必须全部出现在 %%pre 建组清单中，首启的
  start_stack 必须先测 PAYLOAD 再启动 target
* Mon Nov 16 2026 Decheng Li <lidecheng@spharx.cn> - 0.0.4-56
- 模型运行根的属主与权限改由 tmpfiles.d 条目声明（d /var/lib/airy-llm
  0755 airy airy -），并由 %%pre 建立 airy 与 airy-cogn 两个服务账户。
  此前该目录由服务首启时以 root 身份创建、缺省 0750，两账户也不存在，
  桌面会话以普通用户读清单必得 EACCES，airy-status 的模型一行因此恒为
  absent——判定与权限各自正确，合起来却是一条错结论。0755 只放开读，
  写入仍只归服务账户；%%post 重放 tmpfiles，既有系统的属主漂移自愈
* Thu Nov 12 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-55
- 阶段结论行带上实测耗时。stage_run 在结论行关键值之前打印 ms=<毫秒>，
  取 EPOCHREALTIME 计算的开始到退出耗时；取不到时间源时不打印，避免把
  「没有读数」写成 0。耗时每轮都变，因此不进结论指纹，timer 重跑三个单元
  的重复抑制仍按关键值命中，不会把同一结论刷满 journal
* Thu Nov 12 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-54
- 给 oneshot 单元补上启动超时，并让卡点报告自带最后一句日志。
  agentrt-config 与 airy-incident@ 此前没有 TimeoutStartSec，按 systemd
  对 oneshot 的缺省即 infinity，ExecStart 一阻塞启动事务就无界等待，
  屏幕停在最后一行且无从归因；现分别给 30s/15s 与 20s/10s，并由
  units_lint 强制每个 oneshot 显式声明正整数超时，新单元无法再留同一个洞。
  boot_watch 的卡点报告追加 journal 末尾 8 行（journalctl 限时 5s，读不到
  即跳过），卡住时不必登录即可看到阻塞单元写下的最后一句
* Tue Nov 10 2026 Decheng Li <lidecheng@spharx.cn> - 0.0.4-53
- 补齐 ukui 服务声明与二进制落点之间的差。ukui-interface 的 12 个
  cn.kylinos.* D-Bus 服务文件写 Exec=/usr/libexec/ukui-*server，同一批 RPM
  把二进制装在 /usr/bin，/usr/libexec 下没有任何一个；D-Bus 按绝对路径
  execve，激活直接报 No such file or directory，285H 上控制中心的触控板、
  鼠标、键盘、电源等模块打开即空，而 ukui-*server 本体完好、手工执行正常。
  新增 ukui_compat.sh 在 %%posttrans 建兼容链接，清单从实际存在的
  /usr/bin/ukui-*server 推导，不维护第二份文件名表；%%check 用临时树断言
  链接目标与幂等性
* Tue Nov 10 2026 Decheng Li <lidecheng@spharx.cn> - 0.0.4-52
- 新增 /usr/bin/airy-pkg 与 airypkg 包：本地 .deb/.rpm 按后缀分派，
  .deb 转发 airy-deb 的 convert+dnf 路径，.rpm 直接交 dnf；回显、确认与
  pkexec 提权复用 airydeb.interact，桌面双击与终端命令因此只有一份行为
* Sun Nov 08 2026 Decheng Li <lidecheng@spharx.cn> - 0.0.4-51
- 把 dbus.socket 的 ListenStream 从 legacy 路径 /var/run 改到 /run。发行版
  单元写的是 /var/run/dbus/system_bus_socket，systemd 解析时自动改写并打印
  一条含 U+2192 的告警；冷启动阶段该告警经 /dev/kmsg 直落本地屏，而 VT
  字体 latarcyrheb-sun16 没有该字形，屏幕上多出一个方块——285H 冷启动时
  journalctl -k -b 的非 ASCII 行就只剩这一条。改路径而不是压日志：监听地址
  与 dbus-daemon 的 --address=systemd: 激活通道完全一致，告警不再产生
* Sun Nov 08 2026 Decheng Li <lidecheng@spharx.cn> - 0.0.4-50
- 给 systemd-fsck-root 与 systemd-fsck@ 加 locale 覆盖，把 fsck 结论钉回英文。
  单元带 StandardOutput=journal+console，e2fsck 的中文措辞直接落到本地屏，
  而 VT 字体没有 CJK 字形，285H 冷启动于是多出一行乱码；locale.conf 仍是
  zh_CN.UTF-8，桌面会话的语言不受影响
* Sat Nov 07 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-49
- 开机九阶段在 console 上只写 ASCII 代号，中文阶段名与关键值改写 journal。
  VT 用 latarcyrheb-sun16，该字体没有 CJK 字形，而 Linux VT 字体上限 512
  个字形装不进中文字库，285H 开屏九行因此全部是方块；同一份行改由 logger
  以中文入 journal，串口与 tty 拿到的是可读代号，事后取证不受影响
* Sat Nov 07 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-48
- 部署 airy-deb 与 airydeb 包，让没有 dpkg 和 alien 的机器也能安装 .deb。
  数据归档先用 tarfile 和 zstd 解到临时目录，再按 deb 元数据生成 spec 并
  交给 rpmbuild 构建，最后由 dnf 装入，整条链路只依赖 rpm 系自有工具。
- 维护者脚本默认拒绝安装并把全文打印出来，只有显式给出 --ignore-scripts
  才继续，且安装前仍把全文写到 stderr，让用户在知情的前提下放行。
- data 成员在落盘前逐个判定：绝对路径、.. 越界、指向归档外的符号链接与
  硬链接、设备节点与管道一律报错中止，避免一个 deb 写出归档之外的文件。
- deb 的 Depends 与 Recommends 只报告不映射为 Requires：Debian 与 RPM 的
  包名空间不同，猜一个近似的包名会让安装静默拉错依赖。

* Thu Nov 05 2026 Decheng Li <lidecheng@spharx.cn> - 0.0.4-47
- Fix the boot watch going silent on serial. It skipped the serial write
  whenever ttyS0 appeared in the active console list, but /dev/console
  goes to the console registered last on the command line, and the
  product command line is "console=ttyS0,115200 console=tty0": every
  userspace line, the stuck report included, was written to the local VT
  while the serial side stayed empty (run 41925092075 lost the whole
  report this way). The serial node is now always written first and the
  console only when it does not resolve to the same sink, each write
  bounded so a wedged console layer cannot hang the observer.
- Forward journald console output to the serial device in the acceptance
  image. The default sink is /dev/console, so the unit shutdown lines and
  the desktop session messages stopped at 3.9 seconds in that run, and
  nothing explained why the graphical target was never reached.
- Add an acceptance-only liveness heartbeat writing one line every thirty
  seconds straight to the serial device: uptime, pending jobs, the
  /dev/dri node count, and the states of graphical.target and lightdm.
  The report unit is ordered after graphical.target, so a boot that never
  reaches it produces no evidence at all; the heartbeat runs from
  timers.target and survives exactly that case.

* Wed Nov 04 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-46
- Ship a boot watch that reports where a boot stopped. The nine stages
  print as they run, so a machine that hangs after the last stage it
  reached shows a screen that looks finished: no failure line, no unit
  name, nothing to attach a report to. The watch is driven by a timer
  rather than pulled in by a target, because a target that is never
  reached cannot start the unit that would describe why.
- It judges progress by the queued job table, not by elapsed time: two
  identical reads forty seconds apart mean no unit advanced, while a
  slow boot still changes the table on every read and stays silent. A
  healthy boot prints nothing at all.
- The observer must not become a new failure. It always exits zero, so
  it never lands in the failed-unit list that the acceptance criteria
  count; it folds stderr into stdout, so none of its own lines reach
  the error bucket of the journal; and it writes to the console and the
  serial port both, since either one alone can be the channel that is
  cut.

* Wed Nov 04 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-45
- Ship the airy-bright command and its airybright package. The backlight
  entry existed in the source tree and passed its gate, but no spec
  installed it, so the installed image had no way to change brightness.
  The command refuses with a distinct exit code when the machine has no
  backlight node instead of reporting success.

* Wed Nov 04 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-44
- Add the firmware subcommand to airy-observe. A driver that loads without
  finding its blob leaves nothing behind on disk, and the expected file
  names live only in the module's own metadata, so the only common ground
  is this boot's kernel log. The command reads the expected names from
  modinfo, the actual ones from the log, and reports loaded, missing or
  unknown per file. Unknown is a separate verdict on purpose: a file with
  no log line proves nothing, and folding it into loaded would report a
  silent failure as a success.
- Keep the three known failure signatures as warnings of their own. They
  end with the module loaded, so the module list and sysfs both look
  healthy; only the log still carries the line. Deduplicating them needs
  the timestamp stripped first, since the same message repeats with a
  different uptime and would otherwise be counted twice.
* Tue Nov 03 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-43
- Add the base mount stage, the first of the nine boot stages. The stage
  reads /proc/self/mountinfo and reports whether the root is writable and
  whether /boot and the ESP are independently mounted, so a live image that
  silently wrote into a directory on the root instead of the ESP is visible
  at boot rather than after a reboot with no new boot entry.
- A read-only root is reported as a note, not a failure: rescue and recovery
  boots mount the root read-only on purpose and the machine still comes up.
  The consequences surface at the first stage that writes.
- The unit is ordered before the data partition unit so a mount failure can
  be attributed to the root or to the disk, not to both.
- Install the unit, the script, the preset entry and the boot-set entry, and
  pin the exact ExecStart in %%check. Also refresh the five ExecStart
  assertions that still expected the pre-runner form and therefore could
  never have matched after the runner migration.
* Tue Nov 03 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-42
- Route five boot-time units through one stage runner. The stage line used to
  be assembled by a per-tool script, so changing the verdict ladder or the key
  order meant editing several near-identical copies, and the copy that was
  missed printed a differently shaped line on that machine.
- The runner takes the stage name, the exit codes that mean "note" and the
  keys to lift from the tool's first line, so a unit file now states its own
  stage contract while wording, numbering and column width stay in ui.sh.
- Wire the data partition, runtime bandwidth, swap ceiling, power and desktop
  coexistence stages through it; the swap ceiling, power and coexistence units
  are timer-driven and now print once per boot instead of once a minute.
- Take the stage number from the table instead of the caller: a script that
  repeated "step N of M" could disagree with the table after a reorder.
* Tue Nov 03 2026 Decheng Li <lidecheng@spharx.cn> - 0.0.4-37
- Join the only continuous actuator this machine has to the guard. On 285H
  every cooling device is firmware-managed, so governors and EPP are the
  discrete knobs and intel_pstate max_perf_pct plus no_turbo are the only
  continuous ones; a thermal squeeze needs a continuous shrink, not another
  governor step.
- The four-rung ladder (50/70/90/100 percent, turbo off below 90) takes the
  worst of thermal margin, throttle growth and whole-machine load. Battery
  and weak-supply shift one rung down; an unknown supply does not, because
  treating "cannot read" as battery capped an idle 285H at 50 percent.
- Tightening lands at once, relaxing needs three consecutive relaxed rounds
  recorded in /run/airy-power/ceiling. The 285H run showed full load tighten
  100 to 90 within one cycle and recovery after exactly three rounds, with
  the firmware throttle count untouched the whole time.
* Tue Nov 03 2026 Decheng Li <lidecheng@spharx.cn> - 0.0.4-36
- Keep the restart policy from fighting the admission verdict. 75 is a
  decision, not a malfunction: restarting it five seconds later meets the
  same memory and only adds another start attempt inside the window that is
  already short of memory. 78 is the same kind of answer for missing assets.
- RestartPreventExitStatus=75 78 stops the unit at the verdict. OnFailure
  still records the event, so the refusal stays visible without a retry loop
  and the start limit is no longer what has to catch it.
* Tue Nov 03 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-35
- Put the admission verdict on the launch path. The check existed but nothing
  called it, so a service unit could still start an instance the machine could
  not hold and let the restart policy turn "does not fit" into "starts, thrashes,
  starts again". airy-model serve now derives the resident size from the same
  manifest read it uses for its arguments and asks the one admit implementation
  before exec.
- The size is the asset bytes plus a 2GiB engine floor, measured on 285H where
  a 27B single-slot instance held 18.5G resident against roughly 16.5G of
  weights. Concurrency above that is not guessed; the slice ceiling stays the
  backstop. A refusal exits 75 and prints need, free and short, which keeps it
  apart from the 78 used for missing assets.
- An unreadable meminfo passes with one recorded line instead of blocking: a
  machine that cannot read its own memory should not be left unable to start a
  model, and a real overshoot is still bounded by the swap ceiling.
* Tue Nov 03 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-34
- Refuse a new inference instance that does not fit instead of letting the
  machine run past its physical memory. The memory and swap ceilings only
  decide which instance dies first; on 285H three instances still added up to
  29.5G on a 30G machine with 11G swapped, and two of fifteen coexistence
  rounds went over the soft budget with 463,721 pages written out in the same
  window while no direct-reclaim counter moved.
- airy-rt-cap admit compares the requested size with MemAvailable minus the
  reserve, where the reserve is the physical total minus the agent-side
  ceiling read from the same slice units memcap uses. A request that does not
  fit exits 3 and reports its shortfall; nothing already running is evicted.
  Missing --need exits 2, an unreadable meminfo reports unknown.
* Tue Nov 03 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-33
- Stop reporting a never-provisioned data partition as a failure. mount.judge()
  folded "this system has no data partition at all" and "the data partition
  exists but its fstab row is gone" into one no-entry verdict. Only the second
  is a fault. 285H is an anaconda install from the 0.0.3 line: / plus /home,
  no /data row, no install-disk.json. Every boot therefore left a red
  airy-disk-mount, which dragged airymax-desktop-ready red with it and fired
  airy-incident@ noise over a machine that had nothing to fix.
- Split the verdict by the install-time disk record: the record is written by
  %%pre and copied by %%post --nochroot, both under set -eu, so its presence
  proves the system was provisioned with the 0.0.4 layout and the row must be
  there. Present and missing row stays no-entry (exit 3); absent gives the new
  unset verdict (exit 4), which the unit accepts via SuccessExitStatus=4 --
  the same stance airy-disk-health already takes with ConditionPathIsMountPoint.
- The gap stays visible instead of becoming a fault: mount unset prints that
  /data lands on the root filesystem, and airy-disk status still reports the
  install record as absent.
* Tue Nov 03 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-32
- Gate the failure handler on the payload it drives. Every OnFailure= in
  this package points at airy-incident@, which execs /usr/sbin/airyctl as
  the airy account. Neither exists in a 0.0.4 image: airyctl and the
  account belong to the agentrt payload, which is not part of this
  package yet. 285H showed the consequence: a data-disk mount failure
  started the handler, the handler failed with 217/USER, and boot
  readiness then counted two failed units instead of one. The template
  now carries ConditionPathExists=/usr/sbin/airyctl, so an absent
  payload is a skip rather than a second failure; the original unit
  stays visible in systemctl --failed. The unit contract test rejects
  removal of the condition.
* Tue Nov 03 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-31
- Cap an overcommitted slice instead of leaving it uncapped. The guard
  refused to write whenever current usage exceeded the target, which on
  285H is permanent: the declared ceiling is 32583151616 bytes while
  user.slice already carries 43597242368 bytes of memsw, fifteen of them
  swapped out. Swapped pages do not shrink under reclaim, so every round
  reported tight and the machine kept no ceiling at all exactly when it
  needed one, which is the state that ends in a whole-machine reclaim
  stall. apply now writes max(target, usage + 5% of the declared ceiling)
  and reports held. Three invariants keep a configuration step from
  becoming an incident: the written value is never below current usage,
  so no reclaim fires at apply time; the limit only tightens, never
  raises, so repeated rounds cannot grow the ceiling; and once usage
  falls below the target minus the headroom the next round writes the
  declared target, so held converges to applied. Inspect still reports
  tight because the limit is not at target, and both states exit 3 so no
  gate reads a partial landing as success.
* Tue Nov 03 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-30
- Re-apply the swap ceiling on a timer. The write itself succeeds, but
  systemd on cgroup v1 does not manage memory.memsw.limit_in_bytes and
  rewrites it to infinity on every daemon-reload; systemctl enable runs
  a reload internally, so the boot write survived only until the next
  enable, install or update. 285H measured both sides: applying the
  ceiling then running daemon-reload put the file back to
  9223372036854771712, while rewriting memory.limit_in_bytes by hand
  left the ceiling untouched, which pins the reset on systemd rather
  than the kernel. airy-rt-memcap.timer now rewrites it every 60s and
  also retries the slices the boot run had to skip because their usage
  already exceeded the target, which is exactly the state a machine
  reaches under a long local-model task. The service drops
  RemainAfterExit so the timer has an inactive moment to schedule from.
* Tue Nov 03 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-29
- Give the swap ceiling a unit of its own. It used to run from
  ExecStartPost of airy-rt-bandwidth.service, and ExecStartPost only runs
  when ExecStart succeeds: on 285H the bandwidth apply reported three of
  four slices and exited 3 because airymax-desktop.slice only exists once
  someone logs in, so the ceiling was skipped and memory.memsw
  .limit_in_bytes stayed at infinity while the unit merely said the
  budget was partially applied. The two are separate concerns with
  separate failure domains: the ceiling needs nothing but the slice
  directories, the budget needs the desktop slice. airy-rt-memcap.service
  now applies the ceiling on its own and is listed in boot-set, and both
  units declare SuccessExitStatus=3 because a partial result at boot is
  the normal outcome rather than a start failure -- the acceptance gate
  reads the exit code directly and never infers from unit state.
* Tue Nov 03 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-28
- Enable the boot units on the upgrade path, not only in the image. 0.0.4
  added the RT bandwidth, power and thermal, desktop coexistence, data
  disk and update units, but all of them are pinned disabled by the
  presets and only the kickstart post script ever enabled them, so a
  machine that upgraded instead of being reinstalled ran the release
  with the swap ceiling unwritten and no thermal policy: on 285H
  memory.memsw.limit_in_bytes stayed at infinity, and no journal line
  existed for airy-rt-bandwidth.service since its install, although
  systemctl reported MemorySwapMax=10% all along. The list of units to
  enable is now one file, /usr/lib/airymaxos/boot-set, shipped here and
  read by both consumers: the kickstart for the image and %%posttrans for
  a running system, which enables and starts each entry when systemd is
  up. Enablement is idempotent, a masked unit stays masked, --no-block
  keeps the transaction from waiting on a start, and a failure is left
  as a failed unit rather than rolled back so it can be attributed.
* Tue Nov 03 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-27
- Stop shipping a second airy-observe. release 25 installed a /usr/bin
  airy-observe for the hardware survey while the release package already
  owns that name for the identity and section report, so installing system
  25 next to release 0.0.4-4 failed on a file conflict that no single
  package upgrade could resolve. The survey is a subcommand of the one
  command, not a second command: this package now installs only the
  airymax_observe module with a __main__ entry, and airy-observe hardware
  dispatches to it. The check runs python3 -m airymax_observe --help in
  the build root so the module entry is exercised before install.
* Tue Nov 03 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-26
- Record whole-machine stalls from the one clock that keeps moving while
  everything is stopped: the periodic check expects to wake 60 seconds
  after the last pass but wakes 200 seconds after it, and the 110 seconds
  it overshot the 90 second budget by are a lower bound on the stall.
  CLOCK_BOOTTIME is used so a suspend counts the same as a freeze, the 30
  second slack covers the timer accuracy and the run itself, and the
  evidence lands in /run so a reboot clears it. Nothing is written to the
  machine in response: the stall is already over and any write at that
  moment is a second disturbance. This exists because the 285H stalls
  left no trace at all, not even a journal line, since every process able
  to write one was waiting too.
* Tue Nov 03 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-25
- Ship airy-observe and the airymax_observe package so one command answers
  what the machine actually has. The survey reads sysfs only: a class with
  no node is absent, a device state is copied verbatim (online, operstate,
  temp, status), and an rfkill switch left off is blocked. cpu, block and
  net are mandatory, every other class is optional so ARM and RISC-V boards
  do not fail the gate for lacking a TPM. The first run on 285H found that
  x86 has no /sys/class/cpu, that DRM connectors sit next to the card node,
  and that two rfkill entries can share the same type, so the CPU class
  reads devices/system/cpu/cpu*, only cardN counts as a GPU, and the node
  name is kept apart from the device label.
* Tue Nov 03 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-24
- Report the cooling devices instead of pretending to drive them. The four
  Fan objects on 285H are ACPI PNP0C0B devices whose firmware never
  implemented \_TZ.FNCL: a write of 1 to cur_state returns ENODEV, leaves
  an ACPI error in dmesg and makes the node unreadable afterwards, while
  the fans keep turning exactly as the EC wants. airy-power now lists every
  cooling device with its class, limit and current state, keeps unreadable
  ones visible, and never opens cur_state for writing; heat is shed through
  platform_profile, governor/EPP and idle depth, which are the interfaces
  the platform does implement. The name ordering helper also parses the
  trailing digits of a name rather than the tail after the last
  underscore, so thermal_zone2 precedes thermal_zone10.
* Tue Nov 03 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-23
- Align the memory ceilings to the page size. A field apply on the target
  machine wrote 29324840140 to memory.limit_in_bytes and read back
  29324836864, because the kernel rounds the limit down to a page
  boundary; the executor took that for a failed write and reported
  absent while the ceiling was in place. The target is now floored at
  conversion, so the declaration, the written value and the read-back
  agree, and each half of the memsw sum is floored before they are added.
* Tue Nov 03 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-22
- Enforce the memsw ceiling that systemd leaves unwritten. On the hybrid
  hierarchy a transient service reports MemorySwapMax=314572800 through
  systemctl show while memory.memsw.limit_in_bytes stays infinity, so the
  declarations from 0.0.4-21 bounded nothing on the swap side. The RT
  package now reads those same declarations, converts the percentages
  against MemTotal and writes the memsw limit directly, reading it back
  because cgroupfs clamps silently. airy-rt-bandwidth.service runs it as
  an ExecStartPost so both ceilings exist before a login session can
  allocate, and a target below the current charge is refused instead of
  being turned into an OOM event on a running model.
* Tue Nov 03 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-21
- Bound the swap side of both memory ceilings. A hard MemoryMax alone does
  not reject the pages above it; they are swapped out, and on 285H the
  session scope was charged 13.8G of a 16G swap while the machine spent
  its time between eviction and refault. memsw accounting is available on
  the 6.6 target kernel (memory.memsw.limit_in_bytes is writable and the
  per-group swap counter is non-zero), so MemorySwapMax states the
  page-out ceiling: 10% on airymax-agent.slice and 15% in the session
  pool, putting memory plus swap at one physical memory and keeping the
  resident share at 90% and 85% respectively.
* Tue Nov 03 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-20
- Bound the session pool with a user.slice drop-in: AirymaxRT execs its
  local model runtime from a login session, so the airymax-agent.slice
  ceiling never applied to the three instances that reached 29.5G of 30G
  physical memory. user.slice is the common parent of every session scope,
  so a hard 85% MemoryMax there covers any spawn path and keeps 15% for
  the kernel, system.slice and writeback. Only MemoryMax is declared, for
  the same cgroup v1 hybrid reason as the agent slice.
* Tue Nov 03 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-19
- Bound model and agent workloads in airymax-agent.slice: on 285H three
  inference instances reached 29.5G of 30G physical memory and pushed the
  whole machine into direct reclaim, stalling desktop and SSH. MemoryMax
  at 90% keeps one tenth of RAM for the kernel and the interactive path,
  so oversubscription fails the workload instead of the machine; the
  percentage scales with the host. MemoryHigh and MemorySwapMax are
  deliberately absent: the target image runs the hybrid cgroup v1
  hierarchy where systemd does not write soft limits and memsw accounting
  needs swapaccount=1, so those directives would only look enforced
* Tue Nov 03 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-18
- Fall back to per-core load average when PSI is unavailable: the 285H
  kernel has no PSI, so the coexistence policy sat at the baseline weight
  on the only machine we can validate. Use a separate threshold for the
  fallback because load average counts uninterruptible sleep, and report
  which signal produced the verdict
* Tue Nov 03 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-17
- Cap cpuidle depth against the real-time budget: on AC below the hot
  zone, disable idle states whose exit latency exceeds 1000us, and
  restore the firmware default on battery or when the package is already
  hot. The 285H measured 1048us on C3_ACPI, which alone pushed wakeup
  latency past the soft real-time limit
* Tue Nov 03 2026 Decheng Li <lidecheng@spharx.cn> - 0.0.4-16
- Trigger the load notice from the same strain verdict the profile uses,
  so a machine that is only swapping still gets one broadcast instead of
  raising the energy preference in silence
* Tue Nov 03 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-15
- Copy airy-rt-lat.c into the build tree before compiling, so
  find-debuginfo can attribute the object back to a source file and
  openEuler's debugsource subpackage is not left with an empty file
  list, which failed the install phase on the 285H build host
* Tue Nov 03 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-14
- Fold whole-machine load into the power policy: PSI some avg10 when
  available, loadavg and meminfo otherwise, with swap usage scored on
  its own because the 285H stalled with 14G still available
- Keep the AC profile at balanced instead of low-power while load is
  high and raise the energy preference to balance_performance, so the
  run queue drains instead of growing under a long local model task
- Broadcast one warning when reclaim pressure turns hot, and reset it
  after the pressure falls so a later episode is not muted
- Share the one-shot notice path between the low battery duty and the
  pressure warning instead of keeping two copies of the same logic
* Tue Nov 03 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-13
- Ship airy-rt-lat, a FIFO periodic wake-up latency probe, so an
  installed machine produces the real-time baseline without rt-tests
- The acceptance gate depended on cyclictest, which neither the mirror
  nor the image carries, so the baseline could not be produced at all
- Refuse to print numbers when SCHED_FIFO cannot be acquired: an
  unprivileged run measures scheduler unfairness, not RT capability
- The package now builds one binary, so it is architecture specific
* Tue Nov 03 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-12
- Ship the airy-rt-coexist unit pair and the coexist subcommand so the
  desktop slice weight follows the CPU pressure instead of a fixed value
- The RT budget constrains SCHED_FIFO only; desktop stalls under an agent
  load come from the CFS side, which no existing unit observed
- Write the weight as a runtime property and keep the static slice at the
  baseline, so a boot without the timer reflects the declared policy
* Mon Nov 02 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-11
- Broadcast a warning at 10% charge and request a controlled poweroff at
  5%, so a machine that cannot be recharged shuts down cleanly instead of
  losing power with no shutdown record
- Restrict the action to battery and weak-adapter sources, and skip it
  when the charge cannot be read, so charging and unknown machines are
  never interrupted
- Record the action level under /run to broadcast once per level, and
  keep it out of the read-only status path so verification never shuts a
  machine down
* Mon Nov 02 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-10
- Add the real-time capability matrix to airy-rt-cap: probe eight
  conditions (PREEMPT_RT, RT budget, cgroup accounting, SCHED_DEADLINE,
  threaded IRQs, CPU isolation, cpufreq governor, clocksource) and grade
  the machine as ready, soft or none
- Distinguish "not supported" from "not readable" for every probe, so a
  denied or missing node is never reported as a kernel without support
- Reuse the RT bandwidth cgroup detection in the matrix instead of a
  second layout check, keeping one verdict for one machine
* Mon Nov 02 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-9
- Report tracefs nodes as denied instead of raising when the probe runs
  without root: the event directories are 0700 and stat throws EACCES,
  which used to abort status with a traceback
- Advise sudo when any event is denied, so the reader does not conclude
  that the kernel lacks the tracepoints and go looking for another one
- Fold the three-way directory check into one helper shared by event
  discovery, tracefs selection and the sampling window
* Mon Nov 02 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-8
- Treat an adapter that is online while the battery still discharges as
  a weak source and fall to the cool profile, so a load above the
  adapter's capacity no longer drains the battery to a brownout
- Pace the guard by the throttle counter's growth rate: 285H reported
  48 C next to tens of thousands of throttles, and temperature alone
  cannot see the power limit that causes them
- Give the oneshot a preserved runtime directory: the guard's sample
  lives in /run and ProtectSystem=strict denies every other write path
* Mon Nov 02 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-7
- Ship airy-probe and the airymax_probe package so acceptance reads the
  ten agent tracepoints, the two injection channels and the three
  static counters through one implementation
- The ten tracepoints shipped in 0.0.3 had no reader; every check was
  an ad hoc tracefs read and no run left a recomputable verdict
- The probe only reads or attempts an empty write, and reports the
  errno for each channel, so the deferred injection interface is
  recorded as evidence instead of being guessed at
* Mon Nov 02 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-6
- Ship airy-power, the airymax_power package, airy-power.service and
  airy-power.timer so the platform profile, CPU governor and energy
  preference follow the power source and the thermal headroom
- The 285H stopped with firmware defaults of performance everywhere and
  a thermal zone whose critical trip sits at 80 C; without this unit
  the machine throttles thousands of times in under an hour
- The timer re-evaluates every minute, so a change of power source or a
  rising zone is corrected without waiting for the next boot
* Mon Nov 02 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-5
- Ship airy-rt-cap, the airymax_rt package and airy-rt-bandwidth.service
  so the RT budget is applied before rtkit-daemon starts; the desktop
  release package carried a shell copy of the same policy, which the
  boot unit could not report on
* Mon Nov 02 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-4
- Ship airy-disk-mount.service and the airy-disk-health pair so an
  installed system restores /data before agentrt.target starts and
  reports capacity or read-only faults instead of failing silently
- Pin both to disabled: whether a data partition exists, and when
  capacity alerts are wanted, is an install-time decision; the
  kickstart enables them on the boot list
* Mon Nov 02 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-3
- Ship airy-model, the airyllm runtime package and airy-llm.service,
  so the local inference endpoint exists on installed systems; the
  unit was pinned to disabled by the preset yet no package delivered
  it, leaving the service unstartable after imaging
- The command line carries the offline asset channel, the status and
  verify queries with the 0/10/1 exit contract, and the serve path
* Mon Nov 02 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-2
- Ship airy-update with the airyupdate package and the daily check
  timer, so upgrades and imaging share one identity implementation
- Deliver both Python packages as whole-directory archives: per-file
  sources collide on the shared _sourcedir because the modules have
  the same names
* Mon Nov 02 2026 Liren Wang <wangliren@spharx.cn> - 0.0.4-1
- Product version bump to 0.0.4; package content unchanged in this
  commit, 0.0.4 work items land on top of it
* Mon Nov 02 2026 Liren Wang <wangliren@spharx.cn> - 0.0.3-3
- Ship airy-disk and the airydisk Python package so the installer and
  the running system judge disk layout with one implementation
- Install sources by number instead of glob: sibling packages stage
  their own .sh and .service files into the shared _sourcedir
* Wed Oct 21 2026 Liren Wang <wangliren@spharx.cn> - 0.0.3-2
- Ship 99-airymax-default-disable.preset to restore the default-off
  policy lost when airymaxos-release obsoletes openEuler-release
* Sat Oct 17 2026 Liren Wang <wangliren@spharx.cn> - 0.0.3-1
- Initial system orchestration package for AirymaxOS 0.0.3
- Pin agentrt units to disabled via systemd preset
