#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later OR Apache-2.0
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# build-rpms.sh — AirymaxOS RPM 批量构建驱动
#
# 用法与产出见 usage()。约束：--out 必须在源码区之外（0.0.3 任务方案
# §3.1）；配方须先通过 ci/suites/distro/run-lint.sh；跨架构构建由 mock profile 承担。
#
# 配方可用 `# spec-lint: source-bundle <相对配方目录的路径>` 声明整目录交付，
# 驱动在 staging 阶段把该目录打成确定性归档（<目录名>-<Version>.tar.gz），
# 配方以该文件名作为 Source 引用；归档不入库，由本次构建现场生成。
#
# 单个 Source 文件的搜索根由 `# spec-lint: source-root <相对配方目录的路径>`
# 声明：驱动先看配方自身目录，再按声明顺序在这些根下找同名文件，仍未命中
# 才退到 distro 根与 --src-dir。同一文件名命中两处一律失败，不猜。
#
# 上游 tarball 用 `# spec-lint: source-url <文件名> <URL> <sha256>` 声明：
# 驱动下载到 --out 下的源缓存（跨轮复用，命中摘要即不再联网），逐字校验
# 摘要后才送进 rpmbuild。tarball 不入库，配方里的摘要就是唯一事实源；
# 只接受 https，取不到或摘要不符一律失败，不回落本地同名文件。
#
# 上游只发布 src.rpm、不发布裸 tarball 时用
# `# spec-lint: source-rpm <成员名> <src.rpm URL> <sha256>`：驱动下载并校验
# 官方 src.rpm，再从里面取出成员名对应的文件。摘要钉住的是整份 src.rpm，
# 成员内容随之被传递固定，判据仍是一个可复算的摘要。
#
# 退出码（190-distribution/01-rpm-packaging.md §8）：
#   0 成功；2 AIRY_EEXIST；5 AIRY_EINVAL；6 AIRY_EIO；
#   11 AIRY_ENOTSUP；12 AIRY_EPERM。
# ===========================================================================
set -euo pipefail

DISTRO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
readonly DISTRO_ROOT

# shellcheck disable=SC2034  # 由 lib/cli.sh 在 source 时读取
CLI_TAG="build-rpms"

# shellcheck source=lib/cli.sh
. "${DISTRO_ROOT}/scripts/lib/cli.sh"
# shellcheck source=lib/outdir.sh
. "${DISTRO_ROOT}/scripts/lib/outdir.sh"
# shellcheck source=lib/arch.sh
. "${DISTRO_ROOT}/scripts/lib/arch.sh"
# shellcheck source=lib/buildid.sh
. "${DISTRO_ROOT}/scripts/lib/buildid.sh"
# shellcheck source=lib/log.sh
. "${DISTRO_ROOT}/scripts/lib/log.sh"

OUT=""
ARCH=""
JOBS=""
DIST=""
REPO=0
STREAM="BaseOS"
GPG_KEY=""
NODEPS=0
SPECS=()
SPEC_DIRS=()
SRC_DIRS=()
DEFS=()
FETCHED=()
OUT_ABS=""
WORK=""
TOPDIR=""
BUILD_ID=""
START_AT=""
START_EPOCH=0

# 单个源的重试轮数：上游 CDN 每轮只给几 MB 就以 curl 18 收尾时，只有续传
# 才会收敛。轮数按 26 MB 的 ukui src.rpm 与实测每轮约 3.4 MB 定：12 轮
# 留出一倍余量；单轮总时限 180 s 把最坏等待限制在约 37 分钟内。
readonly SRC_TRIES=12
readonly SRC_DELAY=5
readonly SRC_MAXTIME=180

