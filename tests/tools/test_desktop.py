#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.
# ===========================================================================
# test_desktop.py — 桌面集成资产一致性与回归测试
#
# 断言对象是资产内容本身，而不是某个 lint 工具的规则：同一事实（默认壁纸
# 路径）在注册表、schema override 与配方之间必须一致；lightdm 只声明合法
# seat；xinitrc.d 脚本保持 POSIX 兼容；策略脚本不得回退到已证伪的旧机制。
# 标准库 unittest 编写，可被 pytest 直接收集。
#
# Author: Liren Wang <wangliren@spharx.cn>
# Version: 0.0.5
# ===========================================================================

import configparser
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import fakes

BASE = Path(__file__).resolve().parents[2]
SPEC = BASE / "specs" / "airymaxos-release.spec"
WALLPAPER = "/usr/share/backgrounds/airymaxos/qilian_photo_from_zhenyi.jpg"

# 身份夹具按真实命名口径造（PRETTY_NAME = 短名 + 版本号），短名与版本
# 由 release/os-release 单点派生，避免每次发版都改一批与资产契约无关的
# 文字。
PRODUCT = fakes.osrel("PRETTY_NAME")
BRAND, _, VERSION = PRODUCT.rpartition(" ")

MACROS = {
    "%{_sysconfdir}": "/etc",
    "%{_datadir}": "/usr/share",
    "%{_unitdir}": "/usr/lib/systemd/system",
}

ASSETS = (
    ("desktop/airymax-desktop.slice",
     "%{_unitdir}/airymax-desktop.slice"),
    ("desktop/airymax-desktop-ready.service",
     "%{_unitdir}/airymax-desktop-ready.service"),
    ("desktop/airymax-net-ready.service",
     "%{_unitdir}/airymax-net-ready.service"),
    ("desktop/airymax-ukui-search-systemdbus.service",
     "%{_unitdir}/airymax-ukui-search-systemdbus.service"),
    ("desktop/ukui-search-systemdbus.dbus",
     "/usr/local/share/dbus-1/system-services/"
     "com.ukui.search.qt.systemdbus.service"),
    ("desktop/net_ready.sh",
     "/usr/lib/airymaxos/desktop/net_ready.sh"),
    ("desktop/desktop_ready.sh",
     "/usr/lib/airymaxos/desktop/desktop_ready.sh"),
    ("desktop/boot_state.sh",
     "/usr/lib/airymaxos/desktop/boot_state.sh"),
    ("desktop/display_mode.sh",
     "/usr/lib/airymaxos/desktop/display_mode.sh"),
    ("desktop/session_env.sh",
     "/usr/lib/airymaxos/desktop/session_env.sh"),
    ("desktop/airy_record.sh",
     "/usr/lib/airymaxos/desktop/airy_record.sh"),
    ("desktop/airy_observe.sh",
     "/usr/lib/airymaxos/desktop/airy_observe.sh"),
    ("desktop/airy_bench.py",
     "/usr/lib/airymaxos/desktop/airy_bench.py"),
    ("desktop/airy_demo.py",
     "/usr/lib/airymaxos/desktop/airy_demo.py"),
    ("desktop/airy_inspect.py",
     "/usr/lib/airymaxos/desktop/airy_inspect.py"),
    ("desktop/xserver.sh",
     "/usr/lib/airymaxos/desktop/xserver"),
    ("desktop/70-airymax-ukui-policy.sh",
     "%{_datadir}/airymaxos/distro/desktop/70-airymax-ukui-policy.sh"),
    ("desktop/lightdm/50-airymax.conf",
     "%{_sysconfdir}/lightdm/lightdm.conf.d/50-airymax.conf"),
    ("desktop/xinitrc.d/70-airymax-im.sh",
     "%{_sysconfdir}/X11/xinit/xinitrc.d/70-airymax-im.sh"),
    ("desktop/xinitrc.d/60-airymax-display.sh",
     "%{_sysconfdir}/X11/xinit/xinitrc.d/60-airymax-display.sh"),
    ("desktop/xinitrc.d/62-airymax-compose.sh",
     "%{_sysconfdir}/X11/xinit/xinitrc.d/62-airymax-compose.sh"),
    ("desktop/01_airymax_display",
     "%{_sysconfdir}/grub.d/01_airymax_display"),
    ("desktop/autostart/airymax-input-method.desktop",
     "%{_sysconfdir}/xdg/autostart/airymax-input-method.desktop"),
    ("desktop/im_start.sh", "/usr/lib/airymaxos/desktop/im_start.sh"),
    ("desktop/autostart/airymax-display.desktop",
     "%{_sysconfdir}/xdg/autostart/airymax-display.desktop"),
    ("desktop/airymaxos-deb.xml",
     "%{_datadir}/mime/packages/airymaxos-deb.xml"),
    ("desktop/airy-pkg-install.desktop",
     "%{_datadir}/applications/airy-pkg-install.desktop"),
    ("desktop/mimeapps.list",
     "%{_sysconfdir}/xdg/mimeapps.list"),
    ("desktop/user@.service.d/50-airymax-desktop.conf",
     "%{_sysconfdir}/systemd/system/user@.service.d/"
     "50-airymax-desktop.conf"),
    ("desktop/journald.conf.d/50-airymax-journald.conf",
     "%{_sysconfdir}/systemd/journald.conf.d/50-airymax-journald.conf"),
    ("desktop/wallpaper/airymaxos-default.xml",
     "%{_datadir}/ukui-background-properties/airymaxos-default.xml"),
    ("desktop/glib-2.0/schemas/99-airymaxos-default.gschema.override",
     "%{_datadir}/glib-2.0/schemas/"
     "99-airymaxos-default.gschema.override"),
    ("desktop/fontconfig/65-airymaxos-sans.conf",
     "%{_sysconfdir}/fonts/conf.d/65-airymaxos-sans.conf"),
    ("desktop/fontconfig/66-airymaxos-monospace.conf",
     "%{_sysconfdir}/fonts/conf.d/66-airymaxos-monospace.conf"),
    ("desktop/skel/airymax-panel.conf",
     "%{_sysconfdir}/skel/.config/ukui/panel.conf"),
    ("release/wallpapers/qilian_photo_from_zhenyi.jpg",
     "%{_datadir}/backgrounds/airymaxos/qilian_photo_from_zhenyi.jpg"),
    ("release/wallpapers/clouds_moonlight_photo_from_lidecheng.jpg",
     "%{_datadir}/backgrounds/airymaxos/"
     "clouds_moonlight_photo_from_lidecheng.jpg"),
    ("release/wallpapers/hangzhouxihu_photo_from_lidecheng.jpg",
     "%{_datadir}/backgrounds/airymaxos/"
     "hangzhouxihu_photo_from_lidecheng.jpg"),
    ("login/50-airymax-sshd.conf",
     "%{_sysconfdir}/ssh/sshd_config.d/50-airymax-sshd.conf"),
    ("login/90-airymax-sudoers",
     "%{_sysconfdir}/sudoers.d/90-airymax"),
    ("login/00-airymax-screensaver",
     "%{_sysconfdir}/dconf/db/local.d/00-airymax-screensaver"),
    ("boot/efi_brand.sh",
     "/usr/lib/airymaxos/boot/efi_brand.sh"),
)


