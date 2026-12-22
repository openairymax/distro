# ukui-sidebar — 下游重建

## 目的

通知插件内的 `SingleMsg` 超时销毁或折叠、清除后，再次切换 UKUI 样式会
在 `libnotification_plugin.so` 内触发 SIGSEGV（HW-22，285H 实机 core 已
确认故障地址 `0x1`）。

根因是单例 GSettings 信号连接缺少接收者上下文：

- `StyleGsetting`、`PanelGsetting`、`ControlCenterPanelGsetting`、
  `QuickOperationGsetting`、`SettingsDaemonGsetting`、`SettingDaemonDbus`
  均为 `Q_GLOBAL_STATIC` 单例，生命周期长于界面控件；
- `connect(singleton, &Signal, [=](QString key) { ... })` 未传 `this` 作为
  接收者，lambda 捕获的 `this` 在控件销毁后悬空；连接仍随单例存活，样式
  或面板设置变化即调用悬空对象。

本目录的 `Patch300` 为全部 12 处同类连接补上 `this` 接收者，使连接随控件
销毁自动断开、断开后再随重建重新连接。受影响类均继承 `QObject`，传
`this` 后行为仅改变生命周期绑定，不改变回调逻辑。

## 上游与适用 EVR

| 项 | 值 |
|----|----|
| 上游 src.rpm | `https://repo.openeuler.org/openEuler-24.03-LTS-SP3/EPOL/main/source/Packages/ukui-sidebar-3.3.0-5.oe2403sp3.src.rpm` |
| src.rpm SHA-256 | `f23f967c7dc57f9dfcf25e00a261f0fbc91943c5722ff979f5066f619b787a62` |
| 上游 EVR | `3.3.0-5.oe2403sp3` |
| 本目录 EVR | `3.3.0-5.oe2403sp3.airy1` |
| 语言 | GPL-3.0-or-later（上游 spec 声明 GPL-3+） |

tarball 不入库：配方用 `source-rpm` 声明官方 src.rpm 的摘要，构建驱动
下载、校验后从中取出 `ukui-sidebar-3.3.0.tar.gz`。摘要钉住整份 src.rpm，
成员内容随之被传递固定。

## 补丁序列

`Patch01`、`Patch02` 是 openEuler EPOL 官方补丁，逐字节取自上述 src.rpm，
顺序与官方 spec 一致，不为下游改写。

`Patch300`（`fix-singleton-signal-context.patch`）是唯一的下游补丁：

- `src/commondata.cpp`：`setWidgetFont()` 的 `StyleGsetting` 连接；
- `src/plugins/ukui-quick-operation-panel/templatewidget.cpp`：
  `QuickOperationGsetting`、`SettingsDaemonGsetting`、`SettingDaemonDbus`、
  `StyleGsetting` 共 4 处连接；
- `src/plugins/ukui-sidebar-notification/singlemsg.cpp`：`StyleGsetting`
  与 `ControlCenterPanelGsetting` 共 2 处连接；
- `src/plugins/ukui-sidebar-notification/appmsg.cpp`：`AppMsg`、`FoldBtn`、
  `DelBtn` 各 1 处 `StyleGsetting` 连接；
- `src/widget.cpp`：`PanelGsetting` 与 `StyleGsetting` 共 2 处连接。

共 12 处，其中 `StyleGsetting` 7 处、其他单例 5 处。官方 src.rpm 的两个
补丁只涉及天气与用户信息，不涉及任何信号连接。上游公开仓库
`https://gitee.com/ubuntukylin/ukui-sidebar` 当前分支的实现与 3.3.0 不同，
历史中无针对这些单例连接的修复提交，无现成修复可引；补丁按冻结 EVR
钉住，不假定上游版本行为。

## 验证

构建验证走标准环境镜像装配（`ci/suites/distro/run-image-ci.sh` 的
desktop 剖面，`default_specs()` 已包含本目录），不在源码区本地构建。
实机回归判据：

1. 通知弹出后等待超时销毁，或在面板内折叠、清除通知；
2. 连续多次切换 UKUI 样式（`styleName`、字体、字号）；
3. `coredumpctl` 无新的 `ukui-sidebar` core，journal 无
   `libnotification_plugin.so` segfault；
4. 桌面会话连续观察 24 小时无同类重启。

## 维护

冻结点滚动时：

1. 更新本目录 spec 的 `Version`/`Release` 与 `source-rpm` 摘要；
2. 逐个 rebase 上游补丁，失败的补丁随新 src.rpm 一并替换，不保留死补丁；
3. 复跑 `ci/suites/distro/run-image-ci.sh` 的 RPM 段与装机冒烟，并按上述
   判据做样式切换回归。
