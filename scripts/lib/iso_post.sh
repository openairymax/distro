#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later OR Apache-2.0
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# iso_post.sh — ISO 后处理与产物契约校验（被构建驱动 source）
#
# mkksiso 只负责替换内核参数并追加快照，不负责产品契约；契约校验与
# 校验块注入必须在 ISO 落地之后独立完成。站点派生（注入站点 kickstart）
# 与主线构建共用同一套后处理，否则派生介质会漏掉校验块而让默认菜单的
# rd.live.check 误报介质损坏，或漏掉 isohybrid 对齐而让 USB 盘方式静默
# 不引导。
#
# 调用约定：所有函数显式接收参数，不读调用方全局变量；成功返回 0，
# 失败返回非零并已向 stderr 写出具体原因，由调用方决定退出码。诊断统一
# 以 iso-post: 开头，便于在 CI 日志中定位。
#
# 处理顺序不可调换：isohybrid 对齐会改写前 64 KiB 的分区表扇区，先注入
# 校验块会把改写后的字节算进旧摘要，rd.live.check 因而必然失败。
#
# 几何修复（iso_post_fix）必须排在 hybrid 之前且无条件执行：mkksiso 本身
# 就以 xorriso 重排镜像，无需品牌化也已经让 El Torito 逻辑块号前移，而
# MBR/GPT 仍是旧扇区号。此前只在品牌化确实写回时才修复，品牌化已合规
# （返回 77）的镜像会带着超界的旧分区表通过后续校验（run 41086804840：
# MBR 起始扇区 1837799 超出可读块 1836864），USB 盘方式引导静默失败。
# 修复是幂等的：三元已一致时 --sync 直接判定 ok 而不改字节。iso_cfg_brand
# 返回 77 只表示引导配置与介质元数据都已合规、无需重新打包。
#
# 除 grub.cfg/isolinux.cfg 外，同一流程还覆盖 .treeinfo（anaconda 的安装源
# 产品名）、.discinfo（介质自述里的发行版名）与 isolinux/boot.msg。三者是
# 数据文件，不走 inst.ks 断言，但回读后必须与写出的文件逐字节一致，并再次
# 满足品牌化幂等（退出码 3）。
# ===========================================================================

ISO_POST_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)"

iso_post_log()
{
    printf 'iso-post: %s\n' "$*" >&2
}

# iso_xor <iso> <path> <dest> <log>
# xorriso 对已存在的目标返回 SORRY（rc=32）但内容完整，故以落地文件为准。
iso_xor()
{
    local iso="$1" path="$2" dest="$3" log="$4"
    rm -f "${dest}"
    xorriso -osirrox on -indev "${iso}" -extract "${path}" "${dest}" \
        >>"${log}" 2>&1 || true
    [ -s "${dest}" ]
}

# iso_volid <iso> — 从主卷描述符（LBA 16 偏移 40）取 32 字节卷标。
iso_volid()
{
    local iso="$1" value
    value="$(dd if="${iso}" bs=2048 skip=16 count=1 2>/dev/null |
        dd bs=1 skip=40 count=32 2>/dev/null |
        tr -d '\000' | sed 's/[[:space:]]*$//')" || return 1
    [ -n "${value}" ] || return 1
    printf '%s\n' "${value}"
}

# iso_cfg_check <cfg> <name> <volid>
iso_cfg_stage2()
{
    local cfg="$1" name="$2" volid="$3" arg

    while IFS= read -r arg; do
        case "${arg}" in
        *"LABEL=${volid}"*) ;;
        *)
            iso_post_log "${name} 的 ${arg} 与卷标 ${volid} 不一致"
            return 1
            ;;
        esac
    done < <(grep -Eo 'inst[.]stage2=[^[:space:]]+' "${cfg}" || true)
}

