#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# preset_lint.py — AirymaxOS systemd preset 静态校验
#
# 校验对象是 distro/presets 下随 airymaxos-system 落盘的启用策略，确保
# 自有单元不会因 systemctl preset-all 的默认 enable 语义被意外拉起：
#   1. 全部含 [Install] 段的自有单元必须被 disable 覆盖（P003）；
#   2. 禁止 enable/ignore 命中自有单元（P004）；
#   3. 指令必须命中至少一个单元，避免拼写漂移与过期条目（P005）；
#   4. 文本与权限卫生（P006）；
#   5. 必须恰有一份「默认关闭」兜底 preset，且只含 `disable *`（P007）；
#   6. 兜底 preset 必须是文件名最大者，保证前面显式条目先命中（P008）。
# 单元集合取自 system/units；与该目录的增删保持同源，不维护第二份清单。
#
# P003~P005 只约束非兜底文件：兜底的语义就是「不表达任何单点意图」，
# 其唯一性、内容与排序由 P007/P008 单独把关，两者不重叠。
#
# 规则编号 P001~P008 与 tests/tools/test_preset_lint.py 一一对应。
# 退出码：0 通过；1 存在问题；2 用法或读取错误。
#
# Author: Decheng Li <lidecheng@spharx.cn>
# Version: 0.0.5
# ===========================================================================

from __future__ import annotations

import fnmatch
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from itertools import filterfalse
from pathlib import Path

from lint_common import Issue, dump, emit_if, or_else, report

DIRECTIVE = re.compile(r"^(enable|disable|ignore)(?:\s+(.*))?$")
SKIP = re.compile(r"^\s*(?:#|$)")
INSTALL = re.compile(
    r"(?m)^[ \t\r]*\[Install\][ \t\r]*$\n"
    r"(?:[ \t\r]*(?:#[^\n]*)?\n)*"
    r"(?![ \t\r]*(?:#|$))(?![ \t\r]*\[[^\n]*\][ \t\r]*$)"
    r"[^\n]*(?:\n|$)"
    r"(?:(?![ \t\r]*\[[^\n]*\][ \t\r]*$)[^\n]*(?:\n|$))*")
# .path 与其余类型同等对待：只要带 [Install] 就属于「会被 preset-all 拉起」
# 的集合，必须被显式 disable 覆盖（P003），拼写漂移同样由 P005 判定。
TYPES = (".service", ".target", ".timer", ".path")
ROOT = Path(__file__).resolve().parent.parent
DIR = ROOT / "presets"
UNITS = ROOT.parent / "system" / "units"
SUFFIX = ".preset"
BLANKET = "disable *"


@dataclass(frozen=True)
class Rule:
    line: int
    action: str
    pattern: str


def sort_key(issue: Issue) -> tuple[int, str]:
    return issue.line, issue.code


def has_install(text: str) -> bool:
    return INSTALL.search(text) is not None


def read_units(path: Path) -> dict[str, bool]:
    return {item.name: has_install(item.read_text(encoding="utf-8"))
            for item in filter(unit_file, sorted(path.iterdir()))}


def unit_file(item: Path) -> bool:
    return item.is_file() and item.suffix in TYPES


def parse(text: str) -> tuple[list[Rule], list[Issue]]:
    rules: list[Rule] = []
    issues: list[Issue] = []
    for num, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if SKIP.match(line):
            continue
        parse_line(num, line, rules, issues)
    return rules, issues


def parse_line(num: int, line: str, rules: list[Rule],
               issues: list[Issue]) -> None:
    hit = DIRECTIVE.match(line)
    if not hit:
        issues.append(Issue("P002", num, f"invalid directive: {line}"))
        return
    body = or_else(hit.group(2), "").strip()
    if not body:
        issues.append(Issue("P002", num, f"empty pattern: {line}"))
        return
    rules.extend(Rule(num, hit.group(1), pattern)
                 for pattern in body.split())


def is_off(rule: Rule) -> bool:
    return rule.action == "disable"


def is_blanket_rule(rule: Rule) -> bool:
    return is_off(rule) and rule.pattern == "*"


def is_blanket(rules: list[Rule]) -> bool:
    return len(rules) == 1 and is_blanket_rule(rules[0])


def has_blanket(rules: list[Rule]) -> bool:
    return any(map(is_blanket_rule, rules))


def hit_units(rule: Rule, units: Mapping[str, bool]) -> list[str]:
    return fnmatch.filter(units, rule.pattern)


def _off_rules(rules: list[Rule]) -> list[Rule]:
    return list(filter(is_off, rules))


def matched(rules: list[Rule], name: str) -> bool:
    return any(fnmatch.fnmatchcase(name, rule.pattern) for rule in rules)


def check_cover(rules: list[Rule], units: Mapping[str, bool],
                issues: list[Issue]) -> None:
    off = _off_rules(rules)
    for name in filter(units.get, sorted(units)):
        emit_if(issues, not matched(off, name), "P003", 1,
                f"unit not pinned off: {name}")


def check_deny(rules: list[Rule], units: Mapping[str, bool],
               issues: list[Issue]) -> None:
    for rule in filterfalse(is_off, rules):
        for name in hit_units(rule, units):
            issues.append(Issue("P004", rule.line,
                                f"{rule.action} hits own unit: {name}"))


def check_stale(rules: list[Rule], units: Mapping[str, bool],
                issues: list[Issue]) -> None:
    for rule in rules:
        emit_if(issues, not hit_units(rule, units), "P005", rule.line,
                f"pattern matches no unit: {rule.pattern}")


