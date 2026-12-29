# SPDX-License-Identifier: GPL-2.0-or-later
# ===========================================================================
# ukui-media.spec — AirymaxOS 的上游重建配方
#
# 本配方不新增源码：源码包取自 openEuler 24.03 LTS SP3 EPOL 的同名
# src.rpm，官方补丁序列与上游保持一致，叠加两个下游补丁：
#
#   Patch05  音量控制小程序的 PulseAudio sink 生命周期：sinkCb() 把
#            指向回调栈帧内 pa_sink_info 的裸指针存入 m_pDefaultSink，
#            回调返回后该指针悬空；后续音量设置与初始化路径读取
#            m_pDefaultSink->volume 命中已释放内存，在高负载启动窗口
#            触发 SIGSEGV（ukui-volume-con dumped core）。改为在默认
#            sink 更新时复制 pa_cvolume/channel_map 到对象自有成员，
#            并为输入/流音量构造独立的零初始化 pa_cvolume，通道数限制
#            在 PA_CHANNELS_MAX 内。
#
#   Patch06  音量小程序的噪声抑制参数硬编码 aec_method=webrtc，而
#            openEuler pulseaudio 17.0 只编入 speex/null/adrian，开机
#            默认开噪声抑制（org.ukui.sound dns-noise-reduction=true）
#            会反复报 Invalid echo canceller implementation 'webrtc'。
#            改为已编入的 speex，并显式 channels=1 满足 speex 预处理
#            的单声道约束，保留 source_name=noiseReduceSource 契约。
#
# 事实源：tarball 不入库，source-rpm 声明用官方 src.rpm 的摘要传递性钉住
# 成员内容；补丁随本目录入库，逐字节可复算。
#
# Release 必须写全基底的发行标记（5.oe2403sp3.airy3），不能用带 dist 的
# 写法：构建容器不定义 dist 宏，那种写法会折叠成 5.airy1，在 RPM 的 EVR
# 比较里低于基底 5.oe2403sp3（'a' < 'o'），求解器会选上游未打补丁的包，
# 补丁静默丢失。写全后既高于基底，也不会与基底同 EVR。
# ===========================================================================
# spec-lint: source-rpm ukui-media-3.1.0.tar.gz https://repo.openeuler.org/openEuler-24.03-LTS-SP3/EPOL/main/source/Packages/ukui-media-3.1.0-5.oe2403sp3.src.rpm 05131c40b1a23f19cb18e2140eb82efdbcada4b45905eb9bbd2092e2dc9d903f

Name:          ukui-media
Version:       3.1.0
Release:       5.oe2403sp3.airy3
Summary:       UKUI media utilities
License:       GPL-2.0-or-later and GPL-3.0-or-later and BSD-3-Clause
URL:           http://www.ukui.org
Source0:       %{name}-%{version}.tar.gz
Patch01:       0001-fix-compile-error-of-ukui-media.patch
Patch02:       0002-fix-ukui-volume-control-applet-qt-work-error.patch
Patch03:       0003-fix-coredump-of-ukui-volume-control-applet-qt.patch
Patch04:       0004-fix-first-install-volume-not-mute.patch
Patch05:       0005-fix-sink-info-use-after-free.patch
Patch06:       0006-use-available-speex-aec.patch
Patch07:       0007-avoid-duplicate-echo-cancel-load.patch
BuildRequires: intltool
BuildRequires: qt5-qtbase-devel
BuildRequires: gsettings-qt-devel
BuildRequires: glib2-devel
BuildRequires: libxml2-devel
BuildRequires: qt5-qtsvg-devel
BuildRequires: libqtxdg-devel
BuildRequires: qt5-qtmultimedia-devel
BuildRequires: qt5-qtmultimedia
BuildRequires: kf5-kwindowsystem-devel
BuildRequires: ukui-interface
BuildRequires: qt5-qttools-devel
BuildRequires: alsa-lib-devel
BuildRequires: pulseaudio-libs-devel
BuildRequires: dconf-devel
BuildRequires: libcanberra-devel
BuildRequires: libukcc-devel
BuildRequires: qt5-qtx11extras-devel

Requires: ukui-media-common = %{version}
Requires: ukui-control-center
Requires: glib2

Recommends: alsa-utils sound-theme-freedesktop

%description
UKUI media utilities provide the audio mixer, the volume control applet
and the media control LED service.

%package common
Summary:    UKUI media utilities (common files)
Requires:   %{name}%{?_isa} = %{version}-%{release}

%description common
UKUI media utilities are the audio mixer and the volume control applet.

This package contains the common files.

%prep
%autosetup -n %{name}-%{version} -p1

%build
mkdir -p build
pushd build
%{qmake_qt5} ..
%{make_build}
popd

%install
pushd build
%{make_install} INSTALL_ROOT=%{buildroot}
popd

%clean
rm -rf %{buildroot}

%post
glib-compile-schemas %{_datadir}/glib-2.0/schemas/ &> /dev/null || :