iso_cfg_check()
{
    local cfg="$1" name="$2" volid="$3"

    if ! grep -Eq 'inst[.]ks=[^[:space:]]+' "${cfg}"; then
        iso_post_log "引导配置 ${name} 未注入 inst.ks"
        return 1
    fi
    if ! grep -Eq "(^|[^A-Za-z0-9_.-])LABEL=${volid}([^A-Za-z0-9_.-]|\$)" \
        "${cfg}"; then
        iso_post_log "引导配置 ${name} 未引用卷标 ${volid}"
        return 1
    fi
    iso_cfg_stage2 "${cfg}" "${name}" "${volid}" || return 1
}

# iso_post_ks <iso> <ks> <work>
iso_post_ks()
{
    local iso="$1" ks="$2" work="$3" got
    got="${work}/post/ks.cfg"
    mkdir -p "${work}/post"
    if ! iso_xor "${iso}" /ks.cfg "${got}" "${work}/logs/xorriso.log"; then
        iso_post_log "ISO 内缺少 /ks.cfg: ${iso}"
        return 1
    fi
    if ! cmp -s "${ks}" "${got}"; then
        iso_post_log "ISO 内 kickstart 与源文件不一致: ${ks}"
        return 1
    fi
    return 0
}

# iso_post_cfg <iso> <volid> <work>
iso_post_cfg()
{
    local iso="$1" volid="$2" work="$3"
    local cfg path dest found=0
    mkdir -p "${work}/post"
    for cfg in isolinux/isolinux.cfg EFI/BOOT/grub.cfg; do
        path="/${cfg}"
        dest="${work}/post/cfg.$(basename "${cfg}")"
        if iso_xor "${iso}" "${path}" "${dest}" \
            "${work}/logs/xorriso.log"; then
            found=1
            iso_cfg_check "${dest}" "${cfg}" "${volid}" || return 1
        fi
    done
    if [ "${found}" -ne 1 ]; then
        iso_post_log "ISO 内未找到 BIOS/UEFI 引导配置: ${iso}"
        return 1
    fi
    return 0
}

# iso_xor_put <iso> <work> <src>|<path> ...
# 所有替换项一次写完。用 -map 而不是 -update：-update 按 mtime 判断是否
# 覆盖，提取出的配置副本与镜像内文件同名同尺寸时会被静默跳过，改写就不会
# 进入镜像。xorriso 要求输入输出是不同文件，故先写临时镜像，成功后再覆盖
# 回原路径。
#
# 必须合并成一次：每次 -map 都要重打包整份镜像，而重打包会让镜像缩短若干
# 扇区（run 41083814240：1837800 → 1836832 扇区），旧 MBR/GPT 仍描述原几何。
# 逐个文件写回时，第二个文件面对的就是这份中间态镜像，xorriso 读备份 GPT 头
# 时命中「起始地址超出可读块数」的 SORRY 并以 32 退出，品牌化就地失败；
# 单次写回的输入是未改写的原镜像，不存在这段中间态，同时省掉一遍 3.6 GB
# 整镜像读写。
iso_xor_put()
{
    local iso="$1" work="$2" pair
    local tmp="${work}/post/put.iso" log="${work}/logs/xorriso-put.log"
    local -a maps=()
    shift 2
    for pair in "$@"; do
        maps+=(-map "${pair%%|*}" "${pair#*|}")
    done
    rm -f "${tmp}"
    if ! xorriso -indev "${iso}" -outdev "${tmp}" \
        -boot_image any keep "${maps[@]}" >>"${log}" 2>&1; then
        iso_post_log "xorriso 写回失败（日志 ${log}）"
        return 1
    fi
    if [ ! -s "${tmp}" ]; then
        iso_post_log "xorriso 未产出镜像（日志 ${log}）"
        return 1
    fi
    mv -f "${tmp}" "${iso}"
}

