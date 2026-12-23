# SPDX-License-Identifier: LGPL-2.0-or-later
# ===========================================================================
# gtk3.spec — AirymaxOS 的系统库重建配方
#
# 源码取自 openEuler 24.03 LTS SP3 同名 src.rpm，在上游补丁序列之上叠加
# 一个下游修复：
#
#   Patch1  GDK 在窗口已销毁但仍被持有时，不再把空的窗口表面传给 Cairo，
#           而是退化为独立图像表面。IBus 面板退出时 GTK 在 unrealize 通知
#           中重建图标表面会命中该路径，导致 ibus-ui-gtk3 在 Cairo 内崩溃。
#
# Release 必须写全基底发行标记，不能用 %{?dist}，避免 EVR 低于基底包。
# 事实源：tarball 不入库，source-rpm 摘要传递性钉住成员内容。
# ===========================================================================
# spec-lint: source-rpm gtk+-3.24.43.tar.xz https://repo.openeuler.org/openEuler-24.03-LTS-SP3/source/Packages/gtk3-3.24.43-1.oe2403sp3.src.rpm 066d2d7a06b736eb3d1469d920b2445e09499b087716922b319c30186a9a880b

#Global macro or variable
%define atk_version 2.35.1
%define glib2_version 2.57.2
%define cairo_version 1.14.0
%define pango_version 1.41.0
%define gdk_pixbuf_version 2.30.0
%define epoxy_version 1.4
%define wayland_version 1.14.91
%define wayland_protocols_version 1.17
%define bin_version 3.0.0
%define enable_immodules_package 0
%global __provides_exclude_from %{_libdir}/gtk-3.0

#Basic Information
Name:          gtk3
Version:       3.24.43
Release:       1.oe2403sp3.airy1
Summary:       GTK+ graphical user interface library
License:       LGPL-2.0-or-later
URL:           https://www.gtk.org
Source0:       gtk+-%{version}.tar.xz
Source1:       test-gone-window.c

Patch0:        0001-Let-the-notification-icon-use-the-size-specified-by-.patch
Patch1:        0002-gdk-fallback-when-window-surface-is-gone.patch

#Dependency
BuildRequires: pkgconfig(atk) >= %{atk_version}
BuildRequires: pkgconfig(atk-bridge-2.0)
BuildRequires: pkgconfig(glib-2.0) >= %{glib2_version}
BuildRequires: pkgconfig(gobject-introspection-1.0)
BuildRequires: pkgconfig(cairo) >= %{cairo_version}
BuildRequires: pkgconfig(cairo-gobject) >= %{cairo_version}
BuildRequires: pkgconfig(pango) >= %{pango_version}
BuildRequires: pkgconfig(gdk-pixbuf-2.0) >= %{gdk_pixbuf_version}
BuildRequires: pkgconfig(xi)
BuildRequires: pkgconfig(xrandr)
BuildRequires: pkgconfig(xinerama)
BuildRequires: pkgconfig(xcomposite)
BuildRequires: pkgconfig(xdamage)
BuildRequires: pkgconfig(xkbcommon)
BuildRequires: pkgconfig(epoxy) >= %{epoxy_version}
BuildRequires: wayland-devel >= %{wayland_version}
BuildRequires: wayland-protocols-devel >= %{wayland_protocols_version}
BuildRequires: pkgconfig(colord)
BuildRequires: gettext
BuildRequires: gtk-doc
BuildRequires: libtool
BuildRequires: desktop-file-utils
BuildRequires: libXcursor-devel
BuildRequires: meson
BuildRequires: xorg-x11-server-Xvfb
%if 0%{?openEuler}
BuildRequires: cups-devel
%endif

Requires:      adwaita-icon-theme hicolor-icon-theme
Requires:      atk >= %{atk_version} glib2 >= %{glib2_version} pango >= %{pango_version}
Requires:      cairo >= %{cairo_version} cairo-gobject >= %{cairo_version}
Requires:      libepoxy >= %{epoxy_version}
Requires:      libwayland-client >= %{wayland_version} libwayland-cursor >= %{wayland_version}
Requires:      gdk-pixbuf2-modules libXrandr
Recommends:    dconf

Obsoletes:     adwaita-gtk3-theme < 3.13.3
Provides:      adwaita-gtk3-theme = %{version}-%{release}
Conflicts:     gtk2 < 2.24.29

Obsoletes:     gtk3-engines <= 2.91.5-5.fc15
Obsoletes:     gtk-solidity-engine < 0.4.1-9
Obsoletes:     oxygen-gtk3 < 2:1.4.1

