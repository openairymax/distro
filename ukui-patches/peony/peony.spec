# SPDX-License-Identifier: GPL-3.0-or-later
# ===========================================================================
# peony.spec — AirymaxOS 的上游重建配方
#
# 本配方不新增源码：源码包取自 openEuler 24.03 LTS SP3 EPOL 的同名
# src.rpm，官方补丁序列与上游保持一致，只叠加一个下游补丁：
#
#   Patch300  侧边栏 QThread 生命周期：querySharedFolders() 在收到工作线程
#             信号后立即 delete 仍在运行的线程对象，QThread 析构以 qFatal
#             终止进程（QThread: Destroyed while thread is still running）；
#             卸载/弹出路径的线程从不退出也从不回收。改由 finished 信号
#             触发 quit 与 deleteLater，工作完成与对象销毁解耦。
#
# 事实源：tarball 不入库，source-rpm 声明用官方 src.rpm 的摘要传递性钉住
# 成员内容；补丁随本目录入库，逐字节可复算。
#
# Release 必须写全基底的发行标记（8.oe2403sp3.airy1），不能用
# %{?dist}：构建容器不定义 dist 宏，该写法会折叠成 8.airy1，在 RPM 的
# EVR 比较里低于基底 8.oe2403sp3（'a' < 'o'），求解器会选上游未打补丁
# 的包，补丁静默丢失。写全后既高于基底，也不会与基底同 EVR。
#
# License 沿用上游 spec 的复合声明：主包 GPL-3.0-or-later，源码内
# 另含 MIT 与 BSD-3-Clause 文件，libpeony3/libpeony-dev 为 LGPL-3.0-or-later。
# ===========================================================================

# spec-lint: source-rpm peony-3.10.0.tar.gz https://repo.openeuler.org/openEuler-24.03-LTS-SP3/EPOL/main/source/Packages/peony-3.10.0-8.oe2403sp3.src.rpm 86dd19408f5762aeae83035a5b44a1ab0baa373db64dff8799ec58042533cf8f

Name:           peony
Version:        3.10.0
Release:        8.oe2403sp3.airy1
Summary:        file Manager for the UKUI desktop
License:        GPL-3.0-or-later and MIT and BSD-3-Clause
URL:            http://www.ukui.org
Source0:        %{name}-%{version}.tar.gz
Patch01:        0001-fix-share-error-of-peony.patch
Patch02:        0001-peony-fix-segment-fault-when-rapidly-open-windows.patch
Patch03:        0001-peony-fix-a-problem-that-failed-to-switch-between-si.patch
Patch04:        0001-readd-function-to-set-file-executable-permission.patch
Patch05:        0001-Fix-inaccurate-translation-about-file-renamed-to-be-.patch
Patch06:        0001-peony-fix-wrong-operators-used.patch
Patch300:       300-fix-sidebar-thread-lifecycle.patch
BuildRequires:  libudisks2-devel
BuildRequires:  libnotify-devel
BuildRequires:  gtk2-devel
BuildRequires:  pkgconf-pkg-config
BuildRequires:  qt5-qtbase-devel
BuildRequires:  qt5-qtbase-private-devel
BuildRequires:  qtchooser
BuildRequires:  glib2-devel
BuildRequires:  qt5-qtx11extras-devel
BuildRequires:  gsettings-qt-devel
BuildRequires:  poppler-devel
BuildRequires:  poppler-qt5-devel
BuildRequires:  kf5-kwindowsystem-devel
BuildRequires:  libcanberra-devel
BuildRequires:  openssl-devel
BuildRequires:  kf5-kwayland
BuildRequires:  kf5-kwayland-devel
BuildRequires:  wayland-devel
BuildRequires:  qt5-qttools-devel
BuildRequires:  ukui-interface
BuildRequires:  bamf-devel
BuildRequires:  qt5-qtsvg-devel
BuildRequires:  qt5-qtdeclarative-devel

Requires: peony-common, libpeony3
Requires: qt5-qttranslations
Requires: gvfs, dvd+rw-tools ,libcanberra-devel

%description
 Peony is the official file manager for the UKUI desktop. It allows one
 to browse directories, preview files and launch applications associated
 with them. It is also responsible for handling the icons on the UKUI
 desktop. It works on local and remote filesystems.

%package common
Summary:     file manager for the UKUI desktop (common files)
License:     GPL-3.0-or-later

%description common
 Peony is the official file manager for the UKUI desktop. It allows one
 to browse directories, preview files and launch applications associated
 with them. It is also responsible for handling the icons on the UKUI
 desktop. It works on local and remote filesystems.
 .
 This package contains the architecture independent files.

%package -n libpeony3
Summary:     libraries for Peony components
License:     LGPL-3.0-or-later and MIT and BSD-3-Clause
Provides: libpeony

%description -n libpeony3
 Peony is the official file manager for the UKUI desktop. It allows one
 to browse directories, preview files and launch applications associated
 with them. It is also responsible for handling the icons on the UKUI
 desktop. It works on local and remote filesystems.
 .
 This package contains a few runtime libraries needed by Peony's
 extensions

%package -n libpeony-dev
Summary:     libraries for Peony components (development files)
License:     LGPL-3.0-or-later and MIT and BSD-3-Clause
Provides: libpeony