# iso_cfg_verify <iso> <src> <cfg> <product> <variant> <work>
# 回读新镜像并逐字节比对，再对回读副本跑一次 cfg_brand 断言幂等（返回 3）。
iso_cfg_verify()
{
    local iso="$1" src="$2" cfg="$3" product="$4" variant="$5"
    local work="$6" rc=0 got
    got="${work}/post/verify.$(basename "${cfg}")"
    rm -f "${got}"
    if ! iso_xor "${iso}" "/${cfg}" "${got}" "${work}/logs/xorriso.log"; then
        iso_post_log "无法回读 ${cfg}"
        return 1
    fi
    if ! cmp -s "${src}" "${got}"; then
        iso_post_log "回读的 ${cfg} 与改写文件不一致"
        return 1
    fi
    python3 "${ISO_POST_ROOT}/tools/cfg_brand.py" --product "${product}" \
        --variant "${variant}" --arch "${ISO_POST_ARCH}" "${got}" \
        >/dev/null 2>&1 || rc=$?
    if [ "${rc}" -ne 3 ]; then
        iso_post_log "回读的 ${cfg} 未达到幂等（退出码 ${rc}）"
        return 1
    fi
}

# cfg_brand_prep <iso> <product> <variant> <work> <cfg> <src>
# 抽出一个引导配置并就地品牌化，返回 cfg_brand.py 的退出码；提取失败按
# 「无需改写」返回 3（例如该配置不在镜像里）。
cfg_brand_prep()
{
    local iso="$1" product="$2" variant="$3" work="$4" cfg="$5" src="$6"
    local log="${work}/logs/cfg_brand.log" rc=0

    rm -f "${src}" "${log}"
    iso_xor "${iso}" "/${cfg}" "${src}" "${work}/logs/xorriso.log" \
        || return 3
    python3 "${ISO_POST_ROOT}/tools/cfg_brand.py" \
        --product "${product}" --variant "${variant}" \
        --arch "${ISO_POST_ARCH}" "${src}" \
        >"${log}" 2>&1 || rc=$?
    if [ -s "${log}" ]; then
        sed 's/^/  /' "${log}" >&2
    fi
    return "${rc}"
}

# iso_cfg_brand <iso> <product> <variant> <work>
# 先全部提取并改写，再一次性写回，最后逐个回读复核。写回必须合并成一次：
# 每次写回都会重打包并让镜像缩短，旧 GPT 指向旧几何，第二次写回读中间态
# 镜像即失败（详见 iso_xor_put）。两个数组同序对应：puts 带前导斜杠用于
# 写回定位，verifies 保留镜像内相对路径用于回读断言。
# variant 为空时不改介质自述里的产品变体（站点派生等无剖面信息的调用方）。
# 返回 0 至少改写一个引导配置；77 全部已合规无需重新打包；1 失败。
brand_one()
{
    local iso="$1" product="$2" variant="$3" work="$4" cfg="$5"
    local src="$6" rc=0

    cfg_brand_prep "${iso}" "${product}" "${variant}" "${work}" \
        "${cfg}" "${src}" || rc=$?
    case "${rc}" in
    0) return 0 ;;
    3) return 3 ;;
    esac
    iso_post_log "引导配置 ${cfg} 品牌化失败（退出码 ${rc}）"
    return 1
}

brand_prep_all()
{
    local iso="$1" product="$2" variant="$3" work="$4"
    local cfg name src rc=0

    for cfg in EFI/BOOT/grub.cfg isolinux/isolinux.cfg .treeinfo \
        .discinfo isolinux/boot.msg; do
        name="$(basename "${cfg}")"
        src="${work}/post/${name}"
        brand_one "${iso}" "${product}" "${variant}" "${work}" \
            "${cfg}" "${src}" || rc=$?
        if [ "${rc}" -eq 0 ]; then
            printf '%s|%s\n' "${src}" "${cfg}"
        elif [ "${rc}" -ne 3 ]; then
            return 1
        fi
        rc=0
    done
    return 0
}

brand_check_all()
{
    local iso="$1" product="$2" variant="$3" work="$4" item
    shift 4
    for item in "$@"; do
        iso_cfg_verify "${iso}" "${item%%|*}" "${item#*|}" \
            "${product}" "${variant}" "${work}" || return 1
    done
}

brand_fill()
{
    local list="$1" item cfg
    local -n puts_ref="$2" ver_ref="$3"
    local -a got=()

    mapfile -t got <"${list}"
    if [ "${#got[@]}" -eq 0 ]; then
        return 77
    fi
    for item in "${got[@]}"; do
        cfg="${item#*|}"
        puts_ref+=("${item%%|*}|/${cfg}")
        ver_ref+=("${item%%|*}|${cfg}")
    done
}

