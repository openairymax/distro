#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later OR Apache-2.0
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# cli.sh — 构建驱动的命令行边界
#
# 退出码含义、缺工具、缺参数、卷标合法性与摘要读取是所有构建驱动共用的
# 边界判定。此前每个驱动各写一份：同一个失败在不同脚本里给出不同退出码，
# 卷标规则改动要在多处同步。这里收敛成一份，驱动只保留各自的参数语义。
#
# 用法: CLI_TAG=build-iso
#       . "${DISTRO_ROOT}/scripts/lib/cli.sh"
#
# CLI_TAG 是报告前缀，由调用脚本在 source 前给出；缺省取脚本名去后缀，
# 使本库被单独执行时也能给出可读的错误行。
# ===========================================================================

# shellcheck disable=SC2034  # 退出码由调用脚本在 source 后使用
readonly E_EXIST=2 E_INVAL=5 E_IO=6 E_NOSUP=11 E_PERM=12

CLI_TAG="${CLI_TAG:-${0##*/}}"
CLI_TAG="${CLI_TAG%.sh}"
readonly CLI_TAG

die()
{
    local code="$1"
    shift
    printf '%s: %s\n' "${CLI_TAG}" "$*" >&2
    exit "${code}"
}

need()
{
    command -v "$1" >/dev/null 2>&1 ||
        die "${E_NOSUP}" "缺少镜像构建工具: $1"
}

optarg()
{
    [ "$2" -ge 2 ] || die "${E_INVAL}" "$1 缺少参数"
}

volid_check()
{
    case "$VOLID" in
    ''|*[!A-Z0-9._-]*)
        die "${E_INVAL}" "卷标只允许大写字母、数字与 ._-: ${VOLID}"
        ;;
    esac
    if [ "${#VOLID}" -gt 32 ]; then
        die "${E_INVAL}" "卷标超过 ISO 9660 上限 32 字节: ${VOLID}"
    fi
}

sum_of()
{
    local sum rest
    read -r sum rest < <(sha256sum "$1") || return 1
    printf '%s\n' "$sum"
}
