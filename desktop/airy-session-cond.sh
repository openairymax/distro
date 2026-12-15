#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later OR Apache-2.0
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# airy-session-cond.sh — lightdm 与桌面就绪探针的启动前置判据
#
# 用法: airy-session-cond.sh <期望会话> [单元名]
# 退出码: 0 允许启动；1 本次开机选了另一种会话或已有会话在跑；2 参数非法。
#
# 由三处 ExecCondition 调用：lightdm.service、airymax-desktop-ready.service
# 与 airy-session-choice.service。前两处只比对 `desired`：与本单元期望的
# 会话不一致就跳过；文件缺失、不可读或为空一律放行，选择器还没写结论（或
# 这台机器没有选择器）时，桌面链路必须保持 0.0.4 的行为，不能因为新加的
# 前置判据把开机锁死。
#
# 选择器传 `idle`：它只在 `boot-tui` 与 `lightdm` 都未运行时才允许启动。
# 升级路径的 %posttrans 会 enable --now 重放整份 boot-set，选择器于是在
# 运行中的机器上被拉起；它与 boot-tui 同占 tty1，两个读者同时改终端属性，
# boot-tui 的 tcsetattr 以 EIO 失败并按 unavailable (tty) 退出，屏幕落到
# getty。开机路径上两个会话都还没起，判据自然成立；运行期重放则被挡下。
#
# 跳过时打印一行带单元名的 journal 记录。systemd 会把消息归到调用它的单元
# 名下，但串口收集器只读文本，单元名必须在行内。
#
# SSoT: 0.0.5 方案 §14.1。
# ===========================================================================
set -u

# 显式环境变量优先于配置文件：打包期校验与调用方用环境覆盖状态目录，先记下
# 覆盖值，避免已安装机器上的配置把它冲掉。
_env_dir="${AIRY_SESSION_DIR:-}"
CONF=/etc/airymaxos/session.conf
# shellcheck disable=SC1090
[ -r "${CONF}" ] && . "${CONF}"
DIR="${_env_dir:-${AIRY_SESSION_DIR:-/run/airymaxos/session}}"

want="${1:-}"
unit="${2:-session}"
case "${want}" in
    gui|tui) ;;
    idle)
        for live in boot-tui.service lightdm.service; do
            if systemctl is-active --quiet "${live}"; then
                printf 'AIRYMAX-SESSION-SKIP unit=%s live=%s\n' \
                    "${unit}" "${live}" >&2
                exit 1
            fi
        done
        exit 0
        ;;
    *)
        printf 'AIRYMAX-SESSION-COND invalid=%s\n' "${want}" >&2
        exit 2
        ;;
esac

cur=""
if [ -r "${DIR}/desired" ]; then
    cur="$(sed -n '1p' "${DIR}/desired" 2>/dev/null)"
fi

if [ -n "${cur}" ] && [ "${cur}" != "${want}" ]; then
    printf 'AIRYMAX-SESSION-SKIP unit=%s desired=%s\n' "${unit}" "${cur}" >&2
    exit 1
fi
exit 0
