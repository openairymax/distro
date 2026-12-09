#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later OR Apache-2.0
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# boot_state.sh — 启动期失败单元记账与有界取证（共享库）
#
# 产品就绪探针（desktop_ready.sh）与验收 ISO 的串口上报
# （airymax-smoke-report.sh）回答的是同一个问题：本次启动有没有单元失败，
# 分别是哪几个。判定与上报若各写一份实现，两个观测点迟早给出两套语义，
# 因此记账与取证只在这里实现，调用方只决定何时调用、失败如何落结论。
#
# 记账不落盘：systemd 已经是唯一事实源，再写状态文件会制造第二个事实源。
# 有界取证只在存在失败单元时输出，干净启动不受影响：
#   AIRYMAX-UNIT-STATE|<unit>|ActiveState=... SubState=... Result=...
#       NRestarts=... MainPID=...
#   AIRYMAX-UNIT-JOURNAL|<unit>|<journal 原文行>
# 每单元最多 UNIT_LOG_MAX 行，最多覆盖 UNIT_LIST_MAX 个单元；DEGRADED 行
# 的 failed= 始终是真实总数，units= 只列被取证的前若干个，两者不混用，
# 避免把「截断后的清单」误读成「全部失败单元」。
#
# 这两个标记是观测通道，不参与任何判定；判定只看 AIRYMAX-BOOT-HEALTH 与
# AIRYMAX-BOOT-DEGRADED。
#
# 运行期切换复用同一个就绪探针，但切换只应对「本次切换新增」的失败负责：
# 切换入口在拉起探针前把当时的失败单元写到 AIRYMAX_FAILED_BASE 指向的页，
# 这里的记账先剔除这页上的单元再判定。开机路径不设该变量，仍做全量启动
# 记账，失败单元无论是否与桌面相关都如实上报。
#
# 部署：airymaxos-release 包安装到 /usr/lib/airymaxos/desktop/。
# 依赖：bash、systemctl、journalctl、awk、sed、con.sh（console 通道）。
# ===========================================================================

UNIT_LOG_MAX="${AIRYMAX_UNIT_LOG:-12}"
UNIT_LIST_MAX="${AIRYMAX_UNIT_LIST:-8}"
CONSOLE_ACTIVE="${AIRYMAX_CONSOLE_ACTIVE:-/sys/class/tty/console/active}"
VT_ACTIVE="${AIRYMAX_VT_ACTIVE:-/sys/class/tty/tty0/active}"
VT_DIR="${AIRYMAX_VT_DIR:-/dev}"

# 标记行走与九阶段行同一条通道（con.sh）：单元 stdout 进 journal，串口与
# 本地屏由 con_sink 独占。只写 /dev/console 会把去向交给命令行里最后一个
# console=，产品镜像的末位是 tty0，于是第 8 阶段行到了串口、紧随其后的
# AIRYMAX-DESKTOP-READY 只留在本地屏，宿主机等满超时判负
# （run 42426433371）。通道选择的判据只写一份，见 con.sh。
# shellcheck source=../../system/scripts/con.sh
AIRY_CON_UI="${AIRYMAX_CONSOLE:-${UI_CONSOLE:-/dev/console}}" \
    . "${AIRYMAX_CON_LIB:-${BASH_SOURCE[0]%/*}/../scripts/con.sh}"
con_init

# 本地屏镜像：con_sink 写的是 /dev/console 与串口，而 /dev/console 只在它
# 正是当前活动 VT 时才看得见——console= 可能把落点固定在 tty0，现场却已经
# 切到别的 VT。活动 VT 与 /dev/console 同源时跳过，避免同一行打两遍。
vt_dev()
{
    local active vt

    [ -r "${CONSOLE_ACTIVE}" ] && [ -r "${VT_ACTIVE}" ] || return 1
    active=$(<"${CONSOLE_ACTIVE}")
    vt=$(<"${VT_ACTIVE}")
    [ -n "${vt}" ] || return 1
    [ "${active##* }" = "${vt}" ] && return 1
    [ -w "${VT_DIR}/${vt}" ] || return 1
    printf '%s/%s\n' "${VT_DIR}" "${vt}"
}

