#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later OR Apache-2.0
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# closure.sh — 安装闭包收割（被 build-desktop.sh source）
#
# 安装期的 anaconda 与构建期的 dnf 必须解出同一个事务，否则 ISO 内的
# 离线仓库会在装机现场缺包，退回公网下载而在弱网或镜像抖动时失败。
# 本库用 kickstart 声明的仓库表与包清单在构建容器内跑一次真实解析，
# 把事务中的全部 RPM 收进载荷，使安装只读 file:// 仓库。
#
# 包规格来自 tools/ks_spec.py（SSoT）。配方以 %packages --nocore 关闭
# anaconda 隐式追加的 @core，基础用户空间改由 airymax-core 组显式声明，
# 因此两端求解条件一致。安装器在引导阶段又自行追加引导包
# （pyanaconda/modules/storage/bootloader/grub2.py 与 efi.py），这些包
# 不在包清单里，却必须能从载荷解析。安装器 GRUB2.packages 请求的是虚拟
# 名 grub2，上游由 grub2-pc 这类架构相关包提供；EFI 包同样按架构区分，
# 而 kickstart 无法表达架构条件，故在此按架构补齐。排除项同样照搬配方。
#
# 请求名未必是真实包名：openEuler 的 shim 提供 shim-x64，dnf 求解时已经把
# 请求换成它。载荷核对因此按「文件名或包内 Provides」判定（cl_miss）；
# 逐字比对文件名会把已满足的请求判成缺包（run 41792595223：事务里 shim
# 已就位，构建却报「缺少引导包 shim-x64」）。
#
# 配方里的 @^环境 只对 anaconda 成立，dnf 命令行会把 ^ 当组名的一部分。
# 因此收割前按 comps 的 environment/grouplist 展开为 @组（ks_spec.py
# pkgs --comps），与环境安装读同一份定义。
#
# 收割要从公网拉取约 2.5 GB RPM，而镜像的并发限速会让单连接速率跌破
# 最低速率、HTTP/2 流的瞬时错误也会中止单个文件。因此求解限定并行度
# （并发越高越容易触发限速）、放宽最低速率与超时，并在事务级重试：
# dnf 会跳过 --downloaddir 里已完成的包，重试只补拉残缺部分，把链路
# 抖动从「整份镜像失败」降为「多花一轮时间」。
#
# 仓库地址来自配方，配方只能写一个源（anaconda 的 repo 行不接多值）。
# 构建环境另给一组同源的镜像根：默认取自 repo/mirrors.list（与装机镜像、
# 介质下载共用同一份声明），CLOSURE_MIRRORS 以空格分隔可覆盖，首项就是
# 配方里那个源的根。
#
# 镜像根之间是「换一个快照重试」的关系，不是同一个仓库的多个备用地址。
# 把两台主机的元数据挂在同一个 repo 段下当 failover，dnf 会各取一部分包，
# 解出的 NEVRA 组合没有任何一台主机保证过；于是同一份源码每次构建可能
# 解出不同的包集合，rpm 事务的拓扑序随之漂移，装机现场表现为依赖看似
# 齐全却事务失败（run 40896202774：coreutils 未进事务，glibc/bash 被压到
# 末尾，sound-theme-freedesktop 的 %post 报错后判死）。
#
# 因此每次求解只用单一镜像根：命中配方根的 baseurl 按同一相对路径改写到
# 该根，未命中前缀的地址（离线 file:// 与第三方仓库）原样保留，不做猜测；
# 某个根上的求解失败，整段事务换下一个根重来，上一个根已下的包一并丢弃，
# 避免两个快照的 NEVRA 混进同一份载荷。实际使用的根写入工作目录，使
# 「这份载荷来自哪个快照」事后可查。换根不只在失败时发生：镜像站限速而
# 传输仍在推进时，静默判据永远不会触发，因此另设收尾时间上限，按剩余量与
# 实测吞吐估计无法在时限内完成时同样换根（CLOSURE_ETA，见 cl_watch）。
#
# 先试哪个根不再取决于镜像表的书写顺序：求解前用 tools/mirror_probe.py 对
# 每个根做一次定长抽样，按实测吞吐降序排列（cl_probe）。行序是人工维护的，
# 与此刻哪台主机快无关，按行序尝试等于把最慢的根放在第一位，而每一根都要
# 花掉数分钟才轮到下一根（run 41039410608 三根共耗 15 分钟，日志里没有一行
# 数字）。探测是优化而非前提：取不到样本时保持原序继续，CLOSURE_PROBE=0 可
# 整体关闭；且只排序、不删减——候选集合恒等于镜像表，否则「慢」会被静默改写
# 成「没有备用」（run 41616948930：探测只留下对 EPOL/update 返回 567 的那一
# 根，其余五根本可接替）。
#
# 跨轮复用走缓存池（CLOSURE_POOL 指向的目录）：池内 RPM 由本地仓库以
# cost=1 参与同一次求解，远端只补差异；未完成的轮次也会把已校验的包留进
# 池里。于是「链路慢」只决定第一轮要多久，不决定每一轮都从零再走一遍。
#
# 池只解决「重复下载」，不解决「跨境链路根本来不及」：镜像站对托管运行商
# 的地址限速到 10–20 KiB/s 时，2.5 GB 闭包要三十小时以上，而组装步的预算
# 是 180 分钟（run 41039410608：三个根各 300 秒后被窗口速率判据逐个放弃，
# dnf 连 everything 的元数据都没取完）。因此求解结果可以钉成清单：一次
# 成功的收割按 sha256 与 NEVRA 逐包写入 CLOSURE_LOCK，此后只要池与清单
# 逐项吻合，求解就完全离线重放——reposdir 里只有池这一个 file:// 仓库，
# 不取任何远端元数据。
#
# 离线重放不按组求解，而按清单里的 NEVRA 逐个点名：组解析要读各仓库的
# comps，离线时远端 comps 并不存在；NEVRA 集合本身就是上一次成功事务的
# 结果，逐个点名还能关掉弱依赖补全，使重放的事务与钉住的那一次一致。
#
# 清单由 CLOSURE_LOCK_WRITE=1 在成功收割后写出。它有两个落点：源码树里
# 人工 review 过的那一份（构建端只读），以及 CI 池目录里由上一轮写出、
# 随缓存保存的那一份。池与清单不一致时（新增依赖、换了快照），或清单
# 满足池却覆盖不了当前配方的装机请求（如验收补贴新增的包）时，自动回落
# 到在线求解，不带病产出镜像。清单描述的是整轮事务，自建包也在其中；它们的
# 字节只来自当轮载荷，池不缓存（cl_pool_init 与 pc_absorb），重放时按
# CL_OWN 分流核对。
#
# 拉取全程必须可见：2.5 GB 的传输一旦只写进日志文件，外部看到的就是
# 数十分钟静默，无法区分「在慢慢下」与「已经挂死」（run 40839355885 与
# 40850633573 都在这一段沉默 80 分钟后被人工取消）。因此求解期间按
# CLOSURE_BEAT 秒打印一行落盘进度，父进程据此判断这一段是否仍在推进。
#
# 失败必须能落到具体一行：确定性故障（非 root 跑 dnf --installroot、本地
# 仓库缺 repodata）在数秒内退出且零下载，重试同一根只会复现同一行 Error。
# 这类失败不再计入事务级重试，直接把日志里的 Error 行抬到控制台并换根
# （cl_fatal）。收割端的进门前置判定（需 root）在 ci/gates/closure-pool.sh。
#
# 调用约定：
#   closure_fetch KS ARCH PKGDIR WORK LOG
#                    新增包数写入 CL_NEW；收割到的文件名追加到调用方的
#                    NAMES 数组（与 collect_rpms 共用同一份载荷清单）；
#                    实际求解成功的镜像根留在 WORK/mirror-root.txt。
#   closure_specs    从配方填充 CL_SPECS/CL_EXCL，供测试单独调用。
#   closure_lock     清单文件路径（CLOSURE_LOCK），空串表示不重放也不写。
#   CLOSURE_SKIP     空格分隔的包 glob，只在在线求解时生效：命中 glob 的
#                    规格先从安装参数里摘掉，再作为 dnf --exclude 参与求解。
#                    没有自建 RPM 的收割机上，配方点名的 airymaxos-* 远端
#                    并不存在，光给 --exclude 不够（exclude 过滤可选项，对
#                    点名要装的包仍报 Unable to find a match）。排除项下的
#                    包不在事务里，因此非空时禁止写闭包清单。离线重放按清单
#                    NEVRA 点名、审计只看事务内文件，两者都不受排除项影响。
#
# 退出码：0 表示事务内全部 RPM 已落盘并通过审计；非 0 时调用方据此
# 判定构建失败，不得带病产出镜像。
#
# 依赖：dnf、python3；PKGDIR 须已由调用方 createrepo_c 索引，否则
# 本地包与 comps 分组无法参与求解。
# ===========================================================================