usage()
{
    cat <<'EOF'
用法: scripts/build-rpms.sh --out DIR [选项]

  --out DIR          产物输出目录（必须在源码区之外，必填）
  --spec FILE        指定配方，可重复
  --spec-dir DIR     收集 DIR/*.spec，可重复；缺省为 distro/specs
  --src-dir DIR      Source 额外搜索目录，可重复
  --arch ARCH        x86_64|aarch64|riscv64|ppc64le|loongarch64，
                     缺省为宿主
  --jobs N           MAKEFLAGS 并行度，缺省为 nproc
  --dist TAG         定义 %dist（如 .airy03），缺省沿用环境
  --define "N V"     追加 rpmbuild 宏，可重复；值不得为空
                     （如 --define "cross_prefix aarch64-linux-gnu-"）
  --nodeps           跳过 BuildRequires 解析，供无 rpmdb 的构建机使用
  --repo             生成 dnf 仓库元数据
  --stream NAME      BaseOS|AppStream|updates，缺省 BaseOS
  --gpg-key KEYID    仓库签名密钥（--repo 时必填）
  -h, --help         显示本帮助

产出:
  DIR/RPMS/<arch>/*.rpm        构建产物
  DIR/repo/<stream>/<arch>/    可选 dnf 仓库（repodata 已签名）
  DIR/build-manifest.txt       配方与 RPM 的 SHA-256 清单，附 stage/arch 与
                               起止时刻、耗时（预算门禁的实测来源）；
                               source-url 取来的 tarball 记作 src 行

构建来源指纹（build-manifest.txt 的 build_id=）按 scripts/lib/buildid.sh 的
优先级取值：AIRYMAX_BUILD_ID → AIRYMAX_RUN_ID + AIRYMAX_COMMIT → git 短 sha
→ 配方摘要；同时以 airy_build_id 宏注入 rpmbuild，由 airymaxos-release 写入
os-release 的 BUILD_ID 与 /etc/airymaxos-build。
EOF
}

def_split()
{
    local raw="$1" name val
    name="${raw%%[[:space:]]*}"
    val="${raw#"$name"}"
    val="${val#"${val%%[![:space:]]*}"}"
    [ -n "$name" ] && [ -n "$val" ] || return 1
}

check_def()
{
    def_split "$1" ||
        die "${E_INVAL}" "--define 必须为 \"名字 值\" 形式: ${1}"
}

parse_args()
{
    while [ $# -gt 0 ]; do
        case "$1" in
        --out) optarg "$1" "$#"; OUT="$2"; shift 2 ;;
        --spec) optarg "$1" "$#"; SPECS+=("$2"); shift 2 ;;
        --spec-dir) optarg "$1" "$#"; SPEC_DIRS+=("$2"); shift 2 ;;
        --src-dir) optarg "$1" "$#"; SRC_DIRS+=("$2"); shift 2 ;;
        --arch) optarg "$1" "$#"; ARCH="$2"; shift 2 ;;
        --jobs) optarg "$1" "$#"; JOBS="$2"; shift 2 ;;
        --dist) optarg "$1" "$#"; DIST="$2"; shift 2 ;;
        --define) optarg "$1" "$#"; check_def "$2"
            DEFS+=("$2"); shift 2 ;;
        --nodeps) NODEPS=1; shift ;;
        --stream) optarg "$1" "$#"; STREAM="$2"; shift 2 ;;
        --gpg-key) optarg "$1" "$#"; GPG_KEY="$2"; shift 2 ;;
        --repo) REPO=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) die "${E_INVAL}" "未知参数: $1" ;;
        esac
    done
}

check_arch()
{
    if [ -z "$ARCH" ]; then
        ARCH="$(host_arch)"
    fi
    case "$ARCH" in
    x86_64|aarch64|riscv64|ppc64le|loongarch64) ;;
    *) die "${E_INVAL}" "不支持的架构: $ARCH" ;;
    esac
}

check_jobs()
{
    if [ -z "$JOBS" ]; then
        JOBS="$(nproc 2>/dev/null || printf '1\n')"
    fi
    case "$JOBS" in
    ''|*[!0-9]*) die "${E_INVAL}" "--jobs 必须为正整数: $JOBS" ;;
    esac
    if [ "$JOBS" -lt 1 ]; then
        die "${E_INVAL}" "--jobs 必须为正整数: $JOBS"
    fi
}

check_out()
{
    OUT_ABS="$(out_guard build-rpms "$OUT")"
}

# 来源指纹在配方集合确定之后解析：最末一级取值来源是配方摘要，必须只覆盖
# 本次真实参与构建的配方，否则同一个指纹会对应不同产物。非法指纹直接失败，
# 不让空值或说明文字流进 os-release。
set_build_id()
{
    BUILD_ID="$(airy_build_id "$DISTRO_ROOT" "${SPECS[@]}")"
    airy_bid_ok "$BUILD_ID" ||
        die "${E_INVAL}" "构建来源指纹非法: ${BUILD_ID}"
    DEFS+=("airy_build_id ${BUILD_ID}")
}

# 发行号取自单一事实源：全部配方只保留脱离驱动的默认值 1，真实值统一在这里
# 注入。否则各配方各写一份，抬号时容易只改其一，包管理器会按旧 NEVRA 把
# 发行包载荷当成「已安装」跳过。
set_release()
{
    local file="${DISTRO_ROOT}/specs/airy-release" value def

    [ -r "$file" ] || die "${E_INVAL}" "缺少发行号文件: $file"
    value="$(sed -e 's/#.*//' -e '/^[[:space:]]*$/d' "$file" |
        tr -d '[:space:]')"
    case "$value" in
    ''|*[!0-9]*) die "${E_INVAL}" "发行号非法: $file" ;;
    esac
    for def in "${DEFS[@]}"; do
        case "$def" in "airy_release "*) return 0 ;; esac
    done
    DEFS+=("airy_release $value")
}