%description -n libpeony-dev
 Peony is the official file manager for the UKUI desktop. It allows one
 to browse directories, preview files and launch applications associated
 with them. It is also responsible for handling the icons on the UKUI
 desktop. It works on local and remote filesystems.
 .
 This package contains the development files for the libraries needed
 by Peony's extensions.

%prep
%autosetup -n %{name}-%{version} -p1

%build
%{qmake_qt5}
%{make_build}

%install
rm -rf $RPM_BUILD_ROOT
%{make_install} INSTALL_ROOT=%{buildroot}

#peony-common
mkdir -p %{buildroot}/usr/share/dbus-1/interfaces
mkdir -p %{buildroot}/usr/share/dbus-1/services
mkdir -p %{buildroot}/usr/share/peony-qt
mkdir -p %{buildroot}/usr/share/peony-qt-desktop
mkdir -p %{buildroot}/usr/share/kylin-user-guide/data/guide/peony

cp -r %{_builddir}/%{name}-%{version}/peony-qt-desktop/freedesktop-dbus-interfaces.xml %{buildroot}/usr/share/dbus-1/interfaces
cp -r %{_builddir}/%{name}-%{version}/peony-qt-desktop/org.ukui.freedesktop.FileManager1.service %{buildroot}/usr/share/dbus-1/services
cp -r %{_builddir}/%{name}-%{version}/translations/peony-qt/* %{buildroot}/usr/share/peony-qt
cp -r %{_builddir}/%{name}-%{version}/translations/peony-qt-desktop/* %{buildroot}/usr/share/peony-qt-desktop
cp -r %{_builddir}/%{name}-%{version}/data/peony/* %{buildroot}/usr/share/kylin-user-guide/data/guide/peony/

#libpeony3
mkdir -p %{buildroot}/usr/share/libpeony-qt
cp -r %{_builddir}/%{name}-%{version}/translations/libpeony-qt/* %{buildroot}/usr/share/libpeony-qt

%clean
rm -rf $RPM_BUILD_ROOT

%files
%{_prefix}/bin/*
%{_datadir}/applications/*

%files common
%doc debian/copyright debian/changelog
%{_datadir}/dbus-1/interfaces/*
%{_datadir}/dbus-1/services/*
%{_datadir}/glib-2.0/schemas/org.ukui.peony.settings.gschema.xml
%{_datadir}/glib-2.0/schemas/org.ukui.peony.desktop.settings.gschema.xml
%{_datadir}/peony-qt/*
%{_datadir}/peony-qt-desktop/*
%{_datadir}/kylin-user-guide/data/guide/peony
%{_sysconfdir}/xdg/autostart/peony-desktop.desktop

%files -n libpeony3
%{_prefix}/%{_lib}/*.so.*
%{_datadir}/libpeony-qt/*

%files -n libpeony-dev
%{_prefix}/include/peony-qt/*
%{_prefix}/%{_lib}/pkgconfig/*.pc
%{_prefix}/%{_lib}/*.so

%changelog
* Fri Dec 25 2026 Decheng Li <lidecheng@spharx.cn> - 3.10.0-8.oe2403sp3.airy1
- Add Patch300: fix sidebar QThread destroyed while running and thread leaks

* Mon May 20 2024 houhongxun <houhongxun@kylinos.cn> - 3.10.0-8
- fix wrong operators used

* Fri May 10 2024 houhongxun <houhongxun@kylinos.cn> - 3.10.0-7
- fix inaccurate translation about file renamed to be hidden

* Thu May 09 2024 houhongxun <houhongxun@kylinos.cn> - 3.10.0-6
- readd function to set file executable permission

* Tue Apr 16 2024 houhongxun <houhongxun@kylinos.cn> - 3.10.0-5
- fix problem failed to switch between sidebar items

* Mon Apr 15 2024 houhongxun <houhongxun@kylinos.cn> - 3.10.0-4
- fix segmentation fault when rapidly open windows by mouse clicks

* Tue Jun 06 2023 peijiankang <peijiankang@kylinos.cn> - 3.10.0-3
- fix share error of peony

* Tue Feb 07 2023 peijiankang <peijiankang@kylinos.cn> - 3.10.0-2
- add build debuginfo and debugsource

* Mon Nov 14 2022 tanyulong <tanyulong@kylinos.cn> - 3.10.0-1
- update version 3.10.0

* Wed Jul 13 2022 peijiankang <peijiankang@kylinos.cn> - 3.2.4-4
- add qt5-qttranslations

* Thu Jun 9 2022 peijiankang <peijiankang@kylinos.cn> - 3.2.4-3
- add kylin-user-guide files

* Wed Apr 27 2022 wangyueliang <wangyueliang@kylinos.cn> - 3.2.4-2
- Improve the project according to the requirements of compliance improvement.

* Tue Feb 22 2022 tanyulong <tanyulong@kylinos.cn> - 3.2.4-1
- update version 3.2.4

* Tue Oct 26 2021 douyan <douyan@kylinos.cn> - 3.0.4-2
- add patch:0001-adjust-desktop-readonly-icon-agree-with-icon-view.patch

* Mon Oct 26 2020 douyan <douyan@kylinos.cn> - 3.0.4-1
- update to upstream version 3.0.4

* Thu Jul 9 2020 douyan <douyan@kylinos.cn> - 2.1.2-1
- Init package for openEuler
