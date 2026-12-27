#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later OR Apache-2.0
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# im_start.sh — 会话输入法启动与全局引擎兜底
#
# 部署：airymaxos-release 包安装到 /usr/lib/airymaxos/desktop/。
# 入口：/etc/xdg/autostart/airymax-input-method.desktop。
#
# ukui-session 在会话早期拉起本脚本（原先直接执行 ibus-daemon -drx）。验收轮
# 52044159474 的 aarch64 USB 腿实测：TCG 仿真下 systemd userspace 启动耗时
# 11 分 11 秒，ibus-daemon 在冒烟探针前已运行数分钟，`ibus engine` 仍报错
# （全局引擎为空，同镜像其余四条腿 4–8 秒即就绪）。守护进程在跑而全局引擎
# 为空，用户看到的是「输入法不可用」，把探针窗口再拉长也修不了根因。
#
# 这里把启动与确认收敛到一处：拉起守护进程，在窗口内等待全局引擎就绪；
# 仍为空则按 gschema override 的 preload-engines 首项显式设置并等待生效；
# 仍失败则用 -r 重启一次守护进程后重试。只在全局引擎为空时兜底，不覆盖
# 用户已选定的引擎；每步都在 journal 留下 AIRYMAX-IM 结论行，装机现场卡住
# 时可直接按 journalctl -t airymax-im 定界。
# ===========================================================================
set -u

readonly IME_WAIT="${AIRYMAX_IM_WAIT:-60}"
readonly RETRY_WAIT="${AIRYMAX_IM_RETRY:-30}"

engine() {
    timeout 5 ibus engine 2>/dev/null
}

sel_engine() {
    timeout 5 gsettings get org.freedesktop.ibus.general preload-engines \
        2>/dev/null | sed -n "s/^[^']*'\\([^']*\\)'.*/\\1/p" | head -n 1
}

note() {
    printf 'AIRYMAX-IM %s\n' "$*"
    if command -v logger >/dev/null 2>&1; then
        logger -t airymax-im "AIRYMAX-IM $*" 2>/dev/null || :
    fi
}

wait_up() {
    local limit="$1"

    SECONDS=0
    until [ -n "$(engine)" ]; do
        [ "${SECONDS}" -ge "${limit}" ] && return 1
        sleep 1
    done
}

use_engine() {
    local name

    name="$(sel_engine)"
    [ -n "${name}" ] || return 1
    timeout 8 ibus engine "${name}" >/dev/null 2>&1 || return 1
    wait_up 10
}

start_daemon() {
    ibus-daemon -drx >/dev/null 2>&1 || :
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
    note "status=retry"
    start_daemon
    if wait_up "${RETRY_WAIT}"; then
        note "status=retry-ready engine=$(engine)"
        return 0
    fi
    if use_engine; then
        note "status=retry-fallback engine=$(engine)"
        return 0
    fi
    note "status=failed"
    return 0
}

main "$@"