specs_dir()
{
    local dir="$1" file
    [ -d "$dir" ] || die "${E_INVAL}" "配方目录不存在: $dir"
    while IFS= read -r file; do
        SPECS+=("$file")
    done < <(find "$dir" -maxdepth 1 -type f -name '*.spec' | sort)
}

collect_specs()
{
    local dir
    if [ "${#SPECS[@]}" -eq 0 ] && [ "${#SPEC_DIRS[@]}" -eq 0 ]; then
        SPEC_DIRS=("${DISTRO_ROOT}/specs")
    fi
    for dir in "${SPEC_DIRS[@]}"; do
        specs_dir "$dir"
    done
    if [ "${#SPECS[@]}" -eq 0 ]; then
        die "${E_INVAL}" "未找到配方（--spec/--spec-dir）"
    fi
}

uniq_specs()
{
    local path name
    local -A seen=()
    local -A names=()
    local keep=()
    for path in "${SPECS[@]}"; do
        if [ ! -f "$path" ]; then
            die "${E_INVAL}" "配方不存在: $path"
        fi
        path="$(cd "$(dirname "$path")" && pwd -P)/$(basename "$path")"
        if [ -n "${seen[$path]:-}" ]; then
            continue
        fi
        name="$(basename "$path")"
        if [ -n "${names[$name]:-}" ]; then
            die "${E_EXIST}" "配方重名，无法同批构建: $name"
        fi
        seen[$path]=1
        names[$name]=1
        keep+=("$path")
    done
    SPECS=("${keep[@]}")
}

_src_scan()
{
    [ -d "$2" ] || return 0
    find "$2" \( -name .git -prune \) -o \
        \( -type f -name "$1" -print \) | sort
}

_src_one()
{
    local name="$1"
    shift
    if [ "$#" -ne 1 ]; then
        die "${E_INVAL}" "Source 命中多处: $name（$*）"
    fi
}

find_src()
{
    local name="$1" dir
    local -a hits=()
    shift
    for dir in "$@"; do
        mapfile -t hits < <(_src_scan "$name" "$dir")
        if [ "${#hits[@]}" -eq 0 ]; then
            continue
        fi
        _src_one "$name" "${hits[@]}"
        printf '%s\n' "${hits[0]}"
        return 0
    done
    return 1
}

stage_src()
{
    local src="$1" dst
    dst="$TOPDIR/SOURCES/$(basename "$1")"
    if [ ! -f "$dst" ]; then
        cp -p "$src" "$dst"
        return 0
    fi
    if ! cmp -s "$src" "$dst"; then
        die "${E_EXIST}" "同名 Source 内容冲突: $(basename "$src")"
    fi
}

source_names()
{
    sed -n -E \
        's/^(Source|Patch)[0-9]*:[[:space:]]*([^[:space:]]+).*/\2/p' "$1"
}