%files
%{_bindir}/ukui-volume-control-applet-qt
%{_bindir}/ukui-media-control-led
%{_datadir}/ukui-media/translations/
%{_datadir}/ukui-media/img/
%{_datadir}/ukui-media/qss/
%{_datadir}/ukui-media/scripts/
%{_datadir}/glib-2.0/schemas/org.ukui.audio.gschema.xml
%{_datadir}/glib-2.0/schemas/org.ukui.media.sound.gschema.xml
%{_datadir}/glib-2.0/schemas/org.ukui.sound.gschema.xml
%{_datadir}/sounds/*
%{_datadir}/ukui-media/sounds/*
/lib/systemd/system/ukui-media-control-mute-led.service
%{_libdir}/ukui-control-center/libaudio.so

%files common
%{_sysconfdir}/xdg/autostart/

%changelog
* Tue Dec 29 2026 SPHARX <dev@spharx.com> - 3.1.0-5.oe2403sp3.airy3
- Fix Patch07: keep isLoadEchoCancel across refresh callbacks until unload

* Mon Dec 28 2026 SPHARX <dev@spharx.com> - 3.1.0-5.oe2403sp3.airy2
- Add Patch07: restore echo-cancel load guards to prevent duplicate modules

* Mon Dec 28 2026 SPHARX <dev@spharx.com> - 3.1.0-5.oe2403sp3.airy1
- Add Patch05: copy default sink volume instead of retaining callback pointer
- Add Patch06: use compiled-in speex AEC with channels=1 instead of webrtc

* Thu May 09 2024 douyan <douyan@kylinos.cn> - 3.1.0-5
- add 0004-fix-first-install-volume-not-mute.patch

* Fri Feb 10 2023 peijiankang <peijiankang@kylinos.cn> - 3.1.0-4
- fix coredump of ukui-volume-control-applet-qt

* Tue Jan 03 2023 lvfei <lvfei@kylinos.cn> - 3.1.0-3
- update Source0 Url

* Tue Jan 03 2023 peijiankang <peijiankang@kylinos.cn> - 3.1.0-2
- fix ukui-volume-control-applet-qt work error

* Mon Dec 05 2022 peijiankang <peijiankang@kylinos.cn> - 3.1.0-1
- update version to 3.1.0

* Thu Jul 28 2022 tanyulong <tanyulong@kylinos.cn> - 3.0.2-18
- Add compilation dependencies: libpulse

* Thu Jul 28 2022 tanyulong <tanyulong@kylinos.cn> - 3.0.2-17
- modify and update desktop file

* Thu Apr 28 2022 wangyueliang <wangyueliang@kylinos.cn> - 3.0.2-16
- Improve the project according to the requirements of compliance improvement.

* Tue Apr 19 2022 pei-jiankang <peijiankang@kylinos.cn> - 3.0.2-15
- modify ukui-media install error

* Sat Apr 02 2022 tanyulong <tanyulong@kylinos.cn> - 3.0.2-14
- add yaml file

* Mon Mar 28 2022 huayadong <huayadong@kylinos.cn> - 3.0.2-13
- Add DBUS interface to send plug-in signal for Kirin recording

* Mon Sep 27 2021 peijiankang<peijiankang@kylinos.cn> - 3.0.2-12
- repair the problem of adjusting animation freeze

* Sun Sep 26 2021 peijiankang<peijiankang@kylinos.cn> - 3.0.2-11
- return version to 3.0.2-2

* Sun Sep 26 2021 peijiankang<peijiankang@kylinos.cn> - 3.0.2-10
- repair the input device is not find of recorder

* Wed Jul 14 2021 tanyulong<tanyulong@kylinos.cn> - 3.0.2-9
- Set the app name and icon for Kirin Recording

* Tue Jul 13 2021 tanyulong<tanyulong@kylinos.cn> - 3.0.2-8
- fix probabilistic crash when keyboard keys are mute

* Mon Jul 12 2021 tanyulong<tanyulong@kylinos.cn> - 3.0.2-7
- Solve the problem of dragging the slider to adjust the microphone volume

* Mon Jul 12 2021 tanyulong<tanyulong@kylinos.cn> - 3.0.2-6
- Solve the problem of adjusting animation freeze to adjust the sound

* Fri Jul 9 2021 tanyulong<tanyulong@kylinos.cn> - 3.0.2-5
- update gsetting add org.ukui.sound.gschema.xml

* Fri Jul 9 2021 tanyulong<tanyulong@kylinos.cn> - 3.0.2-4
- Add a detection mechanism to terminate when PulseAudio exits abnormally

* Thu Jul 8 2021 tanyulong<tanyulong@kylinos.cn> - 3.0.2-3
- Fix the right menu without frosted glass

* Mon Dec 7 2020 lvhan <lvhan@kylinos.cn> - 3.0.2-2
- fix vol icon bug

* Mon Oct 26 2020 douyan <douyan@kylinos.cn> - 3.0.2-1
- update to upstream version 3.0.1-1+1026

* Mon Sep 14 2020 douyan <douyan@kylinos.cn> - 2.0.4-1
- update to upstream version 2.0.4-2+0806

* Thu Jul 9 2020 douyan <douyan@kylinos.cn> - 2.0.3-1
- Init package for openEuler