%description
GTK+ is an object-oriented widget toolkit written in the programming language C;
it has a C-based object-oriented architecture that allows for maximum
flexibility. The GTK+ library contains a set of graphical control elements
(widgets)for creating graphical user interfaces. This package contains version 3
of GTK+.

%if 0%{?enable_immodules_package}
%package       immodules
Summary:       Input methods for GTK+
Requires:      gtk3 = %{version}-%{release}
Requires:      gtk2-immodules

%description   immodules
The gtk3-immodules package contains standalone input methods that
are shipped as part of GTK+ 3.
%endif

%package       immodule-xim
Summary:       XIM support for GTK+
Requires:      gtk3 = %{version}-%{release}

%description   immodule-xim
The gtk3-immodule-xim package contains XIM support for GTK+ 3.

%package       -n gtk-update-icon-cache
Summary:       Icon theme caching utility
Obsoletes:     gtk-update-icon-cache < %{version}-%{release}

%description   -n gtk-update-icon-cache
GTK+ can use the cache files created by gtk-update-icon-cache to avoid alot of system call and disk seek overhead when the application starts.Since the format of the cache files allows them to be mmap()ed shared between multiple applications,the overall memory consumption is reduced as well.

%package       devel
Summary:       Development files for gtk+3
Requires:      gtk3 = %{version}-%{release}

Obsoletes:     gtk3-tests < %{version}-%{release}
Provides:      gtk3-tests = %{version}-%{release}
Obsoletes:     gtk3-engines-devel <= 2.91.5-5

%description   devel
This package contains the libraries, header files other development files for
GTK+ 3.

%package       help
Summary:       Documents for gtk3
Requires:      gtk3 = %{version}-%{release}

Obsoletes:     gtk3-devel-docs < %{version}-%{release}
Provides:      gtk3-devel-docs = %{version}-%{release}

%description   help
This package contains man pages and other related documents for gtk3.

#Build sections
%prep
%autosetup -n gtk+-%{version} -p1

%build
export CFLAGS='-fno-strict-aliasing %optflags'
%meson \
    -Dbroadway_backend=true \
    -Dbuiltin_immodules=auto\
    -Dcolord=yes \
    -Dgtk_doc=true \
    -Dinstalled_tests=true \
    -Dman=true \
    -Dxinerama=yes \
    -Dbuiltin_immodules=wayland,waylandgtk \
    %if 0%{?openEuler}
    -Dprint_backends=cups,file,lpr,test \
    %endif
%meson_build

%install
%meson_install

%find_lang gtk30
%find_lang gtk30-properties

(cd $RPM_BUILD_ROOT%{_bindir}
mv gtk-query-immodules-3.0 gtk-query-immodules-3.0-64
)

echo ".so man1/gtk-query-immodules-3.0.1" > $RPM_BUILD_ROOT%{_mandir}/man1/gtk-query-immodules-3.0-64.1

# rm unpackaged files
find $RPM_BUILD_ROOT -name '*.la' -delete

touch $RPM_BUILD_ROOT%{_libdir}/gtk-3.0/%{bin_version}/immodules.cache

mkdir -p $RPM_BUILD_ROOT%{_sysconfdir}/gtk-3.0
mkdir -p $RPM_BUILD_ROOT%{_libdir}/gtk-3.0/modules
mkdir -p $RPM_BUILD_ROOT%{_libdir}/gtk-3.0/immodules
mkdir -p $RPM_BUILD_ROOT%{_libdir}/gtk-3.0/%{bin_version}/theming-engines

%check
desktop-file-validate %{buildroot}%{_datadir}/applications/*.desktop
deps="atk glib-2.0 gobject-2.0 gio-2.0 cairo cairo-gobject pango pangocairo gdk-pixbuf-2.0 x11 xrandr xinerama xcomposite xdamage xkbcommon epoxy"
gdk_cfg="$(find %{_builddir}/gtk+-%{version} -path '*/gdk/gdkconfig.h' -print -quit)"
test -n "$gdk_cfg"
gdk_inc="$(dirname "$(dirname "$gdk_cfg")")"
test_bin="$(mktemp %{_builddir}/gdk-gone-window.XXXXXX)"
Xvfb :97 -screen 0 1024x768x24 -nolisten tcp >/dev/null 2>&1 &
xvfb_pid=$!
trap 'kill "$xvfb_pid" 2>/dev/null || true; rm -f "$test_bin"' EXIT
for _ in $(seq 1 100); do
    [ -S /tmp/.X11-unix/X97 ] && break
    sleep 0.1
done
gcc -O2 -Wall -Wextra -o "$test_bin" %{SOURCE1} \
    -I%{_builddir}/gtk+-%{version} -I"$gdk_inc" \
    $(pkg-config --cflags $deps) \
    -L%{buildroot}%{_libdir} -lgdk-3 $(pkg-config --libs $deps)