CL_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)"
readonly CL_ROOT
readonly CL_SPEC="${CL_ROOT}/tools/ks_spec.py"
readonly CL_COMPS="${CL_ROOT}/comps/airymaxos-comps.xml"
readonly CL_FW="${CL_ROOT}/firmware"
readonly CL_VER="${CLOSURE_VER:-24.03}"
readonly CL_TRY="${CLOSURE_TRY:-3}"
readonly CL_WAIT="${CLOSURE_WAIT:-10}"
readonly CL_BEAT="${CLOSURE_BEAT:-30}"
readonly CL_STALL="${CLOSURE_STALL:-600}"
readonly CL_FAST="${CLOSURE_FAST:-60}"
readonly CL_FLOOR="${CLOSURE_FLOOR:-524288}"
# 收尾时间上限与尾段阈值：剩余量不超过 CL_TAIL 时不再按速率换根，否则
# 按「剩余 ÷ 观测速率」估计，超过 CL_ETA 秒才判慢（见 cl_slow）。
readonly CL_ETA="${CLOSURE_ETA:-2700}"
readonly CL_TAIL="${CLOSURE_TAIL:-536870912}"
readonly CL_WARM="${CLOSURE_WARMUP:-180}"
readonly CL_SAMPLE="${CLOSURE_SAMPLE:-120}"
readonly CL_POOL="${CLOSURE_POOL:-}"
# 非 readonly：调用方在解析完选项后赋值（--closure-lock），而本库在解析
# 之前就被 source 了。
CL_LOCK="${CLOSURE_LOCK:-}"
readonly CL_LOCK_W="${CLOSURE_LOCK_WRITE:-0}"
readonly CL_MIRROR_LIST="${CL_ROOT}/repo/mirrors.list"
readonly CL_PROBE="${CLOSURE_PROBE:-1}"
readonly CL_PROBE_TOOL="${CLOSURE_PROBE_TOOL:-${CL_ROOT}/tools/mirror_probe.py}"
readonly CL_PTIME="${CLOSURE_PROBE_TIME:-8}"
# 包内 Provides 只能从包头读；查询器可注入，测试不必在宿主装 rpm。
readonly CL_RPM="${CLOSURE_RPM:-rpm}"
# 本仓自建包的名字空间。池只缓存上游字节，这些名字既不回填进池，也不让
# 池里可能残留的旧构建参与求解（见 cl_pool_init 与 pc_absorb）。
readonly CL_OWN="${CLOSURE_OWN:-airymaxos-*}"
readonly -a CL_DNF_OPTS=(
    --setopt=strict=1
    --setopt=max_parallel_downloads=4
    --setopt=timeout=60
    --setopt=minrate=200
    --setopt=retries=10
)

# 候选池的校验、回填与漂移判定收敛在 payload_cache.sh：这套判据同时被
# 本库的离线重放与在线求解两条路径使用，写在两处必然漂移。
. "${CL_ROOT}/scripts/lib/payload_cache.sh"

CL_SPECS=()
CL_NEEDS=()
CL_EXCL=()
CL_EXCLS=()
CL_EXCL_ARG=""
CL_ARGS=()
CL_XOPTS=()
CL_BOOT=()
CL_HAVE=()
CL_NEW=0
CL_MIRRORS=()
CL_ROOTS=()
CL_HTTP_ROOTS=()
CL_CANON=""
# 重放未命中时留下断在哪个阶段。回落的代价是全流程再求一次解，而这段
# 静默正是此前「池齐了却仍走公网」无从归因的原因；调用方把它拼进一行
# 结论，日志里就能直接看到是清单没配、池对不上，还是求解本身失败。
CL_STAGE=""
CL_STALLED=0
CL_SLOW=0

# 镜像根表：每行一个根，# 起注释，空行跳过，行序即尝试顺序。
cl_mirrors()
{
    local line
    while IFS= read -r line || [ -n "$line" ]; do
        line="${line%%#*}"
        line="${line//[[:space:]]/}"
        if [ -n "$line" ]; then
            CL_MIRRORS+=("$line")
        fi
    done <"$1"
    return 0
}

cl_init_mirrors()
{
    if [ -n "${CLOSURE_MIRRORS:-}" ]; then
        # shellcheck disable=SC2206  # 镜像根不含空格，按空白切分即为预期语义
        CL_MIRRORS=(${CLOSURE_MIRRORS})
    elif [ -f "$CL_MIRROR_LIST" ]; then
        cl_mirrors "$CL_MIRROR_LIST"
    fi
}