def check_units(rules: list[Rule], units: Mapping[str, bool],
                issues: list[Issue]) -> None:
    if is_blanket(rules):
        return
    check_cover(rules, units, issues)
    check_deny(rules, units, issues)
    check_stale(rules, units, issues)


def wild_presets(items: list[tuple[Path, list[Rule]]]
                 ) -> list[tuple[Path, list[Rule]]]:
    return [item for item in items if has_blanket(item[1])]


def last_name(items: list[tuple[Path, list[Rule]]]) -> str:
    return max(path.name for path, _ in items)


def blanket_issues(path: Path, rules: list[Rule], last: str) -> list[Issue]:
    issues: list[Issue] = []
    emit_if(issues, not is_blanket(rules), "P007", 1,
            f"blanket preset holds extra rules: {path.name}")
    emit_if(issues, path.name != last, "P008", 1,
            f"blanket preset must sort last: {path.name} < {last}")
    return issues


def check_policy(items: list[tuple[Path, list[Rule]]]) -> list[Issue]:
    wild = wild_presets(items)
    if len(wild) != 1:
        return [Issue("P007", 1,
                      f"expect exactly one '{BLANKET}' preset, "
                      f"got {len(wild)}")]
    path, rules = wild[0]
    return blanket_issues(path, rules, last_name(items))


def _eol_issues(raw: bytes, issues: list[Issue]) -> None:
    emit_if(issues, b"\r\n" in raw, "P006", 1, "CRLF line ending")
    emit_if(issues, b"\t" in raw, "P006", 1, "tab character")


def _end_issues(raw: bytes, issues: list[Issue]) -> None:
    emit_if(issues, raw and not raw.endswith(b"\n"), "P006", 1,
            "missing final newline")
    emit_if(issues, raw.endswith(b"\n\n"), "P006", 1, "trailing blank line")


def _ws_issues(text: str, issues: list[Issue]) -> None:
    for num, line in enumerate(text.splitlines(), 1):
        emit_if(issues, line != line.rstrip(), "P006", num,
                "trailing whitespace")


def check_text(raw: bytes, mode: int, issues: list[Issue]) -> None:
    _eol_issues(raw, issues)
    _end_issues(raw, issues)
    _ws_issues(raw.decode("utf-8"), issues)
    check_mode(mode, issues)


def check_mode(mode: int, issues: list[Issue]) -> None:
    emit_if(issues, mode & 0o777 != 0o644, "P006", 1,
            f"mode {mode & 0o777:04o} != 0644")


def scan(preset: Path, units: Mapping[str, bool]) -> tuple[
        list[Rule] | None, list[Issue]]:
    raw = preset.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as err:
        return None, [Issue("P001", 1, f"not UTF-8: {err.reason}")]
    issues: list[Issue] = []
    check_text(raw, preset.stat().st_mode, issues)
    rules, parse_issues = parse(text)
    issues.extend(parse_issues)
    check_units(rules, units, issues)
    return rules, sorted(issues, key=sort_key)


def lint_file(preset: Path, units_dir: Path) -> list[Issue]:
    return scan(preset, read_units(units_dir))[1]


def _scan_all(pdir: Path, units: Mapping[str, bool]
              ) -> tuple[list[tuple[Path, list[Rule]]],
                         list[tuple[Path, list[Issue]]]]:
    items: list[tuple[Path, list[Rule]]] = []
    out: list[tuple[Path, list[Issue]]] = []
    for preset in sorted(pdir.glob(f"*{SUFFIX}")):
        rules, issues = scan(preset, units)
        if rules is not None:
            items.append((preset, rules))
        out.append((preset, issues))
    return items, out


def _anchor(items: list[tuple[Path, list[Rule]]], pdir: Path) -> Path:
    return next((path for path, rules in items if has_blanket(rules)), pdir)


def _attach_extra(out: list[tuple[Path, list[Issue]]],
                  extra: list[Issue], anchor: Path
                  ) -> list[tuple[Path, list[Issue]]]:
    for path, issues in out:
        if path == anchor:
            issues.extend(extra)
            issues.sort(key=sort_key)
            return out
    out.append((anchor, sorted(extra, key=sort_key)))
    return out


def lint_dir(pdir: Path, units_dir: Path) -> list[tuple[Path, list[Issue]]]:
    units = read_units(units_dir)
    items, out = _scan_all(pdir, units)
    extra = check_policy(items)
    if not extra:
        return out
    return _attach_extra(out, extra, _anchor(items, pdir))


def arg_path(argv: list[str], idx: int, default: Path) -> Path:
    return Path(argv[idx]) if len(argv) > idx else default


def dirs_ok(pdir: Path, units: Path) -> bool:
    for label, path in (("preset directory", pdir),
                        ("unit directory", units)):
        if not path.is_dir():
            print(f"preset_lint: missing {label}: {path}", file=sys.stderr)
            return False
    return True


def dump_all(results: list[tuple[Path, list[Issue]]]) -> int:
    total = 0
    for preset, issues in results:
        total += dump(preset, issues)
    return total


def main(argv: list[str]) -> int:
    pdir = arg_path(argv, 1, DIR)
    units = arg_path(argv, 2, UNITS)
    if not dirs_ok(pdir, units):
        return 2
    try:
        results = lint_dir(pdir, units)
    except OSError as err:
        print(f"preset_lint: {err}", file=sys.stderr)
        return 2
    return report("preset_lint", dump_all(results))


if __name__ == "__main__":
    sys.exit(main(sys.argv))