# 外来文本进 console 前的唯一折叠点：本平台的 VT 字体是
# latarcyrheb-sun16，没有 CJK 字形，journal 原文逐字节搬到 /dev/console
# 只会得到方块或空白（285H 冷启动的失败取证行就是这样）。取证行把单元
# journal 原样搬上屏，正是这条通道的主要来源，因此折叠放在搬运入口，
# 而不是要求每个调用方自己判断措辞。原文仍可在对应单元的 journal 里读。
#
# 折叠按字节判定：UTF-8 locale 下 sed 的方括号区间走排序规则，'[ -~]'
# 不再是 0x20..0x7E，字母数字会被替换成 '?'，整行证据失去可读性。locale
# 因此钉在命令上，与调用方的 LANG 无关（ui.sh 的 _ui_ascii 同一判据）。
fold_ascii()
{
    LC_ALL=C sed 's/[^ -~]/?/g'
}

# 标记行的唯一出口：journal（stdout）、串口与本地屏（con_sink）、活动 VT
# 镜像。三条落点各写一次，调用方只给措辞，不再各自决定通道。
say()
{
    local line dev

    line="$(printf "$@")"
    printf '%s\n' "${line}"
    con_sink "${line}"
    dev=$(vt_dev) || return 0
    printf '%s\n' "${line}" >>"${dev}" 2>/dev/null
}

failed_units()
{
    local out

    out=$(systemctl list-units --failed --no-legend --plain --no-pager \
        2>/dev/null) || return 1
    printf '%s\n' "${out}" | awk 'NF { print $1 }' | sort -u
}

unit_state()
{
    local out

    out=$(systemctl show -p ActiveState -p SubState -p Result \
        -p NRestarts -p MainPID "$1" 2>/dev/null) || return 0
    [ -n "${out}" ] || return 0
    printf 'AIRYMAX-UNIT-STATE|%s|%s\n' "$1" "${out//$'\n'/ }"
}

unit_log()
{
    journalctl -b -u "$1" -n "${UNIT_LOG_MAX}" -o cat --no-pager \
        2>/dev/null | fold_ascii | sed "s#^#AIRYMAX-UNIT-JOURNAL|$1|#"
}

unit_evidence()
{
    local unit count=0

    while IFS= read -r unit; do
        [ -n "${unit}" ] || continue
        unit_state "${unit}"
        unit_log "${unit}"
        count=$((count + 1))
        [ "${count}" -ge "${UNIT_LIST_MAX}" ] && break
    done
}

boot_health()
{
    local list total shown base="${AIRYMAX_FAILED_BASE:-}"

    if ! list=$(failed_units); then
        say 'AIRYMAX-BOOT-DEGRADED failed=unknown units=none\n'
        return 1
    fi
    if [ -n "${base}" ] && [ -s "${base}" ]; then
        list=$(printf '%s\n' "${list}" |
            awk 'NR == FNR { skip[$0] = 1; next }
                 NF && !($0 in skip)' "${base}" -)
    fi
    if [ -z "${list}" ]; then
        say 'AIRYMAX-BOOT-HEALTH failed=0\n'
        return 0
    fi
    total=$(printf '%s\n' "${list}" | awk 'END { print NR }')
    shown=$(printf '%s\n' "${list}" |
        awk -v max="${UNIT_LIST_MAX}" 'NR <= max')
    say 'AIRYMAX-BOOT-DEGRADED failed=%s units=%s\n' \
        "${total}" "${shown//$'\n'/,}"
    printf '%s\n' "${shown}" | unit_evidence
    return 1
}

# 会话就绪锚点：验收镜像的冒烟与取证驱动都由会话自启拉起，而报告单元
# 与图形目标并行启动。以单元起算的等待窗口在慢速虚拟机上会先于会话耗尽
# （aarch64 TCG 实测开机 590s 才建立会话，240s 的取证窗口在 380s 就退出，
# 串口因此没有任何字段行）。等待必须按会话建立时刻重新起算，才与驱动的
# 实际启动对齐。会话迟迟不出现时由调用方落结论，这里只回答在不在。
sess_wait()
{
    local user="$1" cap="${2:-300}" waited=0
    while :; do
        [ "$(loginctl show-user "${user}" -p State --value 2>/dev/null)" = active ] &&
            return 0
        [ "${waited}" -ge "${cap}" ] && return 1
        sleep 2
        waited=$((waited + 2))
    done
}