iso_cfg_brand()
{
    local iso="$1" product="$2" variant="$3" work="$4"
    local list
    local -a puts=() verifies=()
    mkdir -p "${work}/post" "${work}/logs"
    list="${work}/post/brand.list"
    brand_prep_all "${iso}" "${product}" "${variant}" "${work}" \
        >"${list}" || return 1
    brand_fill "${list}" puts verifies || return $?
    iso_xor_put "${iso}" "${work}" "${puts[@]}" || return 1
    brand_check_all "${iso}" "${product}" "${variant}" "${work}" \
        "${verifies[@]}" || return 1
    return 0
}

# iso_post_hybrid <iso> <work>
iso_post_hybrid()
{
    local iso="$1" work="$2" rc=0
    # log 必须另起一行：同一条 local 里 ${work} 还没有赋值，日志会落到
    # /logs/isohybrid.log 而被重定向失败挡住，检查根本不会执行。
    local log="${work}/logs/isohybrid.log"
    python3 "${ISO_POST_ROOT}/tools/isohybrid_sync.py" --check "${iso}" \
        >"${log}" 2>&1 || rc=$?
    case "${rc}" in
    0) return 0 ;;
    77)
        iso_post_log "跳过 isohybrid 一致性检查（非 El Torito 镜像）"
        return 0
        ;;
    esac
    sed 's/^/  /' "${log}" >&2
    iso_post_log "isohybrid 自洽性检查失败（分区表/BIOS 引导表）: ${iso}"
    return 1
}

# iso_post_fix <iso> <work>
# 重新打包会把 El Torito 条目的逻辑块号前移，而 MBR/GPT 仍是旧扇区号，
# isolinux 的 boot info table 也仍记着旧块号。前者让固件按分区表找到垃圾，
# 后者让 isolinux 找不到自己的配置，两个缺陷都只在引导时暴露，检查手段
# 只能来自介质静态解析。重打包不只发生在品牌化：mkksiso 与站点派生同样
# 如此，故本步不看调用方是否改写过配置，一律按 El Torito 真值对齐一次，
# 再由 hybrid 复核。
iso_post_fix()
{
    local iso="$1" work="$2" rc=0 note=""
    local log="${work}/logs/isohybrid.log"
    python3 "${ISO_POST_ROOT}/tools/isohybrid_sync.py" --sync "${iso}" \
        >"${log}" 2>&1 || rc=$?
    case "${rc}" in
    0)
        # 把「改了什么」写进构建日志：只报成功无法区分「本来就一致」与
        # 「刚才修正了」，事后复盘引导故障时这条记录就是唯一凭据。
        # 纯 UEFI 介质（无分区表）单列，避免被读成「本来就一致」。
        note="$(sed -n -e 's/^sync: //p' \
            -e 's/^status: uefi-only$/uefi-only (no partition table)/p' \
            "${log}" | tail -n 1)"
        iso_post_log "isohybrid ${note:-already consistent}"
        return 0
        ;;
    77)
        iso_post_log "跳过 isohybrid 对齐（非 El Torito 镜像）"
        return 0
        ;;
    esac
    sed 's/^/  /' "${log}" >&2
    iso_post_log "isohybrid 对齐失败: ${iso}"
    return 1
}

# iso_post_md5 <iso> <work>
iso_post_md5()
{
    local iso="$1" work="$2"
    # mkksiso 沿用底座 PVD 的应用数据区，其中仍是底座镜像的校验记录；
    # 该记录对新镜像已失效，必须覆盖，否则 implantisomd5 拒绝写入。
    if ! implantisomd5 --force "${iso}" \
        >"${work}/logs/implantisomd5.log" 2>&1; then
        iso_post_log "implantisomd5 失败（日志 ${work}/logs/implantisomd5.log）"
        return 1
    fi
    if ! checkisomd5 --md5sumonly "${iso}" \
        >"${work}/logs/checkisomd5.log" 2>&1; then
        iso_post_log "checkisomd5 复核失败（日志 ${work}/logs/checkisomd5.log）"
        return 1
    fi
    return 0
}