# 把配方里的源改写到指定镜像根：只有命中基准前缀的地址才换根，其余
# （离线 file:// 与第三方仓库）原样返回。空根表示不做改写。
#
# 基准不是镜像表的首项：探测会重排 CL_MIRRORS，把「当前排第一的根」当
# 前缀会让重排后的改写全部落空、地址退回原址，探测等于白做。基准由
# cl_canon 从配方自身求出（见下）。
cl_base()
{
    local base="$1" root="$2"
    if [ -z "$root" ] || [ -z "$CL_CANON" ]; then
        printf '%s' "$base"
        return 0
    fi
    case "$base" in
    "${CL_CANON}"/*) printf '%s/%s' "$root" "${base#"${CL_CANON}"/}" ;;
    *) printf '%s' "$base" ;;
    esac
}

# 改写基准 = 配方第一条非 file:// 源所落在的那个镜像根。它只取决于配方
# 与镜像表的成员关系，与行序无关，因此探测怎么重排都不影响改写结果；
# 一条也命中不了（第三方根、纯离线配方）时留空，表示不改写。
cl_mirror_of()
{
    local base="$1" root

    for root in "${CL_MIRRORS[@]}"; do
        case "$base" in
        "${root}"/*) printf '%s' "$root"; return 0 ;;
        esac
    done
    return 1
}

cl_canon()
{
    local name base cost
    CL_CANON=""
    while IFS=$'\t' read -r name base cost; do
        case "$base" in
        file://*|"") continue ;;
        esac
        CL_CANON="$(cl_mirror_of "$base")"
        return 0
    done < <(python3 "$CL_SPEC" repos --skip-file "$1")
    return 0
}

# 待尝试的快照序列。镜像表缺失时退化为只用配方里那一个源——宁可比预期
# 慢，也不猜地址；空串在这里代表「不改写」。
cl_roots()
{
    CL_ROOTS=("${CL_MIRRORS[@]}")
    [ "${#CL_ROOTS[@]}" -gt 0 ] || CL_ROOTS=("")
}

# 值得测速的根：只有 http(s) 才有链路可量，file:// 与空串没有意义；少于
# 两根时排序没有意义，直接判「不必探测」。
cl_http_roots()
{
    local root
    CL_HTTP_ROOTS=()
    for root in "${CL_MIRRORS[@]}"; do
        case "$root" in
        http://*|https://*) CL_HTTP_ROOTS+=("$root") ;;
        esac
    done
    [ "${#CL_HTTP_ROOTS[@]}" -gt 1 ]
}

# 取样前提：开关打开、多根候选、工具在位、至少两个 http(s) 根。
cl_probe_on()
{
    [ "$CL_PROBE" = "1" ] || return 1
    [ "${#CL_MIRRORS[@]}" -gt 1 ] || return 1
    [ -f "$CL_PROBE_TOOL" ] || return 1
    cl_http_roots
}

cl_probe_out()
{
    python3 "$CL_PROBE_TOOL" --timeout "$CL_PTIME" \
        --floor "$(( CL_FLOOR / 1024 ))" "${CL_HTTP_ROOTS[@]}"
}

# 按实测吞吐重排镜像根。行序是人工维护的，与此刻哪台主机快无关；按行序
# 尝试等于把最慢的根放在第一位，而每一根都要花掉数分钟才轮到下一根
# （run 41039410608：三根共耗 15 分钟，日志里没有一行数字说明谁快谁慢）。
# 探测是排序，不是前提：工具缺失、python3 不可用或一个样本都取不到时
# 保持原序继续，CLOSURE_PROBE=0 可整体关闭。测速表直接进构建日志。
cl_probe()
{
    local out
    cl_probe_on || return 0
    # 探测只排序不删减；退出码 3 只声明「没有根达标」，排序结果照样可用。
    out="$(cl_probe_out)" || :
    [ -n "$out" ] || return 0
    # shellcheck disable=SC2206  # 每行一个根，不含空格
    CL_MIRRORS=(${out})
    return 0
}

cl_repos()
{
    local ks="$1" cfg="$2" root="$3" name base cost
    : >"$cfg"
    while IFS=$'\t' read -r name base cost; do
        {
            printf '[%s]\n' "$name"
            printf 'name=%s\n' "$name"
            printf 'baseurl=%s\n' "$(cl_base "$base" "$root")"
            printf 'cost=%s\n' "$cost"
            printf 'enabled=1\n'
            printf 'gpgcheck=0\n'
            printf 'metadata_expire=0\n'
        } >>"$cfg"
    done < <(python3 "$CL_SPEC" repos --skip-file "$ks")
    [ -s "$cfg" ]
}

closure_specs()
{
    local kind spec
    CL_SPECS=()
    CL_EXCL=()
    while IFS=$'\t' read -r kind spec; do
        case "$kind" in
        install) CL_SPECS+=("$spec") ;;
        exclude) CL_EXCL+=("$spec") ;;
        esac
    done < <(python3 "$CL_SPEC" pkgs --comps "$CL_COMPS" "$1")
    [ "${#CL_SPECS[@]}" -gt 0 ]
}

# closure_needs KS —— 装机请求展开成真实包名（组内默认成员 + 显式包）。
# 离线重放只按清单 NEVRA 点名，清单是否满足当前配方的请求必须单独核对；
# 验收补贴把 strace 加进 %packages 后，旧清单仍能通过「池与清单吻合」
# 校验，却装不出 strace，直到装配段的 resolve 才失败。
closure_needs()
{
    CL_NEEDS=()
    mapfile -t CL_NEEDS < <(python3 "$CL_SPEC" needs --comps "$CL_COMPS" "$1")
    [ "${#CL_NEEDS[@]}" -gt 0 ]
}

# cl_boot ARCH —— 引导链的二进制包名。装机阶段 anaconda 通过 GRUB2.packages
# 隐式请求这组包，载荷里没有就停在交互确认上。只登记能在上游确认到包名的
# 架构；其它架构在此显式失败，而不是猜一个名字让求解静默少包。
cl_boot()
{
    case "$1" in
    x86_64) CL_BOOT=(grub2-pc grub2-efi-x64 shim-x64 efibootmgr) ;;
    aarch64) CL_BOOT=(grub2-efi-aa64 shim-aa64 efibootmgr) ;;
    *)
        printf 'closure: 未定义引导包架构 %s\n' "$1" >&2
        return 1
        ;;
    esac
}

# cl_scope MANIFEST —— 列出固件作用域里的包名（每行一个，去重）。
#
# 作用域 = 清单第一列的固件提供包 + 内核 ABI 绑定的 airymaxos-firmware。
# 这些包必须逐个点名进入事务：只靠依赖闭包时，配方的一条 --exclude 或播种
# 模式的跳过项就能让它们静默缺席，而求解退出码仍是 0——装机现场表现为
# 「驱动在、固件不在」，能开机、只有无线不工作，事后极难归因。清单是唯一
# 事实源，作用域从它派生，不另设名单。
cl_scope()
{
    local m="$1"
    [ -f "$m" ] || return 1
    {
        printf '%s\n' airymaxos-firmware
        awk '!/^#/ && NF >= 3 { print $1 }' "$m"
    } | sort -u
}

# cl_skip SPEC —— 该规格是否命中播种模式的跳过项（CLOSURE_SKIP，空格分隔）。
cl_skip()
{
    local spec="$1" glob
    # shellcheck disable=SC2086  # 跳过项按空白切分，glob 由 case 展开
    for glob in ${CLOSURE_SKIP:-}; do
        case "$spec" in
        $glob) return 0 ;;
        esac
    done
    return 1
}

# cl_keep_specs —— 包规格表摘掉跳过项后进 CL_ARGS。
#
# 排除项之下的包不在事务里。显式点名的规格光靠 --exclude 不够：dnf 的
# exclude 过滤的是可选项，对点名要装的包仍报「Unable to find a match」，
# 正是播种机首次收割的失败行。因此先用 glob 把规格摘掉，再让排除项参与
# 求解，防止依赖把同一批包拉回来。
cl_keep_specs()
{
    local spec

    CL_ARGS=()
    for spec in "${CL_SPECS[@]}" "${CL_BOOT[@]}"; do
        cl_skip "$spec" && continue
        CL_ARGS+=("$spec")
    done
}

# cl_excl —— 排除项汇总：结果进 CL_EXCLS（供固件作用域核验）与
# CL_EXCL_ARG（合并后的单条 --exclude 参数，空表示无）。
cl_excl_specs()
{
    local spec

    for spec in "${CL_EXCL[@]}"; do
        # 配方的 release 排除项是为了避免与自建的 airymaxos-release 争用
        # system-release；播种模式下自建包整体缺席，这条排除反而让 setup
        # 的依赖无解（B50 实测：openEuler-release 被 exclude 过滤掉）。
        # kernel 与 kylin-ai 的排除只收缩事务，不会使依赖无解，两种模式都留。
        if [ -n "${CLOSURE_SKIP:-}" ]; then
            case "$spec" in
            *release*) continue ;;
            esac
        fi
        printf '%s\n' "$spec"
    done
}

cl_excl()
{
    local glob list
    local -a excl=()

    mapfile -t excl < <(cl_excl_specs)
    # 排除项合并成一条 --exclude：dnf 对多次出现的 --exclude 只认最后一条，
    # 分开发会把配方自带的排除项丢掉。
    # shellcheck disable=SC2086  # 跳过项按空白切分
    for glob in ${CLOSURE_SKIP:-}; do
        excl+=("$glob")
    done
    CL_EXCLS=("${excl[@]}")
    CL_EXCL_ARG=""
    list="$(IFS=,; printf '%s' "${excl[*]}")"
    if [ -n "$list" ]; then
        CL_EXCL_ARG="--exclude=${list}"
    fi
}

# cl_veto SCOPE —— 作用域包是否被排除项裁掉；被裁即契约违约，返回 1。
cl_veto()
{
    local scope="$1" glob

    for glob in "${CL_EXCLS[@]}"; do
        case "$scope" in
        $glob)
            printf 'closure: 固件作用域包 %s 被排除项 %s 裁掉\n' \
                "$scope" "$glob" >&2
            return 1
            ;;
        esac
    done
    return 0
}

# cl_have SPEC —— 规格是否已在 CL_ARGS 里（按词精确匹配）。
cl_have()
{
    case " ${CL_ARGS[*]} " in
    *" $1 "*) return 0 ;;
    esac
    return 1
}

# cl_scope_add —— 固件作用域补齐（FW-02）。播种模式下自建包尚未产出，点名
# 会直接无解，故跳过项仍然生效；产品模式下则相反——作用域包必须留在事务
# 里，被排除项命中按契约违约处理，不静默放行。
cl_scope_one()
{
    local scope="$1"

    cl_skip "$scope" && return 0
    cl_veto "$scope" || return 1
    cl_have "$scope" || CL_ARGS+=("$scope")
}

cl_scope_add()
{
    local scope
    local -a scope_pkgs=()

    mapfile -t scope_pkgs < <(cl_scope "${CL_FW}/fw-manifest.txt")
    if [ "${#scope_pkgs[@]}" -eq 0 ]; then
        printf 'closure: 读不到固件清单 %s\n' "${CL_FW}/fw-manifest.txt" >&2
        return 1
    fi
    for scope in "${scope_pkgs[@]}"; do
        cl_scope_one "$scope" || return 1
    done
}

cl_args()
{
    # 引导链按架构点名（GRUB2.packages）：comps 刻意不列 grub2/shim 的二进制
    # 包名——它们在 x86_64 与 aarch64 上不同名，写进组里必然有一侧落空。
    # 但 anaconda 只在装机阶段隐式请求这几个包，不在任何 %packages 里；载荷
    # 事务不含它们时，装机现场停在「缺少软件包 shim-x64、grub2-efi-x64」的
    # 交互确认上，无人值守安装就此挂住，而 ISO 构建本身全绿。
    cl_boot "$1" || return 1
    cl_keep_specs
    cl_excl
    if [ -n "${CL_EXCL_ARG}" ]; then
        CL_ARGS+=("${CL_EXCL_ARG}")
    fi
    cl_scope_add
}

cl_arch()
{
    local host
    host="$(uname -m)"
    [ "$1" = "$host" ] && return 0
    printf 'closure: 收割需本机架构 %s，宿主为 %s\n' "$1" "$host" >&2
    return 1
}

# cl_run WORK ARCH PKG LOG [BG] —— 执行一次 dnf 事务。BG=1 表示调用者以 &
# 后台启动：此时必须让本函数 exec 成 dnf，使 $! 就是 dnf 本身。留在子
# shell 里跑 dnf 时 cl_kill 只终止子 shell，dnf 成为孤儿继续持 installroot
# 锁，后续根全部排在同一把锁上（run 45032498149：换根后 7 个根依次 0 字节
# 被下限判掉），且终止后仍向已删除的下载目录写入，把上一轮的字节约混进
# 下一轮快照。前台调用（离线重放）不能用 exec：那会把整个构建进程换掉。
cl_run()
{
    local work="$1" arch="$2" pkg="$3" log="$4" bg="${5:-0}"
    local -a cmd=(dnf -y install --downloadonly --downloaddir="${work}/dl"
        --installroot="${work}/root" --releasever="$CL_VER"
        --forcearch="$arch" --setopt="reposdir=${work}/repos"
        "${CL_DNF_OPTS[@]}" ${CL_XOPTS[@]+"${CL_XOPTS[@]}"} --nogpgcheck
        --repofrompath="airymax-local,${pkg}" "${CL_ARGS[@]}")
    mkdir -p "${work}/root" "${work}/dl" "${work}/repos"
    if [ "$bg" -eq 1 ]; then
        exec "${cmd[@]}" >>"$log" 2>&1
    fi
    "${cmd[@]}" >>"$log" 2>&1
}

cl_dlstat()
{
    local dl="$1" size
    size="$(du -sm "${dl}" 2>/dev/null | cut -f1)"
    printf '%s %s' "$(find "${dl}" -maxdepth 1 -type f -name '*.rpm' \
        2>/dev/null | wc -l)" "${size:-0}"
}

# 目录树已落盘字节数合计：只读目录项，不解内容，每轮的成本与文件数同阶。
cl_bytes()
{
    local dir total=0 b
    for dir in "$@"; do
        b="$(du -sb "$dir" 2>/dev/null | cut -f1)"
        total=$(( total + ${b:-0} ))
    done
    printf '%s' "$total"
}

# 先 TERM 再 KILL：dnf 收到 TERM 会删掉写了一半的 .rpm 并留下已完成的包，
# 下一次求解据此只补残缺部分。
cl_kill()
{
    local pid="$1" i=0
    kill -TERM "$pid" 2>/dev/null
    while kill -0 "$pid" 2>/dev/null && [ "$i" -lt 5 ]; do
        sleep 1
        i=$(( i + 1 ))
    done
    kill -KILL "$pid" 2>/dev/null
    return 0
}

# 期望下载总量（字节）：dnf 求解后打印的 "Total download size: 1.6 G"。
# 取最后一行——每次求解尝试都会重印。取不到（措辞变化、求解未完成、事务
# 全由池提供）时返回非 0，速率判据退回累计速率。单位按 1024 进；行内只有
# 裸数字时按字节计。
cl_total()
{
    awk '
        /^Total download size:/ {
            v = $(NF - 1); u = $NF
            if (u ~ /^[0-9]+$/) { v = u; u = "B" }
            m = (u == "T" || u == "t") ? 1099511627776 : \
                (u == "G" || u == "g") ? 1073741824 : \
                (u == "M" || u == "m") ? 1048576 : \
                (u == "k" || u == "K") ? 1024 : \
                (u == "B" || u == "b") ? 1 : 0
            total = (m > 0 && v ~ /^[0-9.]+$/) ? v * m : 0
        }
        END { if (total > 0) printf "%.0f\n", total; else exit 1 }
    ' "$1" 2>/dev/null
}

# 速率判据：只有按观测吞吐无法在 CL_ETA 秒内写完剩余量时才换根。
# 窗口速率会被大文件的尾段误伤：前几分钟已下完绝大部分字节，最后几包在
# 镜像限速下只有百 KiB/s，按窗口下限判死等于把已完成 79% 的快根换掉，
# 而换根后要从另一个快照重新求解、重新下载（run 45032498149：x86 根已下
# 1269 MiB / 1.6 G，尾段 177 KiB/s 被窗口下限判掉）。剩余量不超过
# CL_TAIL 时直接放行，交给静默判据与 step 时限兜底。
# 读不到总量时退回「自预热起的累计速率」：29 KiB/s 的根仍在预热后一个
# 采样窗口内被淘汰，不会回到三十小时的爬行。
cl_slow()
{
    local log="$1" el="$2" mark="$3" tbase="$4" sbase="$5" rate="$6"
    local total left
    if total="$(cl_total "$log")"; then
        left=$(( total - mark ))
        [ "$left" -gt 0 ] || return 1
        [ "$left" -gt "$CL_TAIL" ] || return 1
        [ "$rate" -gt 0 ] || return 1
        [ $(( left / 1024 / rate )) -gt "$CL_ETA" ]
    fi
    [ $(( (mark - sbase) / 1024 / (el - tbase) )) -lt \
        "$(( CL_FLOOR / 1024 ))" ]
}

# 子进程存活期间每 CL_BEAT 秒报一行落盘量，并在连续 CL_STALL 秒没有任何
# 字节落盘时判定为挂死：节拍只让静默可见，处置仍需有人做，否则整段构建
# 只能等 job 上限被强制取消（run 40839355885、40850633573 各沉默 80 分钟，
# 日志里既没有失败原因，也看不出卡在哪一步）。
#
# 落盘量以「下载目录 + installroot 的 dnf 缓存」合计：求解前期的元数据抓取
# 只写缓存，只盯 .rpm 个数会把正常的元数据阶段误判成挂死。轮询粒度固定
# 1 秒，子进程退出后不会多等一个节拍。
#
# 除了「没有落盘」，这里还设收尾时间上限：镜像限速时传输仍在推进，静默
# 判据永远不会触发，整段却要跑几十小时（run 41023530128：2.5 GB 闭包以
# 29 KiB/s 爬了 30 分钟只到 53 MiB，最后撞上 step 时限）。预热 CL_WARM 秒
# 后，每 CL_SAMPLE 秒按 cl_slow 复核一次，判慢即换下一个镜像根——快照
# 之间是等价关系，慢根没有坚持的理由。
cl_warm_due()
{
    [ "$1" -eq 0 ] && [ "$2" -ge "$CL_WARM" ]
}

cl_take_due()
{
    [ "$1" -gt 0 ] && [ $(( $2 - $1 )) -ge "$CL_SAMPLE" ]
}

cl_swap()
{
    local log="$1" el="$2" mark="$3" tb="$4" sb="$5" rate="$6" pid="$7"
    cl_slow "$log" "$el" "$mark" "$tb" "$sb" "$rate" || return 1
    printf 'closure: 镜像根 %sKiB/s 无法在 %s 秒内收尾（观测 %ss），换根\n' \
        "$rate" "$CL_ETA" "$(( el - tb ))" >&2
    cl_kill "$pid"
    CL_SLOW=1
    return 0
}

cl_beat()
{
    local dl="$1" el="$2" mark="$3"

    if [ "${el}" -lt "${W_NEXT}" ]; then
        return 0
    fi
    read -r W_N W_S <<<"$(cl_dlstat "${dl}")"
    W_RATE="$(cl_rate "${el}" "${mark}" "${W_BT}" "${W_BMARK}" "${W_RATE}")"
    printf 'closure: %s files=%s size=%sMiB elapsed=%ss rate=%sKiB/s\n' \
        "$(cl_phase "${W_N}")" "${W_N}" "${W_S}" "${el}" "${W_RATE}"
    W_BMARK="${mark}"
    W_BT="${el}"
    W_NEXT=$(( el + CL_BEAT ))
}

cl_sample()
{
    local log="$1" el="$2" mark="$3" pid="$4" rate

    if cl_warm_due "${W_TBASE}" "${el}"; then
        W_TBASE="${el}"
        W_SBASE="${mark}"
    fi
    if ! cl_take_due "${W_TBASE}" "${el}"; then
        return 1
    fi
    rate=$(( (mark - W_SBASE) / 1024 / (el - W_TBASE) ))
    if cl_swap "${log}" "${el}" "${mark}" "${W_TBASE}" "${W_SBASE}" \
        "${rate}" "${pid}"; then
        return 0
    fi
    W_TBASE="${el}"
    W_SBASE="${mark}"
    return 1
}

cl_watch()
{
    local work="$1" pid="$2" t0="$3" log="$4"
    local dl="${work}/dl" cache="${work}/root/var/cache/dnf"
    local el mark prev="" quiet=0

    W_N=0 W_S=0 W_RATE=0 W_BMARK=0 W_BT=0 W_NEXT=0
    W_TBASE=0 W_SBASE=0
    while kill -0 "$pid" 2>/dev/null; do
        sleep 1
        el=$(( $(date +%s) - t0 ))
        mark="$(cl_bytes "$dl" "$cache")"
        cl_beat "${dl}" "${el}" "${mark}"
        quiet="$(cl_quiet "${mark}" "${prev}" "${quiet}")"
        prev="${mark}"
        cl_sample "${log}" "${el}" "${mark}" "${pid}"
        case "$?" in
        0) return 0 ;;
        esac
        [ "${quiet}" -lt "${CL_STALL}" ] && continue
        printf 'closure: 静默 %s 秒无落盘（files=%s size=%sMiB），判定挂死，终止本次求解\n' \
            "${quiet}" "${W_N}" "${W_S}" >&2
        cl_kill "${pid}"
        CL_STALLED=1
        return 0
    done
    return 0
}

# 心跳窗口速率：上一拍至今的 KiB/s。基点未立时沿用旧值，因此首次心跳打印
# 的是初值而非实测；速率只在窗口采样时刷新，阶段字段才是此刻的真相。
cl_rate()
{
    local el="$1" mark="$2" bt="$3" bmark="$4" rate="$5"

    if [ "$bt" -gt 0 ] && [ "$el" -gt "$bt" ]; then
        printf '%s' "$(( (mark - bmark) / 1024 / (el - bt) ))"
        return 0
    fi
    printf '%s' "$rate"
}

# 求解阶段没有包落盘，速率必然是 0；把阶段写出来，免得把求解等待读成
# 链路卡死（B50 实测心跳全是 rate=0KiB/s，实际 6MB/s）。
cl_phase()
{
    if [ "$1" -gt 0 ]; then
        printf '%s' '下载中'
        return 0
    fi
    printf '%s' '求解中'
}

# 静默秒数：落盘量未变即累加，一变即清零。
cl_quiet()
{
    if [ "$1" = "$2" ]; then
        printf '%s' "$(( $3 + 1 ))"
        return 0
    fi
    printf '%s' 0
}

# 确定性故障——非 root 跑 dnf --installroot、本地仓库缺 repodata——在数秒内
# 退出且零下载，重试同一根只会复现同一行错误。此前这类失败被读成「求解
# 未完成」，重试三次再换根，控制台只剩一句笼统的「未完成」，真实原因埋在
# dnf 日志里（B50 播种机首次收割：每个根都只回一行 superuser 错误，六分钟
# 才走到尽头，正是「卡点看不出是哪个问题」）。快速失败时把日志里能定位到
# 根因的那一行抬到控制台，并跳过本根的重试。
# 依赖冲突时 dnf 的 Error 行往往只有一个冒号，真正的原因分行写在下面：
# 「Problem N:」指出哪个包的依赖无解，「- package ... is filtered out by
# exclude filtering」指出是哪条排除项把提供者删掉。控制台只给一行，取
# 离根因最近的那一行；三者都没有才退回裸 Error 行。
cl_reason()
{
    awk '
        /^Error[:：][ \t]*[^ \t]/ { why = $0 }
        /^[ \t]+- package .* is filtered out/ { filt = $0 }
        /^ Problem [0-9]+:/ { prob = $0 }
        END { print (why != "" ? why : (filt != "" ? filt : prob)) }
    ' "$1" 2>/dev/null
}

cl_fatal()
{
    local dl="$1" log="$2" el="$3" line

    [ "$el" -lt "$CL_FAST" ] || return 1
    [ -z "$(find "$dl" -maxdepth 1 -type f -name '*.rpm' -print -quit \
        2>/dev/null)" ] || return 1
    line="$(cl_reason "$log")"
    [ -n "$line" ] || return 1
    printf 'closure: %s 秒内失败且零下载，本根不再重试，换下一个镜像根：%s\n' \
        "$el" "$line" >&2
    # EUID 直接取 shell 变量：测试沙箱把 PATH 收窄到只剩被测命令，id 不可用，
    # 而这条提示只是给「非 root」这一最常见原因的旁注，不该自己再抛一行错。
    if [ "${EUID}" -ne 0 ]; then
        printf 'closure: 当前非 root；dnf --installroot 要求超级用户\n' >&2
    fi
    return 0
}

# 按镜像根逐个求解，每个根内最多 CL_TRY 次事务级重试（重试复用已下的包，
# 只补残缺部分）。换根即换快照，上轮残留的包必须先清掉：不同快照的 NEVRA
# 一起留在沙箱里会被当作本轮载荷收割，等于把两个快照混进同一份镜像。
cl_try()
{
    local ks="$1" arch="$2" pkg="$3" work="$4" log="$5"
    local root label idx=0 total="${#CL_ROOTS[@]}"
    : >"$log"
    for root in "${CL_ROOTS[@]}"; do
        idx=$((idx + 1))
        label="${root:-<配方原址>}"
        printf 'closure: 求解 %d/%d 根 %s\n' "$idx" "$total" "$label" >&2
        cl_repos "$ks" "${work}/repos/closure.repo" "$root" || return 1
        printf '%s\n' "$label" >"${work}/mirror-root.txt"
        rm -rf "${work}/dl"
        cl_root "$work" "$arch" "$pkg" "$log" "$label" && return 0
        printf 'closure: 镜像根 %s 求解失败（已试 %d/%d）\n' \
            "$label" "$idx" "$total" >&2
    done
    return 1
}

# 单根内的事务级重试：成功即返回 0；确定性故障（致命失败、无法在时限内
# 收尾、求解挂死）只试一次，交给调用方换根，不在同一快照上空耗。
cl_root_try()
{
    local work="$1" arch="$2" pkg="$3" log="$4" n="$5" label="$6"
    local t0 pid rc=0

    printf '\n## 求解尝试 %d 镜像根=%s\n' "${n}" "${label}" >>"${log}"
    t0="$(date +%s)"
    mkdir -p "${work}/dl"
    cl_run "${work}" "${arch}" "${pkg}" "${log}" 1 &
    pid=$!
    cl_watch "${work}" "${pid}" "${t0}" "${log}"
    wait "${pid}" || rc=$?
    ROOT_EL=$(( $(date +%s) - t0 ))
    return "${rc}"
}

cl_root()
{
    local work="$1" arch="$2" pkg="$3" log="$4" label="$5"
    local n=1

    while :; do
        if cl_root_try "${work}" "${arch}" "${pkg}" "${log}" "${n}" \
            "${label}"; then
            return 0
        fi
        # 未完成也把已校验的包收进缓存池：下一轮只在池外补缺，
        # 失败的次数不再等价于从零重来。
        pc_absorb "$CL_POOL" "${work}/dl" "$CL_OWN"
        if cl_stop "${work}/dl" "${log}" "${ROOT_EL}" "${label}"; then
            return 1
        fi
        if [ "${n}" -ge "${CL_TRY}" ]; then
            return 1
        fi
        printf 'closure: 镜像根 %s 第 %d 次求解未完成，%d 秒后重试\n' \
            "${label}" "${n}" "${CL_WAIT}" >&2
        n=$((n + 1))
        sleep "${CL_WAIT}"
    done
}

# 三类确定性故障只值得试一次；命中即打印原因并返回 0，让 cl_root 换根。
cl_stop()
{
    local dl="$1" log="$2" el="$3" label="$4"
    if cl_fatal "$dl" "$log" "$el"; then
        return 0
    fi
    if [ "$CL_SLOW" -eq 1 ]; then
        CL_SLOW=0
        printf 'closure: 镜像根 %s 无法在时限内收尾，跳过重试换下一个根\n' \
            "$label" >&2
        return 0
    fi
    if [ "$CL_STALLED" -eq 1 ]; then
        # 挂死是快照侧的确定性故障，同一根上重试只会再静默一轮，
        # 把 3 次重试的等待压成一次，直接换快照。
        CL_STALLED=0
        printf 'closure: 镜像根 %s 求解挂死，跳过重试换下一个根\n' \
            "$label" >&2
        return 0
    fi
    return 1
}

# 缓存池：跨轮复用的 RPM 池，只由文件名（NEVRA）认身份。池里已有的包不再
# 从公网取，未完成的轮次也把已校验的包留在池内，于是「跨洋链路慢」只决定
# 第一轮要多久，不决定每一轮都要重来（run 41023530128 的 2.5 GB 闭包以
# 29 KiB/s 爬满 step 时限，正是每轮从零开始的结果）。
#
# 池本身作为 cost=1 的本地仓库参与同一次求解：EVRA 相同的包由本地提供，
# 远端只需补齐差异，且最终下载目录 dl 里只有本轮事务的包——旧快照的包
# 留在池里但不会进入载荷，NEVRA 混合的问题因此不因缓存而回归。
#
# 自建包是这条规则唯一的例外：池的 cost 比载荷仓库低，一旦池里有同名同
# EVR 的旧构建，求解就会选它，而当轮源码反而进不了镜像（run 41792595223：
# airymaxos-release 0.0.4-7 取自 airymax-pool）。因此池段带上 exclude，
# 旧池里残留的自建包即使还在磁盘上也不参与求解。
cl_pool_cnt()
{
    find "${CL_POOL}" -maxdepth 1 -type f -name '*.rpm' 2>/dev/null | wc -l
}

cl_pool_repo()
{
    local cfg="$1"

    createrepo_c --quiet --general-compress-type gz "${CL_POOL}" \
        >/dev/null 2>&1 || return 1
    {
        printf '[airymax-pool]\nname=airymax-pool\n'
        printf 'baseurl=file://%s\ncost=1\nenabled=1\ngpgcheck=0\n' "${CL_POOL}"
        printf 'exclude=%s\nmetadata_expire=0\n' "${CL_OWN}"
    } >"${cfg}"
}

cl_pool_ready()
{
    local n

    n="$(cl_pool_cnt)"
    if [ "${n}" -eq 0 ]; then
        return 1
    fi
    # 索引之前整池自校验：createrepo_c 的校验和取自池里那一份，先建索引就
    # 等于把截断包登记成「正确」，dnf 此后既不会重下也不会再校验。清单之外
    # 的池文件（失败轮次回填、人工放置）同样在清扫范围内。
    if ! pc_sweep "${CL_POOL}"; then
        printf 'closure: 缓存池无法自校验，本轮不使用（%s）\n' "${CL_POOL}" >&2
        return 1
    fi
    n="$(cl_pool_cnt)"
    [ "${n}" -gt 0 ] || return 1
    printf '%s' "${n}"
}

cl_pool_prep()
{
    [ -n "${CL_POOL}" ] || return 1
    mkdir -p "${CL_POOL}" || return 2
    cl_pool_ready || return 3
}

cl_pool_init()
{
    local cfg="$1" n rc=0

    n="$(cl_pool_prep)" || rc=$?
    case "${rc}" in
    0) ;;
    1|3) return 0 ;;
    *) return 1 ;;
    esac
    if ! cl_pool_repo "${cfg}"; then
        printf 'closure: 缓存池索引失败，本轮不使用（%s）\n' "${CL_POOL}" >&2
        return 0
    fi
    printf 'closure: 缓存池 %s 个 RPM 参与求解（%s）\n' "${n}" "${CL_POOL}"
    return 0
}

cl_harvest()
{
    local dl="$1" pkg="$2" rpm base
    while IFS= read -r rpm; do
        base="$(basename "$rpm")"
        if [ -f "${pkg}/${base}" ]; then
            continue
        fi
        cp -p "$rpm" "${pkg}/${base}"
        NAMES+=("$base")
        CL_NEW=$((CL_NEW + 1))
    done < <(find "$dl" -maxdepth 1 -type f -name '*.rpm' | sort)
    # 载荷已含全部包时新增数为 0，这不是失败：重放与重跑都会走到这里。
    # 事务本身是否成立由 cl_has_dl 与 cl_audit 判定。
    return 0
}

# 空事务也会返回 0：dnf 一个包都没解出来时，收割与审计都对着空目录真空
# 通过，镜像带着空闭包出门，装机现场才缺包。把「什么都没解」从成功里摘
# 出来。
cl_has_dl()
{
    [ -n "$(find "${1}/dl" -maxdepth 1 -type f -name '*.rpm' \
        2>/dev/null | head -n 1)" ]
}

# 清单每行「sha256  文件名  NEVRA」：文件名是池里的身份，NEVRA 供离线
# 重放逐个点名，sha256 使池里那一份可以被独立复核。先写临时文件再改名，
# 中途失败不会留下半份清单让下一轮误以为已钉住。
cl_lock_begin()
{
    local lock="$1"
    : >"${lock}.tmp"
    if pc_ready; then
        return 0
    fi
    rm -f "${lock}.tmp"
    printf 'closure: 校验器缺失（%s），拒绝写清单\n' "$CL_RPM" >&2
    return 1
}

cl_lock_line()
{
    local rpm="$1" sum nev
    sum="$(sha256sum "$rpm" | cut -d' ' -f1)" || return 1
    nev="$("$CL_RPM" -qp --qf '%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}' \
        "$rpm" 2>/dev/null)" || return 1
    [ -n "$nev" ] || return 1
    printf '%s  %s  %s\n' "$sum" "$(basename "$rpm")" "$nev"
}

cl_lock_add()
{
    local rpm="$1" tmp="$2" base line
    base="$(basename "$rpm")"
    # 清单是把某份字节钉成基准的动作，钉住的必须是自洽的包。把截断包
    # 写进去，下一轮就「摘要核对通过」而永远重下不到正确字节，等于把
    # 一次传输故障固化成产品的长期缺陷。
    if ! pc_sane "$rpm"; then
        rm -f "$tmp"
        printf 'closure: 拒绝把未通过自校验的包写进清单（%s）\n' \
            "$base" >&2
        return 1
    fi
    line="$(cl_lock_line "$rpm")" || return 1
    printf '%s\n' "$line" >>"$tmp"
}

cl_lock_done()
{
    local lock="$1" n="$2"
    if [ "$n" -eq 0 ]; then
        rm -f "${lock}.tmp"
        return 1
    fi
    mv "${lock}.tmp" "$lock" || return 1
    printf 'closure: 闭包清单写出 %s 个包（%s）\n' "$n" "$lock"
}

cl_lock_write()
{
    local dl="$1" lock="$2" rpm n=0
    cl_lock_begin "$lock" || return 1
    while IFS= read -r rpm; do
        cl_lock_add "$rpm" "${lock}.tmp" || return 1
        n=$((n + 1))
    done < <(find "$dl" -maxdepth 1 -type f -name '*.rpm' | LC_ALL=C sort)
    cl_lock_done "$lock" "$n"
}

# 池与清单逐项吻合才允许离线重放。缺项或摘要不符说明池不完整或被人改过，
# 重放解出的事务会与钉住的那次不同——回落在线的代价远小于带病镜像。
#
# 自建包（CL_OWN）的两处来源不同：清单里仍按当轮事务点名它们，字节却只
# 取自载荷目录（--repofrompath 的 airymax-local），池里既没有也不该有。
# 因此按 CL_OWN 分流核对：上游项查池并核摘要，自建项查载荷。
#
# 单项核对独立成 cl_pkg_ok：三种缺项各带一句可归因的说明，摊回循环里会
# 让「跳过这一项」与「这一项为什么不合格」两件事叠在同一层判定上。
cl_pool_check()
{
    local base="$1" sum="$2"

    if [ ! -f "${CL_POOL}/${base}" ]; then
        printf 'closure: 池缺 %s\n' "$base" >&2
        return 1
    fi
    if ! pc_verify "${CL_POOL}/${base}" "${sum}"; then
        printf 'closure: 池内 %s 摘要不符\n' "$base" >&2
        return 1
    fi
    # 摘要相符仍可能是清单被污染的那一轮钉下的坏字节；重放会把它原样
    # 收进载荷，因此这里再验一次包自洽，并把坏文件删掉让在线路径重取。
    if ! pc_sane "${CL_POOL}/${base}"; then
        rm -f "${CL_POOL}/${base}"
        printf 'closure: 池内 %s 自校验失败，已清除\n' "$base" >&2
        return 1
    fi
    return 0
}

cl_pkg_ok()
{
    local pkg="$1" base="$2" sum="$3"

    # shellcheck disable=SC2254  # CL_OWN 是 glob，按 glob 匹配才是本意
    case "$base" in
    $CL_OWN)
        [ -f "${pkg}/${base}" ] && return 0
        printf 'closure: 载荷缺 %s\n' "$base" >&2
        return 1
        ;;
    esac
    cl_pool_check "$base" "$sum"
}

lock_ready()
{
    local lock="$1"

    [ -n "${CL_POOL}" ] || return 1
    pc_read "${lock}"
}

lock_take()
{
    local pkg="$1" base="$2" nev="$3" sum="$4"

    if [ -z "${nev}" ]; then
        return 2
    fi
    cl_pkg_ok "${pkg}" "${base}" "${sum}" || return 1
    CL_ARGS+=("${nev}")
    return 0
}

cl_lock_pick()
{
    local pkg="$1" base="$2" nev="$3" sum="$4" rc=0

    lock_take "${pkg}" "${base}" "${nev}" "${sum}" || rc=$?
    case "${rc}" in
    0|2) return 0 ;;
    esac
    return 1
}

# 清单中的 NEVRA（或文件名）抽出 name.arch 键：版本与发布号不含连字符，
# 故名称是去掉最后两段后的剩余部分。无法识别时返回非零，调用方按无键处理。
cl_nev_key()
{
    local s="${1%.rpm}" arch rest

    case "$s" in
    *.*) ;;
    *) return 1 ;;
    esac
    arch="${s##*.}"
    rest="${s%.*}"
    case "$rest" in
    *-*-*) ;;
    *) return 1 ;;
    esac
    rest="${rest%-*-*}"
    [ -n "$rest" ] || return 1
    printf '%s.%s\n' "$rest" "$arch"
}

cl_ovr_load()
{
    local pkg="$1" f base key

    declare -gA CL_OVR=()
    while IFS= read -r f; do
        base="$f"
        key="$(cl_nev_key "$base")" || continue
        CL_OVR["$key"]="${base%.rpm}"
    done < <(find "$pkg" -maxdepth 1 -type f -name '*.rpm' \
        ! -name '*.src.rpm' -printf '%f\n' 2>/dev/null)
}

cl_ovr_new()
{
    local base="$1" nev="$2" key

    # shellcheck disable=SC2254  # CL_OWN 是 glob，按 glob 匹配才是本意
    case "$base" in
    $CL_OWN) return 1 ;;
    esac
    key="$(cl_nev_key "$nev" 2>/dev/null)" || return 1
    [ -n "${CL_OVR[$key]+x}" ] || return 1
    [ "${CL_OVR[$key]}" != "$nev" ] || return 1
    printf '%s\n' "${CL_OVR[$key]}"
}

# cl_lock_load LOCK PKG —— 清单与池逐项核对后填充 CL_ARGS。
# 重建包与自建包不同：它们沿用上游包名，CL_OWN 不会命中；若清单仍写旧
# NEVRA，重放会从池里装回旧包，新的重建结果被静默遮盖（run 52124701615
# 的 ukui-media 即如此）。因此先按 PKGDIR 里的本地构建建立 name.arch 索引，
# 清单同键项的 NEVRA 与之不同时以本地 NEVRA 替换，池里的旧包不再进事务。
cl_lock_load()
{
    local lock="$1" pkg="$2" base nev i miss=0 new

    lock_ready "${lock}" || return 1
    cl_ovr_load "$pkg"
    CL_ARGS=()
    for i in "${!PC_BASE[@]}"; do
        base="${PC_BASE[$i]}"
        nev="${PC_NEV[$i]}"
        if new="$(cl_ovr_new "$base" "$nev")"; then
            printf 'closure: 本地重建覆盖 %s -> %s\n' "$nev" "$new" >&2
            CL_ARGS+=("$new")
            continue
        fi
        cl_lock_pick "${pkg}" "${base}" "${nev}" "${PC_SUM[$i]}" || \
            miss=$((miss + 1))
    done
    [ "${miss}" -eq 0 ] && [ "${#CL_ARGS[@]}" -gt 0 ]
}

# 重放前置：清单必须存在且与池逐项吻合。「清单还没生成」与「清单与池不
# 吻合」是两件事：前者是首轮的正常状态，后者意味着池被改过或缺项。混成
# 一句，日志就无法回答「为什么这一轮还在线求解」，而这正是此前每轮都走
# 公网却无从归因的原因。前置各自写下 CL_STAGE，重放段只按结果退出。
cl_lock_pre()
{
    local pkg="$1"

    if [ -z "$CL_LOCK" ]; then
        CL_STAGE="未配置清单（CLOSURE_LOCK 为空）"
        return 1
    fi
    if [ ! -s "$CL_LOCK" ]; then
        CL_STAGE="清单尚未生成（${CL_LOCK}）"
        return 1
    fi
    cl_lock_load "$CL_LOCK" "$pkg" || {
        CL_STAGE="清单与池不吻合"
        return 1
    }
}

# 完全离线重放：reposdir 里只有池这一个 file:// 仓库，不取任何远端元数据。
# 按 NEVRA 点名而不按组求解——组解析要读远端 comps，离线时它并不存在；
# 关掉弱依赖补全，使事务与钉住的那一次一致。自建包的字节来自载荷仓库
# （--repofrompath），池段对 CL_OWN 设了 exclude，两者不会争同一份名字。
cl_replay_pool()
{
    local work="$1" repo="${1}/repos/pool.repo"
    rm -rf "${work}/repos" "${work}/dl"
    mkdir -p "${work}/repos"
    cl_pool_init "$repo" || {
        CL_STAGE="池索引不可用"
        return 1
    }
    [ -f "$repo" ] || {
        CL_STAGE="池索引不可用"
        return 1
    }
}

cl_replay_tail()
{
    local work="$1" pkg="$2"
    cl_harvest "${work}/dl" "$pkg" || {
        CL_STAGE="收割失败"
        return 1
    }
    cl_has_dl "$work" || {
        CL_STAGE="未产出 RPM"
        return 1
    }
    cl_audit "${work}/dl" "$pkg" || {
        CL_STAGE="载荷缺包"
        return 1
    }
}

cl_replay()
{
    local arch="$1" pkg="$2" work="$3" log="$4"
    # 重放按清单 NEVRA 点名，不经 cl_args 构造事务；引导链仍要在此登记，
    # 否则审计无从判断载荷能否满足装机阶段的引导请求。
    cl_boot "$arch" || return 1
    cl_lock_pre "$pkg" || return 1
    cl_replay_pool "$work" || return 1
    printf '%s\n' "$CL_POOL" >"${work}/mirror-root.txt"
    : >"$log"
    printf '## 离线重放 %s（%d 个包）\n' "$CL_LOCK" "${#CL_ARGS[@]}" >>"$log"
    CL_XOPTS=(--setopt=install_weak_deps=0)
    if ! cl_run "$work" "$arch" "$pkg" "$log"; then
        CL_XOPTS=()
        CL_STAGE="离线求解失败（${log##*/}）"
        return 1
    fi
    CL_XOPTS=()
    cl_replay_tail "$work" "$pkg"
}

