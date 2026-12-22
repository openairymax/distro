# SPDX-License-Identifier: GPL-3.0-or-later
# ===========================================================================
# ukui-sidebar.spec — AirymaxOS 的上游重建配方
#
# 本配方不新增源码：源码包取自 openEuler 24.03 LTS SP3 EPOL 的同名
# src.rpm，补丁序列与上游保持一致，只叠加一个下游补丁：
#
#   Patch300  单例 GSettings 信号连接补回接收者上下文：StyleGsetting
#             等 Q_GLOBAL_STATIC 单例的生命周期不受控件约束，lambda 捕获
#             this 后连接只跟随单例，控件销毁后样式变化会调用悬空 this
#             并触发 SIGSEGV（本次为通知插件内的 ukui-sidebar）。
#
# 事实源：tarball 不入库，source-rpm 声明用官方 src.rpm 的摘要传递性钉住
# 成员内容；补丁随本目录入库，逐字节可复算。
#
# Release 必须写全基底的发行标记（5.oe2403sp3.airy1），不能用
# %{?dist}：构建容器不定义 dist 宏，该写法会折叠成 5.airy1，在 RPM 的
# EVR 比较里低于基底 5.oe2403sp3（'a' < 'o'），求解器会选上游未打补丁
# 的包，补丁静默丢失。写全后既高于基底，也不会与基底同 EVR。
#
# License 写 GPL-3.0-or-later：上游 spec 声明 GPL-3+，源码树
# debian/copyright 为 GPL-3+，SPDX 记为 GPL-3.0-or-later。
# ===========================================================================

# spec-lint: source-rpm ukui-sidebar-3.3.0.tar.gz https://repo.openeuler.org/openEuler-24.03-LTS-SP3/EPOL/main/source/Packages/ukui-sidebar-3.3.0-5.oe2403sp3.src.rpm f23f967c7dc57f9dfcf25e00a261f0fbc91943c5722ff979f5066f619b787a62

Name:           ukui-sidebar
Version:        3.3.0
Release:        5.oe2403sp3.airy1
Summary:        parallels toolbox for UKUI
License:        GPL-3.0-or-later
URL:            http://www.ukui.org
Source0:        %{name}-%{version}.tar.gz
Patch01:        0001-fix-get-Weather-error.patch
Patch02:        0002-fix-userinfo-error-in-sidebar.patch
Patch300:       fix-singleton-signal-context.patch
BuildRequires:  glib2-devel
BuildRequires:  qt5-qtbase-devel
BuildRequires:  qt5-qtsvg-devel
BuildRequires:  qt5-qtmultimedia-devel
BuildRequires:  qt5-qttools-devel
BuildRequires:  gsettings-qt-devel
BuildRequires:  dconf-devel
BuildRequires:  libX11-devel
BuildRequires:  kf5-kwindowsystem-devel
BuildRequires:  libqtxdg-devel
BuildRequires:  ukui-interface

%description
 The ukui-sidebar is mainly used in the desktop operating system.
 It pops up from the right side of the desktop in the form of a tray,
 displaying some application notification messages and some cutting
 storage information.

%prep
%autosetup -n %{name}-%{version} -p1

%build
mkdir build && cd build
%{qmake_qt5} ..
%{make_build}

%install
rm -rf %{buildroot}
cd %{_builddir}/%{name}-%{version}/build
%{make_install} INSTALL_ROOT=%{buildroot}

%clean
rm -rf %{buildroot}

%postun
set -e

home="/home/"

db_file="/.config/ukui/Clock_database.db"
feedback="/.config/ukui/url.conf"

for file in $(ls /home)
do
  db_file_path=${home}${file}${db_file}
  feedback_path=${home}${file}${feedback}
  if [  -f "$db_file_path" ]; then
 	rm "$db_file_path"
  fi
  if [  -f "$feedback_path" ]; then
 	rm "$feedback_path"
  fi
done

%files
%doc debian/copyright debian/changelog
%{_sysconfdir}/xdg/autostart/ukui-sidebar.desktop
%{_bindir}/*
%{_libdir}/ukui-sidebar
%{_datadir}/ukui-sidebar*
%{_datadir}/glib-2.0/schemas/

%changelog
* Tue Dec 22 2026 Decheng Li <lidecheng@spharx.cn> - 3.3.0-5.oe2403sp3.airy1
- Add Patch300: bind singleton GSettings signal connections to receiver context

* Fri Jun 30 2023 peijiankang <peijiankang@kylinos.cn> - 3.3.0-5
- Type:bugfix
- ID:NA
- SUG:NA
- DESC: add 0002-fix-userinfo-error-in-sidebar.patch

* Sat Jun 17 2023 huayadong <huayadong@kylinos.cn> - 3.3.0-4
- remove Recommends: ukui-notebook ukylin-feedback-client ukui-clock

* Fri Feb 10 2023 peijiankang <peijiankang@kylinos.cn> - 3.3.0-3
- add build debuginfo and debugsource

* Thu Jan 12 2023 peijiankang <peijiankang@kylinos.cn> - 3.3.0-2
- fix get Weather error

* Mon Oct 31 2022 peijiankang <peijiankang@kylinos.cn> - 3.3.0-1
- update version to 3.3.0