# iso_post_opts [--no-md5] [--product NAME] [--variant NAME]
# 选项解析到 ISO_POST_MD5 / ISO_POST_PRODUCT / ISO_POST_VARIANT；未知选项
# 与缺参在此报错。
iso_set_opt()
{
    case "$1" in
    --product) ISO_POST_PRODUCT="$2" ;;
    --variant) ISO_POST_VARIANT="$2" ;;
    --arch) ISO_POST_ARCH="$2" ;;
    esac
}

iso_post_opts()
{
    local opt
    ISO_POST_MD5=1
    ISO_POST_PRODUCT=""
    ISO_POST_VARIANT=""
    ISO_POST_ARCH="x86_64"
    while [ $# -gt 0 ]; do
        opt="$1"
        case "${opt}" in
        --no-md5) ISO_POST_MD5=0; shift ;;
        --product|--variant|--arch)
            if [ $# -lt 2 ]; then
                iso_post_log "${opt} 缺少参数"
                return 1
            fi
            iso_set_opt "$opt" "$2"
            shift 2
            ;;
        '') shift ;;
        *)
            iso_post_log "未知选项: ${opt}"
            return 1
            ;;
        esac
    done
}

# iso_post_id <iso> <volid>
# 卷标在打包后必须与调用方声明的一致：写错的卷标会让现场按标签找介质失败。
iso_post_id()
{
    local got
    got="$(iso_volid "$1")" || {
        iso_post_log "无法读取卷标: $1"
        return 1
    }
    if [ "${got}" != "$2" ]; then
        iso_post_log "卷标不符：期望 $2，实际 ${got}"
        return 1
    fi
}

# iso_post_brand <iso> <work>
# 品牌化可跳过（77）：底座不含品牌位时不阻断发布。
iso_post_brand()
{
    local rc=0
    iso_cfg_brand "$1" "$ISO_POST_PRODUCT" "$ISO_POST_VARIANT" "$2" || rc=$?
    if [ "${rc}" -ne 0 ] && [ "${rc}" -ne 77 ]; then
        return 1
    fi
    return 0
}

# iso_post_scan <iso> <ks> <volid> <work>
# 只读契约：介质自述、kickstart 与引导配置三者必须与调用方声明一致。
# 这些检查不改字节，先做是为了让「打包错了」在第一次改写前就暴露，
# 避免把时间花在重写一份注定不合格的镜像上。
iso_post_scan()
{
    local iso="$1" ks="$2" volid="$3" work="$4"
    iso_post_id "${iso}" "${volid}" || return 1
    iso_post_ks "${iso}" "${ks}" "${work}" || return 1
    iso_post_cfg "${iso}" "${volid}" "${work}" || return 1
}

# iso_post_seal <iso> <work>
# 改写阶段，顺序即语义：品牌化会重打包镜像，几何修复必须紧跟其后，
# hybrid 只做复核，校验块最后写入（见文件头「处理顺序不可调换」）。
post_brand()
{
    [ -n "${ISO_POST_PRODUCT}" ] || return 0
    iso_post_brand "$1" "$2"
}

post_md5()
{
    [ "${ISO_POST_MD5}" -eq 1 ] || return 0
    iso_post_md5 "$1" "$2"
}

iso_post_seal()
{
    post_brand "$1" "$2" || return 1
    iso_post_fix "$1" "$2" || return 1
    iso_post_hybrid "$1" "$2" || return 1
    post_md5 "$1" "$2" || return 1
}

# iso_post <iso> <ks> <volid> <work> [--no-md5] [--product NAME] [--variant NAME]
iso_post()
{
    local iso="$1" ks="$2" volid="$3" work="$4"
    shift 4
    iso_post_opts "$@" || return 1
    mkdir -p "${work}/logs" "${work}/post"
    iso_post_scan "${iso}" "${ks}" "${volid}" "${work}" || return 1
    iso_post_seal "${iso}" "${work}"
}