DISPLAY=:97 GDK_BACKEND=x11 \
    LD_LIBRARY_PATH=%{buildroot}%{_libdir}:${LD_LIBRARY_PATH:-} "$test_bin"

%transfiletriggerin -- %{_libdir}/gtk-3.0/3.0.0/immodules
gtk-query-immodules-3.0-64 --update-cache &>/dev/null || :

%transfiletriggerpostun -- %{_libdir}/gtk-3.0/3.0.0/immodules
gtk-query-immodules-3.0-64 --update-cache &>/dev/null || :

#Files list
%files -f gtk30.lang
%license COPYING
%{_bindir}/broadwayd
%{_bindir}/gtk-launch
%{_bindir}/gtk-query-immodules-3.0*
%{_libdir}/libgtk-3.so.*
%{_libdir}/libgdk-3.so.*
%{_libdir}/libgailutil-3.so.*
%dir %{_libdir}/gtk-3.0
%dir %{_libdir}/gtk-3.0/%{bin_version}
%dir %{_datadir}/gtk-3.0
%{_libdir}/gtk-3.0/%{bin_version}/theming-engines
%dir %{_libdir}/gtk-3.0/%{bin_version}/immodules
%{_libdir}/gtk-3.0/%{bin_version}/printbackends
%{_libdir}/gtk-3.0/modules
%{_libdir}/gtk-3.0/immodules
%{_datadir}/themes/Default
%{_datadir}/themes/Emacs
%{_libdir}/girepository-1.0
%ghost %{_libdir}/gtk-3.0/%{bin_version}/immodules.cache
%{_datadir}/glib-2.0/schemas/org.gtk.Settings.ColorChooser.gschema.xml
%{_datadir}/glib-2.0/schemas/org.gtk.Settings.Debug.gschema.xml
%{_datadir}/glib-2.0/schemas/org.gtk.Settings.EmojiChooser.gschema.xml
%{_datadir}/glib-2.0/schemas/org.gtk.Settings.FileChooser.gschema.xml
%{_datadir}/glib-2.0/schemas/org.gtk.exampleapp.gschema.xml
%{_datadir}/gtk-3.0/emoji/
%if ! 0%{?enable_immodules_package}
%exclude %{_libdir}/gtk-3.0/%{bin_version}/immodules/*
%exclude %{_sysconfdir}/gtk-3.0/im-multipress.conf
%endif

%files -n gtk-update-icon-cache
%license COPYING
%{_bindir}/gtk-update-icon-cache

%if 0%{?enable_immodules_package}
%files immodules
%config(noreplace) %{_sysconfdir}/gtk-3.0/im-multipress.conf
%{_libdir}/gtk-3.0/%{bin_version}/immodules/im-am-et.so
%{_libdir}/gtk-3.0/%{bin_version}/immodules/im-broadway.so
%{_libdir}/gtk-3.0/%{bin_version}/immodules/im-cedilla.so
%{_libdir}/gtk-3.0/%{bin_version}/immodules/im-cyrillic-translit.so
%{_libdir}/gtk-3.0/%{bin_version}/immodules/im-inuktitut.so
%{_libdir}/gtk-3.0/%{bin_version}/immodules/im-ipa.so
%{_libdir}/gtk-3.0/%{bin_version}/immodules/im-multipress.so
%{_libdir}/gtk-3.0/%{bin_version}/immodules/im-thai.so
%{_libdir}/gtk-3.0/%{bin_version}/immodules/im-ti-er.so
%{_libdir}/gtk-3.0/%{bin_version}/immodules/im-ti-et.so
%{_libdir}/gtk-3.0/%{bin_version}/immodules/im-viqr.so
%endif

%files immodule-xim
%{_libdir}/gtk-3.0/%{bin_version}/immodules/im-xim.so

%files devel -f gtk30-properties.lang
%{_libdir}/lib*.so
%{_includedir}/*
%{_datadir}/aclocal/*
%{_libdir}/pkgconfig/*
%{_bindir}/gtk3-demo
%{_bindir}/gtk3-icon-browser
%{_bindir}/gtk-builder-tool
%{_bindir}/gtk-encode-symbolic-svg
%{_bindir}/gtk-query-settings
%{_datadir}/gtk-3.0/valgrind/gtk.supp
%{_datadir}/applications/gtk3-demo.desktop
%{_datadir}/applications/gtk3-icon-browser.desktop
%{_datadir}/applications/gtk3-widget-factory.desktop
%{_datadir}/icons/hicolor/*/apps/gtk3-demo.png
%{_datadir}/icons/hicolor/*/apps/gtk3-demo-symbolic.symbolic.png
%{_datadir}/icons/hicolor/*/apps/gtk3-widget-factory.png
%{_datadir}/icons/hicolor/*/apps/gtk3-widget-factory-symbolic.symbolic.png
%{_bindir}/gtk3-demo-application
%{_bindir}/gtk3-widget-factory
%{_datadir}/gettext/
%{_datadir}/gtk-3.0/gtkbuilder.rng
%{_datadir}/gir-1.0
%{_datadir}/glib-2.0/schemas/org.gtk.Demo.gschema.xml
%{_libexecdir}/installed-tests/gtk+
%{_datadir}/installed-tests

%files help
%doc  NEWS 
%{_datadir}/gtk-doc
%{_mandir}/man1/broadwayd.1*
%{_mandir}/man1/gtk-builder-tool.1*
%{_mandir}/man1/gtk-encode-symbolic-svg.1*
%{_mandir}/man1/gtk-launch.1*
%{_mandir}/man1/gtk-query-immodules-3.0*
%{_mandir}/man1/gtk-query-settings.1*
%{_mandir}/man1/gtk-update-icon-cache.1*
%{_mandir}/man1/gtk3-demo.1*
%{_mandir}/man1/gtk3-demo-application.1*
%{_mandir}/man1/gtk3-icon-browser.1*
%{_mandir}/man1/gtk3-widget-factory.1*

%changelog
* Thu Jul 25 2024 Funda Wang <fundawang@yeah.net> - 3.24.43-1
- update to 3.24.43

* Thu Jul 11 2024 Funda Wang <fundawang@yeah.net> - 3.24.41-2
- Fix CVE-2024-6655: Library injection from CWD

* Thu Jan 25 2024 zhangpan <zhangpan103@h-partners.com> - 3.24.41-1
- update to 3.24.41

* Thu Jan 18 2024 zhangpan <zhangpan103@h-partners.com> - 3.24.38-2
- revert delete taboo words commit

* Sat Jul 22 2023 zhouwenpei <zhouwenpei1@h-partners.com> - 3.24.38-1
- update to 3.24.38

* Thu Jun 15 2023 zhangpan <zhangpan103@h-partners.com> - 3.24.36-2
- delete taboo words

* Mon Jan 02 2023 lin zhang <lin.zhang@turbolinux.com.cn> - 3.24.36-1
- update to 3.24.36

* Thu Jul 28 2022 wangxiaoqing <wangxiaoqing@kylinsec.com.cn> - 3.24.34-3
- Let the notification icon use the size specified by the tray

* Mon Jun 20 2022 lin zhang <lin.zhang@turbolinux.com.cn> - 3.24.34-2
- remove meson option wayland-backend

* Mon Jun 6 2022 lin zhang <lin.zhang@turbolinux.com.cn> - 3.24.34-1
- Upgrade to 3.24.34

* Wed Mar 23 2022 wangkerong <wangkerong@h-partners.com> - 3.24.30-5
- use meson build system and remove librest and json-gilb buildrequires

* Tue Mar 08 2022 Wenlong Ding <wenlong.ding@turbolinux.com.cn> - 3.24.30-4
- Remove 'Provides: gtk-update-icon-cache' from gtk3 package

* Fri Jan 14 2022 wangkerong <wangkerong@huawei.com> - 3.24.30-3
- Other distros disable cups

* Mon Dec 06 2021 liuyumeng <liuyumeng5@huawei.com> - 3.24.30-2
- fix the date in the changelog,Split the update-icon-cache sub-package from the main package

* Fri Dec 03 2021 liuyumeng <liuyumeng5@huawei.com> - 3.24.30-1
- update to gtk3-3.24.30-1

* Wed Jun 23 2021 chenbo pan <panchenbo@uniontech.com> - 3.24.29-2
- Fix virt-manager 'NoneType' object has no attribute 'conn' error

* Wed May 19 2021 weijin deng <weijin.deng@turbolinux.com.cn> - 3.24.29-1
- Upgrade to 3.24.29
- Update Version
- Delete '^' char

* Wed Dec 23 2020 huanghaitao <huanghaitao8@huawei.com> - 3.24.22-1
- update gtk3.24.22

* Thu Jul 23 2020 hanhui <hanhui15@huawei.com> - 3.24.21-1
- update gtk3.24.21

* Tue Jun 23 2020 hanhui <hanhui15@huawei.com> - 3.24.20-1
- update gtk3.24.20

* Sat Mar 14 2020 songnannan <songnannan2@huawei.com> - 3.24.1-3
- disable package

* Wed Sep 18 2019 openEuler Buildteam <buildteam@openeuler.org> - 3.24.1-2
- Package init