bundle_cfg()
{
    local spec="$1" expanded="$2" base dir ver
    base="$(dirname "$spec")"
    ver="$(sed -n -E \
        's/^Version:[[:space:]]*([^[:space:]]+).*/\1/p' "$expanded")"
    ver="${ver%%$'\n'*}"
    while IFS= read -r dir; do
        [ -n "$dir" ] || continue
        if [ -z "$ver" ]; then
            printf 'build-rpms: 配方缺少 Version: %s\n' "$spec" >&2
            return 1
        fi
        dir="${base}/${dir}"
        if [ ! -d "$dir" ]; then
            printf 'build-rpms: 源目录不存在: %s\n' "$dir" >&2
            return 1
        fi
        printf '%s %s\n' "$dir" "$(basename "$dir")-${ver}.tar.gz"
    done < <(sed -n -E \
        's/^#[[:space:]]*spec-lint:[[:space:]]*source-bundle[[:space:]]+([^[:space:]]+)[[:space:]]*$/\1/p' \
        "$spec")
}

url_cfg()
{
    src_cfg source-url "$1"
}

# 配方以 `# spec-lint: source-root <相对配方目录的路径>` 声明 Source 的搜索根。
# 声明只有一份：spec 段拿它判存在性，构建段拿同一组路径找文件。两边各维护
# 一份目录清单时，新增一个 Source 要改两处，漏一处要到整轮组装才暴露。
root_cfg()
{
    local spec="$1" base dir
    base="$(dirname "$spec")"
    while IFS= read -r dir; do
        printf '%s\n' "${base}/${dir}"
    done < <(sed -n -E \
        's/^#[[:space:]]*spec-lint:[[:space:]]*source-root[[:space:]]+([^[:space:]]+)[[:space:]]*$/\1/p' \
        "$spec")
}

rpm_cfg()
{
    src_cfg source-rpm "$1"
}

src_cfg()
{
    sed -n -E \
        "s/^#[[:space:]]*spec-lint:[[:space:]]*$1[[:space:]]+([^[:space:]]+)[[:space:]]+([^[:space:]]+)[[:space:]]+([0-9a-f]{64})[[:space:]]*\$/\1 \2 \3/p" \
        "$2"
}

digest_ok()
{
    local got
    got="$(sum_of "$1")" || return 1
    [ "$got" = "$2" ]
}

