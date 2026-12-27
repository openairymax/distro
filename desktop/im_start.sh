#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later OR Apache-2.0
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# im_start.sh — 会话输入法启动与全局引擎确认
#
# 部署：airymaxos-release 包安装到 /usr/lib/airymaxos/desktop/。
# 入口：/etc/xdg/autostart/airymax-input-method.desktop。
#
# ukui-session 在会话早期拉起本脚本。验收轮 52044159474 的 aarch64 USB 腿
# 实测：TCG 仿真下 systemd userspace 启动耗时 11 分 11 秒，全局引擎为空；
# 52070992524 的 aarch64 CD-ROM 腿首启 kdump initramfs 重建叠加 18 的负载，
# 守护进程在总线上而引擎 300 秒后才落位，旧脚本 60+30 秒窗口先打印
# status=failed，随后又用 -r 替换了本来正常的守护进程，诊断结论与实际相反。
#
# 这里把启动与确认收敛到一处：守护进程不在时才拉起（不替换已有进程），按
# 墙钟等待全局引擎，期间每 60 秒留一条 waiting 进度；超时后按 gschema
# override 的 preload-engines 首项显式设置并等待生效。只有守护进程确实退出
# 才重拉一次；仍不成立时在结论行标明 daemon=up/down，安装现场可按
# journalctl -t airymax-im 判断是引擎未注册还是守护进程缺席。不覆盖用户
# 已选定的引擎。
# ===========================================================================
set -u

readonly IME_WAIT="${AIRYMAX_IM_WAIT:-420}"
readonly RETRY_WAIT="${AIRYMAX_IM_RETRY:-30}"

engine() {
    timeout 15 ibus engine 2>/dev/null
}

sel_engine() {
    timeout 10 gsettings get org.freedesktop.ibus.general preload-engines \
        2>/dev/null | sed -n "s/^[^']*'\\([^']*\\)'.*/\\1/p" | head -n 1
}

note() {
    printf 'AIRYMAX-IM %s\n' "$*"
    if command -v logger >/dev/null 2>&1; then
        logger -t airymax-im "AIRYMAX-IM $*" 2>/dev/null || :
    fi
}

daemon_up() {
    pgrep -x ibus-daemon >/dev/null 2>&1
}

wait_up() {
    local limit="$1" mark=60

    SECONDS=0
    while :; do
        [ -n "$(engine)" ] && return 0
        [ "${SECONDS}" -ge "${limit}" ] && return 1
        if [ "${SECONDS}" -ge "${mark}" ]; then
            note "status=waiting elapsed=${SECONDS}"
            mark=$((mark + 60))
        fi
        sleep 1
    done
}

use_engine() {
    local name

    name="$(sel_engine)"
    [ -n "${name}" ] || return 1
    timeout 10 ibus engine "${name}" >/dev/null 2>&1 || return 1
    wait_up 15
}

start_daemon() {
    daemon_up && return 0
    ibus-daemon -dx >/dev/null 2>&1 || :
}

main() {
    command -v ibus-daemon >/dev/null 2>&1 || {
        note "status=absent"
        return 0
    }
    start_daemon
    if wait_up "${IME_WAIT}"; then
        note "status=ready engine=$(engine)"
        return 0
    fi
    if use_engine; then
        note "status=fallback engine=$(engine)"
        return 0
    fi
    if daemon_up; then
        note "status=failed daemon=up"
        return 0
    fi
    note "status=retry daemon=down"
    start_daemon
    if wait_up "${RETRY_WAIT}"; then
        note "status=retry-ready engine=$(engine)"
        return 0
    fi
    if use_engine; then
        note "status=retry-fallback engine=$(engine)"
        return 0
    fi
    note "status=failed daemon=down"
    return 0
}

main "$@"