def expand(text):
    for macro, value in MACROS.items():
        text = text.replace(macro, value)
    return text


def parse_kv(path):
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str
    parser.read_string(path.read_text(encoding="utf-8"))
    return parser


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


# 运行段字段集是活体独有的部分；身份段与静态报告逐键相同，因此两模式的
# 差集必须恰好等于这一组（D-35 的契约）。
RUN_KEYS = {
    "kernel.release", "kernel.owner", "session.type", "session.display",
    "display.outputs", "desktop.ready", "boot.health", "rt.budget",
    "mem.total_kb", "mem.avail_kb", "cpu.count", "root.used", "net.ipv4",
    "net.src", "net.gw", "net.dns", "net.link", "net.wifi",
}


def identity_root(root):
    """铺一份最小的身份文件树，供两份报告共用。"""
    files = {
        "usr/lib/os-release":
            f'ID=airymaxos\nVERSION_ID="{VERSION}"\n'
            f'PRETTY_NAME="{PRODUCT}"\n',
        # GRUB_DISTRIBUTOR 与 system-release 同源：菜单名取 PRETTY_NAME 的
        # 短名段，不取含中文的 NAME。
        "etc/default/grub": f'GRUB_DISTRIBUTOR="{BRAND}"\n',
        "etc/hostname": "airymaxos\n",
        "usr/share/backgrounds/airymaxos/qilian_photo_from_zhenyi.jpg": "",
        "usr/share/glib-2.0/schemas/"
        "99-airymaxos-default.gschema.override": "",
    }
    for name in ("desktop_ready.sh", "airy_record.sh", "airy_observe.sh",
                 "airy_bench.py", "airy_demo.py", "airy_inspect.py"):
        files[f"usr/lib/airymaxos/desktop/{name}"] = ""
    for rel, body in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    return root


def keys_of(stdout):
    found = set()
    for line in stdout.splitlines():
        head, _, rest = line.partition(" ")
        if head != "AIRYMAX-OBSERVE":
            continue
        key, sep, _val = rest.partition("=")
        if sep and key not in ("mode", "status"):
            found.add(key)
    return found


# 观察点与测量的替身只用于验证 demo 的判据，不冒充真实实现：身份正确、
# 展示项故意缺一项（net.ipv4），用来证明缺字段不会把结论拉成 degraded。
OBSERVE_STUB = f"""\
#!/bin/sh
M=AIRYMAX-OBSERVE
printf '%s os.id=airymaxos\\n' "$M"
printf '%s os.pretty="{PRODUCT}"\\n' "$M"
printf '%s host.name=airymaxos\\n' "$M"
printf '%s kernel.release=6.6.157-alk\\n' "$M"
printf '%s kernel.owner=airymaxos-kernel\\n' "$M"
printf '%s cpu.count=8\\n' "$M"
printf '%s mem.total_kb=16000000\\n' "$M"
printf '%s display.outputs=eDP-1\\n' "$M"
printf '%s desktop.ready=active\\n' "$M"
printf '%s boot.health=0\\n' "$M"
printf '%s rt.budget=ok\\n' "$M"
printf '%s mode=live fields=11\\n' "$M"
printf '%s status=ok\\n' "$M"
"""

BENCH_STUB = """\
import sys
M = "AIRYMAX-BENCH"
print(f"{M} host kernel=6.6.157-alk cpu=8 ops=2000")
print(f"{M} pipe rtt_p50_us=2.8 rtt_p99_us=5.3 rate=338000")
print(f"{M} stream rtt_p50_us=4.7 rtt_p99_us=8.1 rate=210000")
print(f"{M} dgram rtt_p50_us=4.5 rtt_p99_us=7.9 rate=220000")
print(f"{M} msgs kind=pipe count=400000 size=64 rate=470000")
print(f"{M} bulk bytes=67108864 mib_s=6280")
print(f"{M} fork procs=8 ops_per_proc=2000 rate=1130000 scale=3.36")
print(f"{M} status=ok")
sys.exit(0)
"""


class DesktopAssetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = SPEC.read_text(encoding="utf-8")

    def asset(self, rel):
        path = BASE / rel
        self.assertTrue(path.is_file(), f"missing asset: {rel}")
        return path

    def test_assets_are_sources(self):
        for rel, _dst in ASSETS:
            name = Path(rel).name
            self.assertRegex(self.spec, rf"(?m)^Source\d+:\s+{name}$",
                             f"{name} is not a Source")

    def test_assets_are_installed(self):
        for rel, dst in ASSETS:
            self.assertIn(dst, self.spec, f"{rel} has no install target")
            self.assertIn(dst, self.spec.split("%files", 1)[1],
                          f"{dst} missing from %files")

    def test_panel_pins_default_apps(self):
        """新用户面板必须自带文件管理器与浏览器两个落点。

        ukui-panel 3.1 首次启动生成的 taskbar 组只有一条空的 apps\\size=0，
        钉住项只认 apps\\N\\desktop（该版本没有 quicklaunch 插件），因此
        全新家目录的面板上一个应用图标都没有，浏览器只能从菜单找。判据落在
        预置配置的内容上，而不是某个包的安装日志。
        """
        panel = parse_kv(self.asset("desktop/skel/airymax-panel.conf"))
        taskbar = panel["taskbar"]
        key = "apps\\{}\\desktop"
        pinned = {taskbar[key.format(idx)]
                  for idx in range(1, int(taskbar["apps\\size"]) + 1)}
        self.assertEqual(pinned, {"/usr/share/applications/peony.desktop",
                                  "/usr/share/applications/firefox.desktop"})
        self.assertIn("taskbar", panel["panel1"]["plugins"])
        self.assertIn("kylin-nm", panel["statusnotifier"]["showApp"])
        # 时钟与夜间模式属于右侧状态区：放在 Left 会在逻辑上落进任务栏
        # 那一组，面板重排或新用户首次生成配置时位置随插件遍历顺序漂移。
        self.assertEqual(panel["calendar"]["alignment"], "Right")
        self.assertEqual(panel["nightmode"]["alignment"], "Right")

    def test_wallpaper_path_is_single_source(self):
        xml = ET.parse(self.asset(
            "desktop/wallpaper/airymaxos-default.xml")).getroot()
        entry = xml.find("wallpaper")
        self.assertIsNotNone(entry)
        self.assertEqual(entry.findtext("filename"), WALLPAPER)

        override = parse_kv(self.asset(
            "desktop/glib-2.0/schemas/99-airymaxos-default.gschema.override"))
        self.assertEqual(
            override["org.mate.background"]["picture-filename"].strip("'\""),
            WALLPAPER)

        targets = {rel: expand(dst) for rel, dst in ASSETS}
        self.assertEqual(
            targets["release/wallpapers/qilian_photo_from_zhenyi.jpg"],
            WALLPAPER)

    def test_wallpaper_registry(self):
        # 注册表、lockfile 与实物三处同源：注册表多一条会指向不存在的
        # 文件，少一条则选择器里少一张；lockfile 是集合的唯一台账，故按
        # 集合比对而不是逐条断言存在。
        path = self.asset("desktop/wallpaper/airymaxos-default.xml")
        text = path.read_text(encoding="utf-8")
        self.assertIn('<!DOCTYPE wallpapers SYSTEM "gnome-wp-list.dtd">', text)
        entries = ET.parse(path).getroot().findall("wallpaper")
        self.assertEqual([e.findtext("name") for e in entries], [
            "AirymaxOS",
            "AirymaxOS Clouds Moonlight",
            "AirymaxOS Hangzhou West Lake",
        ])
        files = [Path(e.findtext("filename")).name for e in entries]
        lock = self.asset("lockfile/ukui-wallpapers.yaml").read_text(
            encoding="utf-8")
        shipped = re.findall(r"^  - name: (\S+)$", lock, re.M)
        self.assertEqual(len(shipped), 3)
        self.assertEqual(sorted(files), sorted(shipped))
        disk = sorted(p.name for p in
                      (BASE / "release" / "wallpapers").iterdir())
        self.assertEqual(disk, sorted(shipped))
        for entry in entries:
            self.assertEqual(entry.get("deleted"), "false")
            self.assertEqual(entry.findtext("options"), "zoom")

    def test_schema_override_minimal(self):
        override = parse_kv(self.asset(
            "desktop/glib-2.0/schemas/99-airymaxos-default.gschema.override"))
        self.assertEqual(list(override.sections()),
                         ["org.mate.background", "org.mate.interface",
                          "org.ukui.style",
                          "org.freedesktop.ibus.general",
                          "com.github.libpinyin.ibus-libpinyin.libpinyin"])
        self.assertEqual(list(override["org.mate.background"]),
                         ["picture-filename"])
        self.assertEqual(list(override["org.mate.interface"]),
                         ["icon-theme", "font-name", "document-font-name",
                          "monospace-font-name"])
        self.assertEqual(
            override["org.mate.interface"]["font-name"].strip("'\""),
            "Noto Sans CJK SC 11")
        self.assertEqual(
            override["org.mate.interface"]["document-font-name"].strip("'\""),
            "Noto Sans CJK SC 11")
        self.assertEqual(
            override["org.mate.interface"]["monospace-font-name"].strip("'\""),
            "Noto Sans Mono CJK SC 12")
        self.assertEqual(
            override["org.mate.interface"]["icon-theme"].strip("'\""),
            "ukui")
        style = override["org.ukui.style"]
        self.assertEqual(list(style),
                         ["system-font", "system-font-size",
                          "icon-theme-name"])
        self.assertEqual(style["system-font"].strip("'\""),
                         "Noto Sans CJK SC")
        self.assertEqual(style["system-font-size"].strip("'\""), "11")
        self.assertEqual(style["icon-theme-name"].strip("'\""), "ukui")
        # 默认引擎取 preload-engines 首位：列表为空时 ibus 只加载系统 XKB
        # 布局，中文引擎已安装却不在会话里，表现即「没有输入法」。
        engines = override["org.freedesktop.ibus.general"]
        self.assertEqual(list(engines), ["preload-engines", "engines-order"])
        self.assertEqual(engines["preload-engines"],
                         "['libpinyin','xkb:us::eng']")
        self.assertEqual(engines["engines-order"],
                         "['libpinyin','xkb:us::eng']")
        # 候选页大小与模糊音是开箱体验的直接读数：7 个候选、只开平翘舌，
        # 其余子键显式关闭，避免随上游默认值漂移回噪声状态。
        pinyin = override["com.github.libpinyin.ibus-libpinyin.libpinyin"]
        self.assertEqual(pinyin["lookup-table-page-size"], "7")
        self.assertEqual(pinyin["fuzzy-pinyin-an-ang"], "false")
        self.assertEqual(pinyin["fuzzy-pinyin-z-zh"], "true")

    def test_sans_alias_prefers_noto_cjk(self):
        # 通用正文族落到 DejaVu Sans 时，西文与汉字分属两套度量，GTK 与
        # 浏览器里的行高、字距对不齐；与 gschema 的字体声明保持一致。
        path = self.asset("desktop/fontconfig/65-airymaxos-sans.conf")
        root = ET.parse(path).getroot()
        rule = root.find("match")
        self.assertIsNotNone(rule)
        self.assertEqual(rule.get("target"), "pattern")
        self.assertEqual(rule.findtext("test/string"), "sans-serif")
        edit = rule.find("edit")
        self.assertEqual(edit.get("name"), "family")
        self.assertEqual(edit.get("mode"), "prepend")
        self.assertEqual(edit.get("binding"), "strong")
        self.assertEqual(edit.findtext("string"), "Noto Sans CJK SC")

    def test_monospace_alias_prefers_noto_cjk(self):
        # 终端按通用族名 Monospace 查 fontconfig；不把它改指 Noto Sans
        # Mono CJK SC，汉字就逐字回退，中英文步进不成 2:1。
        path = self.asset("desktop/fontconfig/66-airymaxos-monospace.conf")
        root = ET.parse(path).getroot()
        rule = root.find("match")
        self.assertIsNotNone(rule)
        self.assertEqual(rule.get("target"), "pattern")
        self.assertEqual(rule.findtext("test/string"), "monospace")
        edit = rule.find("edit")
        self.assertEqual(edit.get("name"), "family")
        self.assertEqual(edit.get("mode"), "prepend")
        self.assertEqual(edit.get("binding"), "strong")
        self.assertEqual(edit.findtext("string"), "Noto Sans Mono CJK SC")

    def test_input_env(self):
        path = self.asset("desktop/xinitrc.d/70-airymax-im.sh")
        text = path.read_text(encoding="utf-8")
        exports = dict(
            line.removeprefix("export ").split("=", 1)
            for line in text.splitlines() if line.startswith("export "))
        self.assertEqual(exports, {
            "GTK_IM_MODULE": "ibus",
            "QT_IM_MODULE": "ibus",
            "XMODIFIERS": "@im=ibus",
        })
        self.assertIn("[ -x /usr/bin/ibus-daemon ]", text)
        self.assertEqual(run(["sh", "-n", str(path)]).returncode, 0)

    def test_input_autostart(self):
        entry = parse_kv(
            self.asset("desktop/autostart/airymax-input-method.desktop"))
        self.assertEqual(entry["Desktop Entry"]["Type"], "Application")
        self.assertEqual(entry["Desktop Entry"]["Exec"],
                         "/usr/lib/airymaxos/desktop/im_start.sh")
        self.assertEqual(entry["Desktop Entry"]["NoDisplay"], "true")
        self.assertNotIn("OnlyShowIn", entry["Desktop Entry"])

    def im_bin(self, state):
        """造一组 im_start.sh 依赖的最小命令桩，返回临时 bin 目录。"""
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        bin_dir = os.path.join(d, "bin")
        os.makedirs(bin_dir)
        ibus = """#!/bin/sh
if [ "$1" = engine ] && [ -n "${2:-}" ]; then
    printf '%%s\\n' "$2" > "%s"
fi
cat "%s" 2>/dev/null
""" % (state, state)
        for name, body in (
            ("ibus-daemon", "#!/bin/sh\nexit 0\n"),
            ("ibus", ibus),
            ("pgrep", "#!/bin/sh\nexit 1\n"),
            ("gsettings",
             "#!/bin/sh\nprintf \"['libpinyin', 'xkb:us::eng']\\n\"\n"),
        ):
            path = os.path.join(bin_dir, name)
            Path(path).write_text(body, encoding="utf-8")
            os.chmod(path, 0o755)
        return bin_dir

    def run_im_start(self, bin_dir, wait, retry):
        env = dict(os.environ,
                   PATH=bin_dir + os.pathsep + os.environ.get("PATH", ""),
                   AIRYMAX_IM_WAIT=wait, AIRYMAX_IM_RETRY=retry)
        return subprocess.run(
            [str(self.asset("desktop/im_start.sh"))],
            env=env, capture_output=True, text=True, check=False,
            timeout=60)

    def test_im_start_ready(self):
        state = os.path.join(tempfile.mkdtemp(), "engine")
        self.addCleanup(shutil.rmtree, os.path.dirname(state), True)
        Path(state).write_text("libpinyin\n", encoding="utf-8")
        proc = self.run_im_start(self.im_bin(state), "0", "0")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("status=ready engine=libpinyin", proc.stdout)

    def test_im_start_fallback(self):
        state = os.path.join(tempfile.mkdtemp(), "engine")
        self.addCleanup(shutil.rmtree, os.path.dirname(state), True)
        proc = self.run_im_start(self.im_bin(state), "0", "0")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("status=fallback engine=libpinyin", proc.stdout)
        self.assertEqual(Path(state).read_text(encoding="utf-8").strip(),
                         "libpinyin")

    def test_im_start_keeps_running_daemon(self):
        # 慢启时守护进程已在总线上，等待窗口耗尽也不能替换它；结论行必须
        # 区分 daemon=up，否则现场会把「引擎未就绪」误读成守护进程故障。
        state = os.path.join(tempfile.mkdtemp(), "engine")
        self.addCleanup(shutil.rmtree, os.path.dirname(state), True)
        Path(state).write_text("", encoding="utf-8")
        bin_dir = self.im_bin(state)
        for name, body in (
            ("pgrep", "#!/bin/sh\nexit 0\n"),
            ("gsettings", "#!/bin/sh\nprintf '[]\\n'\n"),
        ):
            path = Path(bin_dir, name)
            path.write_text(body, encoding="utf-8")
            path.chmod(0o755)
        proc = self.run_im_start(bin_dir, "0", "0")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("status=failed daemon=up", proc.stdout)
        self.assertNotIn("status=retry", proc.stdout)

    def test_im_start_retries_dead_daemon(self):
        # 只有守护进程确实退出时才重拉一次；两条结论行都带 daemon=down，
        # 与「守护进程在跑、引擎未注册」的终态可区分。
        state = os.path.join(tempfile.mkdtemp(), "engine")
        self.addCleanup(shutil.rmtree, os.path.dirname(state), True)
        Path(state).write_text("", encoding="utf-8")
        bin_dir = self.im_bin(state)
        calls = os.path.join(os.path.dirname(state), "daemon-calls")
        for name, body in (
            ("pgrep", "#!/bin/sh\nexit 1\n"),
            ("gsettings", "#!/bin/sh\nprintf '[]\\n'\n"),
            ("ibus-daemon", "#!/bin/sh\necho call >> '%s'\n" % calls),
        ):
            path = Path(bin_dir, name)
            path.write_text(body, encoding="utf-8")
            path.chmod(0o755)
        proc = self.run_im_start(bin_dir, "0", "0")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("status=retry daemon=down", proc.stdout)
        self.assertIn("status=failed daemon=down", proc.stdout)
        self.assertEqual(len(Path(calls).read_text(encoding="utf-8").splitlines()),
                         2)

    def test_local_package_entry(self):
        # 双击走的是 MIME 默认项，不是文件关联对话框：三种包类型都必须落到
        # 同一处理程序，缺一条就退回归档器（基线的两个默认项都指向本镜像里
        # 不存在的程序）。处理程序带 --ask，安装前必须让用户看见包名。
        entry = parse_kv(self.asset("desktop/airy-pkg-install.desktop"))
        desk = entry["Desktop Entry"]
        self.assertEqual(desk["Exec"], "/usr/bin/airy-pkg install --ask %f")
        self.assertEqual(desk["Terminal"], "true")
        kinds = desk["MimeType"].strip(";").split(";")
        defaults = parse_kv(self.asset("desktop/mimeapps.list"))
        for mime in ("application/vnd.debian.binary-package",
                     "application/x-deb", "application/x-rpm"):
            self.assertIn(mime, kinds)
            self.assertEqual(defaults["Default Applications"][mime],
                             "airy-pkg-install.desktop")
        globs = {item.get("pattern") for item in ET.parse(
            self.asset("desktop/airymaxos-deb.xml")).getroot().iter()
            if item.tag.endswith("glob")}
        self.assertEqual(globs, {"*.deb", "*.rpm"})

    def test_lightdm_seat(self):
        conf = parse_kv(self.asset("desktop/lightdm/50-airymax.conf"))
        self.assertEqual(list(conf.sections()), ["Seat:*"])
        self.assertEqual(conf["Seat:*"]["user-session"], "ukui")
        self.assertNotIn("type", conf["Seat:*"])

    def test_lightdm_autologin(self):
        # 0.0.4 口径：本地座位以 amuser 自动登录，与 shadow 空口令一致
        conf = parse_kv(self.asset("desktop/lightdm/50-airymax.conf"))
        self.assertEqual(conf["Seat:*"]["autologin-user"], "amuser")
        self.assertEqual(conf["Seat:*"]["autologin-session"], "ukui")
        self.assertEqual(conf["Seat:*"]["autologin-user-timeout"], "0")

    def test_sshd_password_policy(self):
        # 空口令账户要能过 sshd，必须显式放开 PermitEmptyPasswords；
        # 有口令的账户一律不进口令认证：每个连接的空口令探测都会失败，
        # 而 PAM 栈里 pam_unix 是 sufficient，成功路径走不到 faillock 的
        # authsucc，探测计数只增不减（285H 上 root 因此被锁）
        text = self.asset("login/50-airymax-sshd.conf").read_text(
            encoding="utf-8")
        body = [line.strip() for line in text.splitlines()
                if line.strip() and not line.startswith("#")]
        self.assertEqual(body.index("Match User amuser"), 3)
        global_scope, match_scope = body[:3], body[4:]
        self.assertEqual(global_scope, [
            "PermitEmptyPasswords yes",
            "PasswordAuthentication no",
            "KbdInteractiveAuthentication no",
        ])
        self.assertEqual(match_scope, ["PasswordAuthentication yes"])

    def test_sudoers_policy_is_single_grant(self):
        # sudo 静默忽略非 0440 的 include 文件，权限与内容同样是契约；
        # 有效规则必须只有一条，且只放开交付账户
        text = self.asset("login/90-airymax-sudoers").read_text(
            encoding="utf-8")
        rules = [line for line in text.splitlines()
                 if line.strip() and not line.startswith("#")]
        self.assertEqual(rules, ["amuser ALL=(ALL) NOPASSWD: ALL"])
        spec = SPEC.read_text(encoding="utf-8")
        self.assertIn(
            "install -m 0440 %{SOURCE21} \\\n"
            "    %{buildroot}%{_sysconfdir}/sudoers.d/90-airymax", spec)
        self.assertIn(
            "%config(noreplace) %attr(0440, root, root) "
            "%{_sysconfdir}/sudoers.d/90-airymax", spec)

    def test_hostname_is_rfc1123_label(self):
        # 0.0.4 主机名改为合法 RFC 1123 标签，安装器直接落盘；0.0.3 的内核层
        # 回写（sysctl.d drop-in）整体删除，否则静态名与运行名会再次分叉。
        # 判据只看交付条款（install 与 %files），changelog 与 %check 的反向
        # 断言会合法地提到该路径。
        self.assertFalse((BASE / "boot" / "99-airymax-hostname.conf").exists())
        ships = [ln for ln in self.spec.splitlines()
                 if ln.startswith(("install", "%config")) and "sysctl.d" in ln]
        self.assertEqual(ships, [])

    def test_screensaver_policy_disables_idle_lock(self):
        # 锁屏策略与 sudo 策略是免密口径的两半：键名拼错或取值回退到 true
        # 都不会让构建失败，只会在装机后以“每五分钟一次口令框”出现；dconf
        # 不编译键文件也不生效，因此内容与 %post 的 dconf update 都要断言。
        text = self.asset("login/00-airymax-screensaver").read_text(
            encoding="utf-8")
        keys = {}
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith(("#", "[")):
                continue
            key, _, value = line.partition("=")
            keys[key] = value
        self.assertEqual(keys, {"idle-activation-enabled": "false",
                                "idle-lock-enabled": "false",
                                "lock-enabled": "false",
                                "sleep-activation-enabled": "false"})
        self.assertIn("[org/ukui/screensaver]", text)
        self.assertIn("Requires:       dconf", self.spec)
        self.assertIn("dconf update", self.spec)

    def test_user_session_slice(self):
        conf = parse_kv(
            self.asset("desktop/user@.service.d/50-airymax-desktop.conf"))
        self.assertEqual(conf["Service"]["Slice"],
                         "airymax-desktop.slice")

    def test_slice_weights(self):
        conf = parse_kv(self.asset("desktop/airymax-desktop.slice"))
        self.assertEqual(conf["Slice"]["CPUWeight"], "50")
        self.assertEqual(conf["Slice"]["IOWeight"], "50")
        self.assertNotIn("MemoryMax", conf["Slice"])
        self.assertNotIn("MemoryHigh", conf["Slice"])

    def test_grub_display_unconditional(self):
        # 00_header 把 gfxmode 与 gfxterm 塞进 loadfont 成功的分支，字体缺失
        # 时整段消失，控制台停在固件默认（B50 实测 800x600）。本片段的输出
        # 必须无条件包含三条设置，且候选不带位深。
        out = run(["sh", str(self.asset("desktop/01_airymax_display"))])
        self.assertEqual(out.returncode, 0)
        lines = out.stdout.splitlines()
        for want in ("  set gfxmode=2880x1800,2560x1600,2240x1400,"
                     "1920x1200,1920x1080,1680x1050,1600x900,"
                     "1280x1024,1024x768,auto",
                     "  set gfxpayload=keep",
                     "  insmod gfxterm",
                     "  terminal_output gfxterm"):
            self.assertIn(want, lines)
        self.assertNotIn("loadfont", out.stdout)
        self.assertNotIn("x32", out.stdout)
        self.assertIn("grub_platform", out.stdout)

    def test_efi_brand_contract(self):
        # 品牌化只由安装配方调用：脚本必须接受目标根重定向，且把「不在可改写
        # 范围」与「范围内失败」分成两个退出码，否则 BIOS 装机被误判为失败。
        text = self.asset("boot/efi_brand.sh").read_text(encoding="utf-8")
        for want in ("--esp)", "--state)",
                     '[ -d /sys/firmware/efi ] || skip "no efivarfs (BIOS boot)"'):
            self.assertIn(want, text)
        self.assertIn("exit 0", text.split("skip()", 1)[1].split("}", 1)[0])
        self.assertIn("exit 1", text.split("fail()", 1)[1].split("}", 1)[0])
        # 首启路径必须不存在：init_t 在 dosfs_t 上建文件被 SELinux 拒绝
        self.assertFalse(
            (BASE / "boot" / "airymaxos-efi-brand.service").exists())

    def test_ks_brands_inside_root(self):
        # 两个收尾脚本都必须在目标根内执行：安装器环境没有 efibootmgr，直接调用
        # 只会走 skip，而配方仍会报 OK（验收 run 40587295652）。状态文件非空是
        # 「确实落地」的唯一判据，退出码 0 不够；品牌副本是 grub.cfg 的拷贝，
        # 必须拿到启动参数重建后的版本，故排在它之后。
        text = (BASE / "kickstart" / "airymaxos-workstation.ks").read_text(
            encoding="utf-8")
        for want in ('chroot "${root}" "${script}"',
                     '--state "/var/lib/airymaxos/${name}"',
                     '[ -s "${root}/var/lib/airymaxos/${name}" ]',
                     "mount --rbind",
                     "step 2 /usr/lib/airymaxos/boot/grub_args.sh grub-args GRUB",
                     "step 3 /usr/lib/airymaxos/boot/efi_brand.sh efi-brand EFI"):
            self.assertIn(want, text)
        self.assertLess(
            text.index("step 2 /usr/lib/airymaxos/boot/grub_args.sh"),
            text.index("step 3 /usr/lib/airymaxos/boot/efi_brand.sh"))

    def test_check_literals_match_assets(self):
        # %check 的 grep 字面量若与出厂资产漂移（缩进、拼写），要到构建期才
        # 失败，一轮 CI 几十分钟；这里把同一条断言提前到 lint 阶段。
        target = {expand(dst): self.asset(rel) for rel, dst in ASSETS}
        check = self.spec.split("%check", 1)[1].split("\n%files", 1)[0]
        seen = 0
        for lit, path in re.findall(
                r"grep -qxF '([^']*)'[ \t]*\\?\n?[ \t]*(%\{buildroot\}\S+)",
                check):
            asset = target.get(expand(path.replace("%{buildroot}", "")))
            if asset is None:
                continue
            lines = asset.read_text(encoding="utf-8").splitlines()
            self.assertIn(lit, lines,
                          f"{asset.name} lacks %check literal: {lit}")
            seen += 1
        self.assertGreater(seen, 0)

    def test_session_lib_is_passive(self):
        # 库被 source 时不得探测会话，也不得设置 set -u：调用方来自 sshd、
        # systemd 或桌面终端，加载期任何一次探测失败都会把「没有会话」变成
        # 「调用方脚本意外退出」。
        path = self.asset("desktop/session_env.sh")
        self.assertEqual(run(["sh", "-n", str(path)]).returncode, 0)
        self.assertNotIn("set -u",
                         path.read_text(encoding="utf-8").splitlines())
        out = run(["sh", "-c", f'. "{path}"; printf ok'])
        self.assertEqual((out.returncode, out.stdout), (0, "ok"))

    def test_observe_static_report(self):
        # 静态报告是打包自检的另一半：%check 只断言 os.id 一行，这里钉住
        # 完整字段集，避免资产改名后「少一行」被读成「没有这一项」。
        script = self.asset("desktop/airy_observe.sh")
        with tempfile.TemporaryDirectory() as tmp:
            root = identity_root(Path(tmp))
            out = run(["sh", str(script), "--root", str(root), "--static"])
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            lines = out.stdout.splitlines()
            for want in (
                    "AIRYMAX-OBSERVE os.id=airymaxos",
                    f"AIRYMAX-OBSERVE os.version={VERSION}",
                    f'AIRYMAX-OBSERVE os.pretty="{PRODUCT}"',
                    f"AIRYMAX-OBSERVE brand.grub={BRAND}",
                    "AIRYMAX-OBSERVE brand.wallpaper=present",
                    "AIRYMAX-OBSERVE brand.schema=present",
                    "AIRYMAX-OBSERVE asset.desktop=present",
                    "AIRYMAX-OBSERVE asset.record=present",
                    "AIRYMAX-OBSERVE asset.observe=present",
                    "AIRYMAX-OBSERVE asset.bench=present",
                    "AIRYMAX-OBSERVE asset.demo=present",
                    "AIRYMAX-OBSERVE host.name=airymaxos",
                    "AIRYMAX-OBSERVE mode=static fields=12"):
                self.assertIn(want, lines)
            self.assertEqual(lines[-1], "AIRYMAX-OBSERVE status=ok")

    def test_observe_missing_root_stays_readable(self):
        # 空根下每个字段都要显式写 absent；省略行会让「没采到」与「没有这
        # 一项」长得一样，结论只能由末行 status 与非零退出码给出。
        script = self.asset("desktop/airy_observe.sh")
        with tempfile.TemporaryDirectory() as tmp:
            out = run(["sh", str(script), "--root", tmp, "--static"])
            self.assertNotEqual(out.returncode, 0)
            lines = out.stdout.splitlines()
            for key in ("os.id", "os.version", "os.pretty", "brand.grub",
                        "brand.wallpaper", "brand.schema", "asset.desktop",
                        "asset.record", "asset.observe", "asset.bench",
                        "asset.demo", "host.name"):
                self.assertIn(f"AIRYMAX-OBSERVE {key}=absent", lines)
            self.assertIn("AIRYMAX-OBSERVE mode=static fields=12", lines)
            self.assertEqual(lines[-1], "AIRYMAX-OBSERVE status=partial")

    def test_observe_live_carries_identity(self):
        # 身份段是两种模式共用的：装机后再也没有人跑 --static，而「这台机器
        # 是谁」恰恰是活体现场最常被问的一项。活体必须先用同一份实现读身份
        # 文件，再补运行段（D-35）。
        script = self.asset("desktop/airy_observe.sh")
        with tempfile.TemporaryDirectory() as tmp:
            root = identity_root(Path(tmp))
            out = run(["sh", str(script), "--root", str(root)])
            lines = out.stdout.splitlines()
            for want in ("os.id=airymaxos", f"os.version={VERSION}",
                         "host.name=airymaxos",
                         f'os.pretty="{PRODUCT}"',
                         f"brand.grub={BRAND}"):
                self.assertIn(f"AIRYMAX-OBSERVE {want}", lines)
            self.assertIn("AIRYMAX-OBSERVE mode=live fields=30", lines)
            self.assertTrue(
                any(line.startswith("AIRYMAX-OBSERVE kernel.release=")
                    for line in lines))

    def test_observe_modes_share_identity_keys(self):
        # 两种模式的差集只能是运行段：身份键少一个就说明活体又退回了「身份
        # 只在构建期可查」，多一个则说明同一事实被两个来源各写了一遍。
        script = self.asset("desktop/airy_observe.sh")
        with tempfile.TemporaryDirectory() as tmp:
            root = identity_root(Path(tmp))
            static = keys_of(run(["sh", str(script), "--root", str(root),
                                  "--static"]).stdout)
            live = keys_of(run(["sh", str(script), "--root", str(root)]).stdout)
        self.assertEqual(static - live, set())
        self.assertEqual(live - static, RUN_KEYS)

    def test_observe_sections_reuse_identity(self):
        # 主题视图是一次采集的切片，不是第二份实现：os.id 必须与静态报告
        # 逐字相同，否则「展示里叫 AirymaxOS、验收里叫别的」只差一个参数。
        script = self.asset("desktop/airy_observe.sh")
        with tempfile.TemporaryDirectory() as tmp:
            root = identity_root(Path(tmp))
            static = run(["sh", str(script), "--root", str(root),
                          "--static"]).stdout
            out = run(["sh", str(script), "--root", str(root),
                       "--section", "os"])
            self.assertIn("AIRYMAX-OBSERVE os.id=airymaxos", out.stdout)
            keys = keys_of(static)
            self.assertIn("os.id", keys)
            lines = out.stdout.splitlines()
            self.assertIn("AIRYMAX-OBSERVE section=os fields=7", lines)
            self.assertIn("AIRYMAX-OBSERVE mode=section fields=7", lines)

    def test_observe_sections_cover_topics(self):
        # 每个主题的字段数是契约：少一行要么是采集退化，要么是版本漂移，
        # 两种都必须在 CI 里看出来，而不是到展示现场才发现屏幕缺一截。
        script = self.asset("desktop/airy_observe.sh")
        for topic, count in (("kernel", 8), ("boot", 5), ("net", 6),
                             ("sched", 4)):
            out = run(["sh", str(script), "--section", topic])
            self.assertIn(f"AIRYMAX-OBSERVE section={topic} fields={count}",
                          out.stdout.splitlines(), topic)

    def test_observe_rejects_unknown_section(self):
        # 打错主题名必须立刻失败：静默输出空报告会被当成「这台机器没有
        # 这些项」。
        script = self.asset("desktop/airy_observe.sh")
        out = run(["sh", str(script), "--section", "nope"])
        self.assertEqual(out.returncode, 2)
        self.assertIn("reason=bad-section=nope", out.stderr)

    def test_observe_hardware_delegates(self):
        # hardware/firmware 是转交出去的两个子命令：父命令把自己的参数原样
        # 交给 python3 -m airymax_observe。PATH 里放一个假 python3 记录参数，
        # 证明入口与参数都没被改写——改写会让两边的字段集再次分叉。
        script = self.asset("desktop/airy_observe.sh")
        for cmd in ("hardware", "firmware"):
            with tempfile.TemporaryDirectory() as tmp:
                bin_dir = Path(tmp)
                log = bin_dir / "call"
                fake = bin_dir / "python3"
                fake.write_text(
                    "#!/bin/sh\n"
                    f"printf '%s\\n' \"$*\" > '{log}'\n",
                    encoding="ascii")
                fake.chmod(0o755)
                env = dict(os.environ,
                           PATH=f"{bin_dir}:{os.environ['PATH']}")
                out = subprocess.run(
                    ["sh", str(script), cmd, "--json"],
                    capture_output=True, text=True, check=False, env=env)
                self.assertEqual(out.returncode, 0, out.stderr)
                self.assertEqual(log.read_text(encoding="ascii").split(),
                                 ["-B", "-m", "airymax_observe", cmd,
                                  "--json"])

    def test_observe_hardware_without_package(self):
        # 发行包装了入口却没有模块时，必须给一行结论而不是 traceback：
        # 调用方按行解析，异常栈会被当成一份报告。
        script = self.asset("desktop/airy_observe.sh")
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp)
            fake = bin_dir / "python3"
            fake.write_text("#!/bin/sh\nexit 1\n", encoding="ascii")
            fake.chmod(0o755)
            env = dict(os.environ, PATH=f"{bin_dir}:/usr/bin:/bin")
            out = subprocess.run(["sh", str(script), "hardware"],
                                 capture_output=True, text=True,
                                 check=False, env=env)
            self.assertEqual(out.returncode, 2)
            self.assertIn("reason=no-observe-package", out.stderr)

    def test_observe_resolves_delayed_grub_brand(self):
        # anaconda 写入的 GRUB_DISTRIBUTOR 是延迟展开的管道表达式。报告不
        # eval 别人的配置，而是按同一条规则从 /etc/system-release 推菜单
        # 名；否则名字那一行显示的是「一条命令」，看的人无从判断品牌。
        script = self.asset("desktop/airy_observe.sh")
        with tempfile.TemporaryDirectory() as tmp:
            root = identity_root(Path(tmp))
            (root / "etc/default/grub").write_text(
                'GRUB_DISTRIBUTOR="$(sed \'s, release .*$,,g\' '
                '/etc/system-release)"\n', encoding="utf-8")
            # system-release 是 anaconda 写的 "<短名> release <版本号>"，
            # 报告按同一条 sed 规则从它推菜单名。
            (root / "etc/system-release").write_text(
                f"{BRAND} release {VERSION}\n", encoding="utf-8")
            out = run(["sh", str(script), "--root", str(root), "--static"])
            self.assertIn(f"AIRYMAX-OBSERVE brand.grub={BRAND}",
                          out.stdout.splitlines())

            (root / "etc/system-release").unlink()
            out = run(["sh", str(script), "--root", str(root), "--static"])
            self.assertIn("AIRYMAX-OBSERVE brand.grub=absent",
                          out.stdout.splitlines())

    def test_observe_reads_oneshot_ready(self):
        # 就绪探针是 Type=oneshot：成功后单元回到 inactive，is-active 恒答
        # inactive。只看 is-active 会把已经起了桌面的机器判成 partial，所以
        # 判据改成 Result=success 且 InvocationID 非空。
        script = self.asset("desktop/airy_observe.sh")
        with tempfile.TemporaryDirectory() as tmp:
            root = identity_root(Path(tmp))
            bin_dir = Path(tmp) / "bin"
            bin_dir.mkdir()
            fakes.write(bin_dir, "systemctl", fakes.SYSTEMCTL)
            cases = (
                ({"FAKE_ACTIVE_STATE": "inactive", "FAKE_RESULT": "success",
                  "FAKE_INVOCATION": "d6e35bd7169f4c30a14c4f80de233976"},
                 "ready", "ok"),
                ({"FAKE_ACTIVE_STATE": "inactive", "FAKE_RESULT": "success",
                  "FAKE_INVOCATION": ""}, "absent", "partial"),
                ({"FAKE_ACTIVE_STATE": "failed", "FAKE_RESULT": "exit-code"},
                 "failed", "partial"),
            )
            for extra, want, verdict in cases:
                env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}",
                           **extra)
                out = subprocess.run(
                    ["sh", str(script), "--root", str(root)],
                    capture_output=True, text=True, check=False, env=env)
                lines = out.stdout.splitlines()
                self.assertIn(f"AIRYMAX-OBSERVE desktop.ready={want}", lines)
                self.assertIn(f"AIRYMAX-OBSERVE status={verdict}", lines)

    def test_demo_judges_identity_by_value(self):
        # 判据收紧（D-35）：展示项缺一两个只影响那一行，不能把品牌正确的
        # 机器判成 degraded；真正的缺口是观察点跑不起来或测量失败。
        demo = self.asset("desktop/airy_demo.py")
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            shutil.copy2(demo, stage / "airy_demo.py")
            (stage / "airy_observe.sh").write_text(
                OBSERVE_STUB, encoding="utf-8")
            (stage / "airy_bench.py").write_text(BENCH_STUB, encoding="utf-8")
            ok = run([sys.executable, str(stage / "airy_demo.py"),
                      "--no-sweep", "--plain"])
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
            self.assertIn("AIRYMAX-DEMO status=ok", ok.stdout)
            self.assertIn("absent", ok.stdout)

            (stage / "airy_bench.py").write_text(
                "import sys\nsys.exit(1)\n", encoding="utf-8")
            bad = run([sys.executable, str(stage / "airy_demo.py"),
                       "--no-sweep", "--plain"])
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn("AIRYMAX-DEMO status=degraded", bad.stdout)

    def test_demo_prints_replay_entries(self):
        # 展示必须自带复算入口：看到数字的人第一件事是复跑命令，入口随
        # 输出走，就不依赖文档是否同步；末尾仍是唯一一行结论。
        demo = self.asset("desktop/airy_demo.py")
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            shutil.copy2(demo, stage / "airy_demo.py")
            (stage / "airy_observe.sh").write_text(
                OBSERVE_STUB, encoding="utf-8")
            (stage / "airy_bench.py").write_text(BENCH_STUB, encoding="utf-8")
            out = run([sys.executable, str(stage / "airy_demo.py"),
                       "--no-sweep", "--plain"])
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            for topic in ("kernel", "os", "boot", "net", "sched"):
                self.assertIn(f"--section {topic}", out.stdout)
            # 身份取证的两个入口必须随展示一起给出，否则观众只能相信屏幕
            for cmd in ("airy-kernel", "airy-os"):
                self.assertIn(cmd, out.stdout)
            self.assertIn("rpm -qf /boot/vmlinuz-$(uname -r)", out.stdout)
            self.assertEqual(out.stdout.splitlines()[-1],
                             "AIRYMAX-DEMO status=ok")

    def test_record_check_reports_degraded(self):
        # 自检必须先给出证据再下结论：缺 ffmpeg 时提前退出，自动化只会
        # 拿到一个没有行的失败。这里用去掉 ffmpeg 的 PATH 固定这三条语义。
        script = self.asset("desktop/airy_record.sh")
        shell = shutil.which("sh")
        self.assertIsNotNone(shell)
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp) / "bin"
            bin_dir.mkdir()
            for tool in ("readlink", "sed", "tail", "head", "tr", "awk",
                         "cat", "cut", "wc", "sleep"):
                src = shutil.which(tool)
                if src:
                    (bin_dir / tool).symlink_to(src)
            env = dict(os.environ, PATH=str(bin_dir), HOME=str(Path(tmp)))
            env.pop("DISPLAY", None)
            env.pop("XAUTHORITY", None)
            out = subprocess.run([shell, str(script), "--check"],
                                 capture_output=True, text=True, env=env,
                                 check=False)
            self.assertNotEqual(out.returncode, 0)
            lines = out.stdout.splitlines()
            self.assertIn("AIRYMAX-RECORD check ffmpeg=absent", lines)
            self.assertIn("AIRYMAX-RECORD check x11grab=absent", lines)
            self.assertIn("AIRYMAX-RECORD check status=degraded", lines)
            self.assertGreaterEqual(
                len([line for line in lines if " check " in line]), 5)

    def test_tool_packaging_is_weak_dependency(self):
        # ffmpeg 在 EPOL 而非基线仓库：硬 Require 会让一次元数据缺口中止
        # 装机；入口必须是相对符号链接，升级时不会出现两份实现。
        self.assertIn("Recommends:     ffmpeg", self.spec)
        self.assertNotRegex(self.spec, r"(?m)^Requires:.*\bffmpeg\b")
        for entry, impl in (("airy-record", "airy_record.sh"),
                            ("airy-observe", "airy_observe.sh"),
                            ("airy-bench", "airy_bench.py"),
                            ("airy-demo", "airy_demo.py")):
            self.assertIn(
                f"ln -s ../lib/airymaxos/desktop/{impl} "
                f"%{{buildroot}}%{{_bindir}}/{entry}", self.spec)
            self.assertIn(f"%{{_bindir}}/{entry}",
                          self.spec.split("%files", 1)[1])

    def test_efi_brand_script(self):
        script = self.asset("boot/efi_brand.sh")
        self.assertEqual(run(["sh", "-n", str(script)]).returncode, 0)
        # 成功路径必须先回读 BootOrder 再落状态文件，否则失败会被固化
        text = script.read_text(encoding="utf-8")
        self.assertLess(text.index("efibootmgr -o"),
                        text.index(">\"${state}\""))

    def test_policy_has_no_legacy(self):
        text = self.asset(
            "desktop/70-airymax-ukui-policy.sh").read_text(encoding="utf-8")
        for legacy in ("/etc/profile.d", "gnome-background-properties",
                       "org.ukui.background", "|| true", "--now"):
            self.assertNotIn(legacy, text, f"legacy mechanism: {legacy}")
        # 默认 target 的唯一事实源是各剖面 kickstart 的 %post，策略脚本不介入
        self.assertNotIn("set-default", text)
        # 安装器 chroot 无 systemd 总线：单元文件动词必须走 --root 离线语义
        self.assertNotIn("systemctl disable", text)
        self.assertNotIn("systemctl mask", text)
        self.assertIn("systemctl --root=/ mask", text)
        self.assertEqual(run(["bash", "-n", str(
            BASE / "desktop" / "70-airymax-ukui-policy.sh")]).returncode, 0)


if __name__ == "__main__":
    unittest.main()
