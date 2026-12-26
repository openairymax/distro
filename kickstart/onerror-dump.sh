#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later OR Apache-2.0
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# onerror-dump.sh — 安装失败时同时写串口与本地控制台（被 kickstart 嵌入）
#
# 多数没有物理串口的机器仍存在可写的 ttyS0 节点；只取首个可写落点会把
# 失败明细送进串口，本地屏只剩 anaconda 的原始报错。这里把所有可写串口
# 与本地控制台纳入落点，各取 storage、packaging、anaconda、program、
# airymax-disk 五份日志尾部，以 AIRYMAX-INST-ERROR 标记输出。每步容错，
# 不改变安装失败形态；两份剖面共用这一份实现，避免再次分叉。
#
# 调用约定：%onerror 段在 set -eu 后展开并调用 airy_error_dump。
# ===========================================================================
airy_list_sinks() {
    airy_sinks=""
    for airy_dev in /dev/ttyS0 /dev/ttyAMA0; do
        if [ -w "${airy_dev}" ]; then
            airy_sinks="${airy_sinks} ${airy_dev}"
        fi
    done
    if [ -w /dev/console ]; then
        airy_sinks="${airy_sinks} /dev/console"
    elif [ -w /dev/tty0 ]; then
        airy_sinks="${airy_sinks} /dev/tty0"
    fi
    [ -n "${airy_sinks}" ] || airy_sinks=/dev/console
    printf '%s' "${airy_sinks}"
}

airy_dump_one() {
    printf 'AIRYMAX-INST-ERROR file=%s\n' "${1##*/}"
    tail -n 80 "$1" 2>/dev/null | while IFS= read -r line; do
        printf 'AIRYMAX-INST-ERROR %s %s\n' "${1##*/}" "${line}"
    done
}

airy_error_dump() {
    airy_inks=$(airy_list_sinks)
    for airy_ink in ${airy_inks}; do
        for airy_log in /tmp/storage.log /tmp/packaging.log \
            /tmp/anaconda.log /tmp/program.log /tmp/airymax-disk.log; do
            if [ -r "${airy_log}" ]; then
                airy_dump_one "${airy_log}"
            fi
        done >"${airy_ink}" 2>&1 || :
    done
}