# cl_index DIR —— 目录内 RPM 文件名进 CL_HAVE，供本节判定复用。
cl_index()
{
    CL_HAVE=()
    mapfile -t CL_HAVE < <(find "$1" -maxdepth 1 -type f -name '*.rpm' \
        -printf '%f\n' 2>/dev/null | LC_ALL=C sort)
    [ "${#CL_HAVE[@]}" -gt 0 ]
}

# cl_name NAME —— 文件名里有该包名（名称后紧跟 - 与数字，避免前缀误命中）。
cl_name()
{
    local base
    for base in "${CL_HAVE[@]}"; do
        case "$base" in
        "$1"-[0-9]*) return 0 ;;
        esac
    done
    return 1
}

# cl_provs DIR —— 目录内全部 RPM 的 Provides 名（每行一个）。只读包头，
# 一次调用覆盖整目录；调用方只在文件名判定落空时才付出这份成本。
cl_provs()
{
    local dir="$1"
    (cd "$dir" && "$CL_RPM" -qp --qf '[%{PROVIDENAME}\n]' ./*.rpm 2>/dev/null)
}

# cl_miss DIR NAME... —— 打印载荷不能满足的请求名（每行一个）。请求名可能
# 是虚拟名，因此「文件名命中」与「被某个包的 Provides 命中」同等成立。
cl_prov_has()
{
    local prov="$1" want="$2"

    case $'\n'"${prov}"$'\n' in
    *$'\n'"${want}"$'\n'*) return 0 ;;
    esac
    return 1
}

cl_miss_each()
{
    local dir="$1" want prov=""
    shift

    for want in "$@"; do
        if cl_name "$want"; then
            continue
        fi
        if [ -z "${prov}" ]; then
            prov="$(cl_provs "$dir")"
        fi
        cl_prov_has "${prov}" "${want}" && continue
        printf '%s\n' "$want"
    done
}

cl_miss()
{
    local dir="$1"
    shift
    if ! cl_index "$dir"; then
        printf '%s\n' "$@"
        return 0
    fi
    cl_miss_each "$dir" "$@"
    return 0
}

cl_boot_check()
{
    local pkg="$1"
    local -a want=()

    # 引导链是装机阶段才点的名，任何 %packages 里都看不到它；少一个也照样
    # 能组装出 ISO，失败会推迟到装机现场的交互确认上（run 41792595223）。
    mapfile -t want < <(cl_miss "$pkg" "${CL_BOOT[@]}")
    if [ "${#want[@]}" -gt 0 ]; then
        printf 'closure: 载荷无法满足引导请求 %s\n' "${want[*]}" >&2
        return 1
    fi
}

# cl_need_check PKG —— 载荷是否覆盖当前配方展开出的全部包名。跳过项按
# 同一份 glob 豁免；其余请求逐个按文件名或 Provides 核对，缺一即判失败。
cl_need_check()
{
    local pkg="$1" name
    local -a req=() miss=()

    for name in "${CL_NEEDS[@]}"; do
        cl_skip "$name" && continue
        req+=("$name")
    done
    [ "${#req[@]}" -gt 0 ] || return 0
    mapfile -t miss < <(cl_miss "$pkg" "${req[@]}")
    if [ "${#miss[@]}" -gt 0 ]; then
        printf 'closure: 载荷无法满足装机请求 %s\n' "${miss[*]}" >&2
        return 1
    fi
}

cl_audit()
{
    local dl="$1" pkg="$2" rpm base lack=0
    while IFS= read -r rpm; do
        base="$(basename "$rpm")"
        if [ ! -f "${pkg}/${base}" ]; then
            [ "$lack" -gt 0 ] || printf 'closure: 载荷缺包 %s\n' "$base" >&2
            lack=$((lack + 1))
        fi
    done < <(find "$dl" -maxdepth 1 -type f -name '*.rpm')
    [ "$lack" -eq 0 ] || return 1
    cl_boot_check "$pkg" || return 1
    cl_need_check "$pkg"
}

# cl_fetch_replay ARCH PKG WORK LOG —— 池与清单吻合就先离线重放：跨境链路对
# 托管运行商限速到 10–20 KiB/s 时，在线求解在一段预算内根本走不完（见文件
# 头）。命中返回 0（已收口，不碰任何远端），未命中返回 1。
cl_fetch_replay()
{
    local arch="$1" pkg="$2" work="$3" log="$4"

    cl_replay "$arch" "$pkg" "$work" "$log" || return 1
    printf 'closure: 离线重放命中，未访问远端（%s）\n' "$CL_LOCK"
    # 重放按清单点名、池已逐项校验，命中数即清单包数：这里不重复读盘。
    printf 'payload cache: hit %d/%d\n' "${#CL_ARGS[@]}" "${#CL_ARGS[@]}"
    rm -rf "${work}/root"
    return 0
}

# cl_fetch_solve KS ARCH WORK —— 在线求解的仓库准备：镜像根探测与排序、包规格
# 与排除项、池索引。任何一步不成立都中断构建。
cl_fetch_solve()
{
    local ks="$1" arch="$2" work="$3"

    rm -rf "${work}/repos" "${work}/dl"
    mkdir -p "${work}/repos"
    cl_init_mirrors
    # 基准先算、再重排：canon 只认同「哪个根是配方源」，与顺序无关；若在
    # 探测之后再算，被探测丢掉的首根会让基准落空，改写失效。
    cl_canon "$ks"
    cl_probe
    cl_roots
    cl_args "$arch" || return 1
    # 池必须在求解前建好索引：reposdir 里所有 *.repo 都参与同一次求解，
    # 池以 cost=1 优先提供已有 NEVRA，远端只补差异。索引之前先按清单核对
    # 池内字节，污染项当场删除——createrepo_c 的校验和取自池里那一份，先建
    # 索引就等于把损坏登记成「正确」，dnf 之后不会再动它。
    # 池核对的结果不是本步的成败：缺清单或池不完整都只意味着回落全量收割，
    # pc_seed 已按固定格式打印了原因，这里不因它中断构建。
    pc_seed "$CL_POOL" "$CL_LOCK" || true
    cl_pool_init "${work}/repos/pool.repo"
}

# cl_lock_maybe DL —— 清单只在显式要求时写。构建端默认不开：源码树里那份是
# 人工 review 过的输入，每轮用当轮求解结果覆盖它，等于把「钉住」退化成「跟着
# 漂」。CI 把 CLOSURE_LOCK 指进可写的池目录时才会打开写，那一份随池缓存保存，
# 下一轮据此离线重放。
cl_lock_maybe()
{
    local dl="$1"

    if [ "$CL_LOCK_W" != "1" ] || [ -z "$CL_LOCK" ]; then
        return 0
    fi
    if [ -n "${CLOSURE_SKIP:-}" ]; then
        printf 'closure: CLOSURE_SKIP 非空（%s），拒绝写闭包清单\n' \
            "$CLOSURE_SKIP" >&2
        printf 'closure: 排除项下的包不在事务里，写出的清单会让装机缺包\n' >&2
        return 0
    fi
    cl_lock_write "$dl" "$CL_LOCK" || return 1
}

# cl_fetch_absorb WORK PKG —— 审计通过后回填：先判漂移、再结算命中率，最后把
# 本轮下完的包写进池。
cl_fetch_absorb()
{
    local work="$1" pkg="$2"

    # 漂移判定在回填之前：本轮取到的字节若与清单不符，那是上游或本仓不可
    # 复现，先失败再谈缓存，避免把不同字节写进可信集合。
    pc_drift "$CL_LOCK" "${work}/dl" "$pkg" || return 1
    # 命中率必须在回填之前结算：把本轮新下载的包写进池之后，一切都成了
    # 「命中」，读数恒为 100%，等于没测。
    pc_stat "$CL_POOL" "${work}/dl"
    # 本轮完整下完的包也入池：下一轮（换版本、换架构、重跑）不必再走
    # 公网。放在审计之后，只有通过审计的事务才扩大池的可信集合。
    pc_absorb "$CL_POOL" "${work}/dl" "$CL_OWN"
    cl_lock_maybe "${work}/dl" || return 1
    rm -rf "${work}/root" "${work}/dl"
}

closure_online()
{
    local ks="$1" arch="$2" pkg="$3" work="$4" log="$5"

    cl_fetch_solve "${ks}" "${arch}" "${work}" &&
        cl_try "${ks}" "${arch}" "${pkg}" "${work}" "${log}" &&
        cl_harvest "${work}/dl" "${pkg}" &&
        cl_has_dl "${work}" &&
        cl_audit "${work}/dl" "${pkg}"
}

closure_fetch()
{
    local ks="$1" arch="$2" pkg="$3" work="$4" log="$5"

    rm -rf "$work"
    mkdir -p "${work}/repos"
    cl_arch "$arch" || return 1
    closure_specs "$ks" || return 1
    closure_needs "$ks" || return 1
    if cl_fetch_replay "$arch" "$pkg" "$work" "$log"; then
        return 0
    fi
    printf 'closure: 未命中离线重放（%s），转在线求解\n' "$CL_STAGE" >&2
    closure_online "${ks}" "${arch}" "${pkg}" "${work}" "${log}" || return 1
    cl_fetch_absorb "${work}" "${pkg}"
}