check_src_url()
{
    local name="$1" url="$2"
    case "$url" in
    https://*) ;;
    *) die "${E_INVAL}" "取源 URL 只接受 https: $name（$url）" ;;
    esac
    case "$name" in
    */*|'') die "${E_INVAL}" "取源文件名非法: $name" ;;
    esac
}

# dl_once URL TMP —— 一次续传尝试，返回 curl 退出码。
#
# 上游源的 HTTP/2 通道会以 INTERNAL_ERROR 中断连接，默认重试集合不含该
# 错误（92），一次抖动便让整轮组装作废：固定 HTTP/1.1 从传输层消除这一类
# 断流，低速阈值把「已连接但不来数据」从无限等待变成一次可重试的失败。
#
# 关键是 -C -：镜像每轮只给几 MB 就以 curl 18 收尾时，不带断点的重试每轮
# 都从零开始，期望总进度是「每轮均分」而非累加，26 MB 的 ukui src.rpm 在
# run 44549305771 就是这样连断六轮、44 分钟后整轮作废。接续把每轮已得
# 的字节留在同一个 .part 上，中断只损失一个区间。
#
# --max-time 给单轮封顶：低速阈值只拦「完全不来数据」，服务端慢速滴漏或
# 挂起时一轮仍可停在同一字节十几分钟，run 51741326827 的 aarch64 腿因此
# 把 rpm 段拖到 2 h 10 min 并触发组装预算门禁。封顶后断点仍由下一轮接续，
# 进度不丢，最坏等待可控。
dl_once()
{
    local url="$1" tmp="$2" rc=0
    curl -fsSL --http1.1 --connect-timeout 20 \
        --speed-limit 1024 --speed-time 60 --max-time "${SRC_MAXTIME}" \
        -C - -o "${tmp}" "${url}" || rc=$?
    # 33 是服务端不认 Range：此时已落盘的部分无法接续，留着重试只会拼出
    # 一份内容错位的文件，直接丢掉，下一轮从零开始。
    [ "${rc}" -ne 33 ] || rm -f "${tmp}"
    return "${rc}"
}

part_note()
{
    local tmp="$1" try="$2" got
    got="$(wc -c <"${tmp}" 2>/dev/null | tr -d '[:space:]' || true)"
    printf 'build-rpms: 取源中断（第 %s 轮），已得 %s 字节，续传\n' \
        "${try}" "${got:-0}" >&2
}

dl_seal()
{
    local tmp="$1" sum="$2" dst="$3" got
    if ! got="$(sum_of "${tmp}")"; then
        rm -f "${tmp}"
        die "${E_IO}" "sha256sum 失败: ${tmp}"
    fi
    if [ "${got}" != "${sum}" ]; then
        rm -f "${tmp}"
        die "${E_IO}" "源摘要不符: $(basename "${dst}") 期望 ${sum} 实得 ${got}"
    fi
    mv -f "${tmp}" "${dst}"
}

# src_urls URL —— 上游源的可尝试镜像序列。repo/mirrors.list 是仓库镜像根的
# 唯一声明处；源 URL 落在首个镜像根下时，同一相对路径依次映射到其余根，
# 让被限速的主源失败后能换镜像续传，摘要仍由配方钉住。
src_urls()
{
    local url="$1" root="" line rel
    printf '%s\n' "${url}"
    [ -f "${DISTRO_ROOT}/repo/mirrors.list" ] || return 0
    while IFS= read -r line; do
        case "${line}" in
        https://*) root="${line%/}"; break ;;
        esac
    done < "${DISTRO_ROOT}/repo/mirrors.list"
    [ -n "${root}" ] || return 0
    case "${url}" in
    "${root}/"*) ;;
    *) return 0 ;;
    esac
    rel="${url#"${root}/"}"
    while IFS= read -r line; do
        case "${line}" in
        https://*)
            line="${line%/}"
            [ "${line}" = "${root}" ] || printf '%s/%s\n' "${line}" "${rel}"
            ;;
        esac
    done < "${DISTRO_ROOT}/repo/mirrors.list"
}

dl_src()
{
    local url="$1" sum="$2" dst="$3" tmp try pick
    local -a urls=()
    if [ -f "${dst}" ] && digest_ok "${dst}" "${sum}"; then
        return 0
    fi
    need curl
    mkdir -p "$(dirname "${dst}")"
    tmp="$(dirname "${dst}")/.$(basename "${dst}").part.$$"
    rm -f "${tmp}"
    mapfile -t urls < <(src_urls "${url}")
    [ "${#urls[@]}" -gt 0 ] || urls=("${url}")
    try=0
    while [ "${try}" -lt "${SRC_TRIES}" ]; do
        pick="${urls[$((try % ${#urls[@]}))]}"
        try=$((try + 1))
        if dl_once "${pick}" "${tmp}"; then
            dl_seal "${tmp}" "${sum}" "${dst}"
            return 0
        fi
        part_note "${tmp}" "${try}"
        sleep "${SRC_DELAY}"
    done
    rm -f "${tmp}"
    die "${E_IO}" "下载源失败: $(basename "${dst}")（${url}，续传 ${SRC_TRIES} 轮未达）"
}

fetch_src()
{
    local name="$1" url="$2" sum="$3" dst
    check_src_url "$name" "$url"
    dst="$OUT_ABS/src-cache/$name"
    dl_src "$url" "$sum" "$dst"
    stage_src "$dst"
}

fetch_rpm()
{
    local member="$1" url="$2" sum="$3" rpm dir
    check_src_url "$member" "$url"
    rpm="$OUT_ABS/src-cache/$(basename "$url")"
    dl_src "$url" "$sum" "$rpm"
    need rpm2cpio
    need cpio
    dir="$WORK/extract/${member}.d"
    rm -rf "$dir"
    mkdir -p "$dir"
    if ! ( cd "$dir" && rpm2cpio "$rpm" | cpio -idm --quiet -- "$member" ); then
        die "${E_IO}" "从 src.rpm 取出成员失败: $member（$rpm）"
    fi
    if [ ! -f "$dir/$member" ]; then
        die "${E_IO}" "src.rpm 内不存在成员: $member"
    fi
    stage_src "$dir/$member"
}

make_bundle()
{
    local dir="$1" name="$2" dst="$TOPDIR/SOURCES/$2"
    need tar
    need gzip
    if ! tar -C "$(dirname "$dir")" \
        --sort=name --mtime="@${SOURCE_DATE_EPOCH}" \
        --owner=0 --group=0 --numeric-owner \
        --exclude=__pycache__ --exclude='*.pyc' \
        --exclude=target --exclude=.git \
        -cf - "$(basename "$dir")" | gzip -n > "$dst"; then
        rm -f "$dst"
        die "${E_IO}" "生成源归档失败: $name"
    fi
}

# fill_bundle MAP TEXT —— 归档声明两列（目录 名字）进关联数组，键是名字。
fill_bundle()
{
    local -n fb_map="$1"
    local fb_dir fb_name

    while read -r fb_dir fb_name; do
        [ -n "$fb_name" ] || continue
        # shellcheck disable=SC2034  # nameref 写入，shellcheck 不跟名字
        fb_map["$fb_name"]="$fb_dir"
    done <<< "$2"
}

# fill_map MAP TEXT —— 取件声明三列（名字 URL 摘要）进关联数组，值保留原文。
fill_map()
{
    local -n fm_map="$1"
    local fm_name fm_url fm_sum

    while read -r fm_name fm_url fm_sum; do
        [ -n "$fm_sum" ] || continue
        # shellcheck disable=SC2034  # nameref 写入，shellcheck 不跟名字
        fm_map["$fm_name"]="$fm_url $fm_sum"
    done <<< "$2"
}

# stage_one NAME —— 按声明优先级取件：本地归档、源码 URL、二进制 RPM、源码树。
# 三个映射与 base/spec 取自调用方的局部变量：它们由 stage_spec 构造，与这里
# 的判据同源；另立一层参数只会多出一处需要同步改的地方。
stage_one()
{
    local src="$1" name url sum file

    name="$(basename "$src")"
    if [ -n "${bundles[$name]:-}" ]; then
        make_bundle "${bundles[$name]}" "$name"
        return
    fi
    if [ -n "${urls[$name]:-}" ]; then
        read -r url sum <<< "${urls[$name]}"
        FETCHED+=("$sum $name")
        fetch_src "$name" "$url" "$sum"
        return
    fi
    if [ -n "${rpms[$name]:-}" ]; then
        read -r url sum <<< "${rpms[$name]}"
        FETCHED+=("$sum $name")
        fetch_rpm "$name" "$url" "$sum"
        return
    fi
    if ! file="$(find_src "$name" "$base" "${roots[@]}" "${SRC_DIRS[@]}" \
        "$DISTRO_ROOT")"; then
        die "${E_IO}" "找不到 Source: $name（$spec），用 --src-dir 指定"
    fi
    stage_src "$file"
}

stage_spec()
{
    local spec="$1" base stem log cfg name dir
    local -A bundles=()
    local -A urls=()
    local -A rpms=()
    local -a roots=()
    base="$(dirname "$spec")"
    stem="$(basename "${spec%.spec}")"
    log="$WORK/logs/${stem}.rpmspec.log"
    if ! rpmspec -P "$spec" > "$WORK/expanded/${stem}.spec" 2> "$log"; then
        log_tail "$log"
        die "${E_INVAL}" "rpmspec 展开失败: $spec（日志 ${log}）"
    fi
    if ! cfg="$(bundle_cfg "$spec" "$WORK/expanded/${stem}.spec")"; then
        die "${E_INVAL}" "源归档声明无效: $spec"
    fi
    fill_bundle bundles "$cfg"
    fill_map urls "$(url_cfg "$spec")"
    fill_map rpms "$(rpm_cfg "$spec")"
    while IFS= read -r dir; do
        roots+=("$dir")
    done < <(root_cfg "$spec")
    while IFS= read -r name; do
        stage_one "$name"
    done < <(source_names "$WORK/expanded/${stem}.spec")
}

lint_spec()
{
    local spec="$1" stem log
    if ! command -v rpmlint >/dev/null 2>&1; then
        printf '  跳过 rpmlint（未安装）: %s\n' "$(basename "$spec")"
        return 0
    fi
    stem="$(basename "${spec%.spec}")"
    log="$WORK/logs/${stem}.rpmlint.log"
    if ! rpmlint -i "$spec" > "$log" 2>&1; then
        log_tail "$log"
        die "${E_IO}" "rpmlint 未通过: $spec（日志 ${log}）"
    fi
}

prep_work()
{
    WORK="$OUT_ABS/work"
    TOPDIR="$WORK/rpmbuild"
    rm -rf "$WORK"
    mkdir -p "$TOPDIR"/{BUILD,BUILDROOT,RPMS,SOURCES,SPECS,SRPMS} \
        "$WORK/expanded" "$WORK/logs"
}

reset_out()
{
    # 产物目录按「本轮结果」解释：抬高 release 后旧 NEVRA 若留在原地，会
    # 一并进 build-manifest.txt 与 createrepo 元数据，且两条路径都不会报错。
    local dest="$OUT_ABS/RPMS/${ARCH}"
    rm -rf "$dest" "$OUT_ABS/build-manifest.txt"
    if [ "$REPO" -eq 1 ]; then
        rm -rf "$OUT_ABS/repo/${STREAM}/${ARCH}"
    fi
    mkdir -p "$dest"
}

build_one()
{
    local spec="$1" stem log def
    local -a defs=()
    stem="$(basename "${spec%.spec}")"
    log="$WORK/logs/${stem}.build.log"
    if [ -n "$DIST" ]; then
        defs+=(--define "dist ${DIST}")
    fi
    for def in "${DEFS[@]}"; do
        defs+=(--define "$def")
    done
    if [ "$NODEPS" -eq 1 ]; then
        defs+=(--nodeps)
    fi
    if ! rpmbuild -bb "$spec" \
        --define "_topdir ${TOPDIR}" \
        --define "_sourcedir ${TOPDIR}/SOURCES" \
        --define "_builddir ${TOPDIR}/BUILD" \
        --define "_buildrootdir ${TOPDIR}/BUILDROOT" \
        --define "_rpmdir ${TOPDIR}/RPMS" \
        --target "${ARCH}" \
        "${defs[@]}" > "$log" 2>&1; then
        log_tail "$log"
        die "${E_IO}" "构建失败: ${stem}（日志 ${log}）"
    fi
}

collect_rpms()
{
    local file dest="$OUT_ABS/RPMS/${ARCH}"
    mkdir -p "$dest"
    while IFS= read -r file; do
        cp -p "$file" "$dest/"
    done < <(find "$TOPDIR/RPMS" -type f -name '*.rpm' | sort)
    if [ -z "$(find "$dest" -type f -name '*.rpm' -print -quit)" ]; then
        die "${E_IO}" "构建未产出任何 RPM: ${dest}"
    fi
}

sum_of()
{
    local sum rest
    read -r sum rest < <(sha256sum "$1") || return 1
    printf '%s\n' "$sum"
}

man_head()
{
    local def

    printf '# AirymaxOS RPM build manifest\n'
    printf 'stage=rpm\n'
    printf 'arch=%s\n' "$ARCH"
    # 时刻与耗时只作台账，不参与可复现性比较：可复现指纹仍是 build_id
    # 与 source_date_epoch。有了这一段，预算才有实测依据（见
    # ci/gates/build-budget.sh），否则一轮变慢只能靠事故去发现。
    printf 'started_at=%s\n' "$START_AT"
    printf 'finished_at=%s\n' "$1"
    printf 'elapsed_s=%d\n' "$2"
    printf 'source_date_epoch=%s\n' "$SOURCE_DATE_EPOCH"
    if [ -n "$DIST" ]; then
        printf 'dist=%s\n' "$DIST"
    fi
    printf 'build_id=%s\n' "$BUILD_ID"
    for def in "${DEFS[@]}"; do
        printf 'define=%s\n' "$def"
    done
}

man_specs()
{
    local file sum

    while IFS= read -r file; do
        sum="$(sum_of "$file")" ||
            die "${E_IO}" "sha256sum 失败: $file"
        printf 'spec %s %s\n' "$sum" "$(basename "$file")"
    done < <(printf '%s\n' "${SPECS[@]}" | sort)
}

# 按 URL 取源的条目把摘要写进清单：发布后回答「这一版取了哪个上游
# tarball」不必回读配方注释，摘要与配方声明也在此对上同一行。
man_src()
{
    local file

    [ "${#FETCHED[@]}" -gt 0 ] || return 0
    while IFS= read -r file; do
        printf 'src %s\n' "$file"
    done < <(printf '%s\n' "${FETCHED[@]}" | sort -u)
}

man_rpms()
{
    local file rel sum

    while IFS= read -r file; do
        rel="${file#"$OUT_ABS"/}"
        sum="$(sum_of "$file")" ||
            die "${E_IO}" "sha256sum 失败: $file"
        printf 'rpm %s %s\n' "$sum" "$rel"
    done < <(find "$OUT_ABS/RPMS" -type f -name '*.rpm' | sort)
}

write_manifest()
{
    local manifest="$OUT_ABS/build-manifest.txt" end_at end

    end="$(date -u +%s)"
    end_at="$(date -u -d "@${end}" +%Y-%m-%dT%H:%M:%SZ)"
    {
        man_head "$end_at" "$((end - START_EPOCH))"
        man_specs
        man_src
        man_rpms
    } > "$manifest"
}

check_repo()
{
    if [ "$REPO" -ne 1 ]; then
        return 0
    fi
    case "$STREAM" in
    BaseOS|AppStream|updates) ;;
    *) die "${E_INVAL}" "--stream 非法: $STREAM" ;;
    esac
    if [ -z "$GPG_KEY" ]; then
        die "${E_INVAL}" "--repo 需要 --gpg-key（客户端 repo_gpgcheck=1）"
    fi
}

make_repo()
{
    local dest="$OUT_ABS/repo/${STREAM}/${ARCH}" log
    log="$WORK/logs/createrepo.log"
    need createrepo_c
    need gpg
    mkdir -p "$dest"
    cp -p "$OUT_ABS/RPMS/${ARCH}/"*.rpm "$dest/"
    if ! createrepo_c --update "$dest" > "$log" 2>&1; then
        die "${E_IO}" "createrepo_c 失败（日志 ${log}）"
    fi
    if [ ! -f "$dest/repodata/repomd.xml" ]; then
        die "${E_IO}" "仓库元数据缺失: ${dest}/repodata/repomd.xml"
    fi
    if ! gpg --batch --yes --armor --detach-sign --local-user "$GPG_KEY" \
        --output "$dest/repodata/repomd.xml.asc" \
        "$dest/repodata/repomd.xml" > "$log" 2>&1; then
        die "${E_PERM}" "仓库元数据签名失败（密钥 ${GPG_KEY}，日志 ${log}）"
    fi
    printf '仓库: %s\n' "$dest"
}

main()
{
    local spec
    parse_args "$@"
    START_EPOCH="$(date -u +%s)"
    START_AT="$(date -u -d "@${START_EPOCH}" +%Y-%m-%dT%H:%M:%SZ)"
    check_out
    check_arch
    check_jobs
    check_repo
    collect_specs
    uniq_specs
    set_build_id
    set_release
    need rpmbuild
    need rpmspec
    need sha256sum
    export SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-1468923400}"
    export TZ=UTC LANG=C.UTF-8 LC_ALL=C.UTF-8
    export MAKEFLAGS="-j${JOBS} --no-print-directory"
    prep_work
    reset_out
    printf '构建 %d 个配方 → %s（%s）\n' "${#SPECS[@]}" "$OUT_ABS" "$ARCH"
    for spec in "${SPECS[@]}"; do
        lint_spec "$spec"
        stage_spec "$spec"
    done
    for spec in "${SPECS[@]}"; do
        build_one "$spec"
    done
    collect_rpms
    if [ "$REPO" -eq 1 ]; then
        make_repo
    fi
    write_manifest
    printf '产物: %s\n' "$OUT_ABS/RPMS/${ARCH}"
    printf '清单: %s\n' "$OUT_ABS/build-manifest.txt"
}

main "$@"
