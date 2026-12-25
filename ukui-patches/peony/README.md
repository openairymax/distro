# peony — 下游重建

## 目的

文件管理器侧边栏在网络视图刷新时触发 `QThread` 析构致命错误，进程被
`qFatal` 直接终止（HW-23，285H 实机 core 已确认 `QThread: Destroyed
while thread is still running`）。

根因是侧边栏把工作线程的生命周期交给了信号槽，却没有等线程真正退出：

- `libpeony-qt/model/side-bar-net-work-item.cpp` 的 `querySharedFolders()`
  启动 `SharedDirectoryInfoThread` 后，在 `querySharedInfoFinish` 的槽里
  直接 `delete thread;`。该信号自工作线程排队投递，槽在主线程序列执行时
  `run()` 尚未返回，`~QThread` 见 `isRunning()` 为真即以 `qFatal` 终止进程。
- 同一文件的 `unmount()`、`side-bar-file-system-item.cpp` 的
  `unmount()`/`eject()`、`src/control/intel/intel-side-bar-file-system-item.cpp`
  的 `unmount()`/`eject()` 四处用裸 `new QThread` 跑 `SyncThread`：工作
  线程的事件循环从不 `quit()`，线程对象也从不回收；原先的
  `//currentThread->deleteLater();` 因线程仍在运行而被注释掉的正是这条
  缺陷的另一面。
- `SyncThread::parentStartedSlot()` 对 `file:///`、`computer:///root.link`
  提前返回且不发 `syncFinished`，线程同样永不退出。

## 上游与适用 EVR

| 项 | 值 |
|----|----|
| 上游 src.rpm | `https://repo.openeuler.org/openEuler-24.03-LTS-SP3/EPOL/main/source/Packages/peony-3.10.0-8.oe2403sp3.src.rpm` |
| src.rpm SHA-256 | `86dd19408f5762aeae83035a5b44a1ab0baa373db64dff8799ec58042533cf8f` |
| 上游 EVR | `3.10.0-8.oe2403sp3` |
| 本目录 EVR | `3.10.0-8.oe2403sp3.airy1` |
| License | 主包 GPL-3.0-or-later（源码内含 MIT、BSD-3-Clause 文件）；libpeony3/libpeony-dev 为 LGPL-3.0-or-later |

tarball 不入库：配方用 `source-rpm` 声明官方 src.rpm 的摘要，构建驱动
下载、校验后从中取出 `peony-3.10.0.tar.gz`。摘要钉住整份 src.rpm，
成员内容随之被传递固定。

## 补丁序列

`Patch01`–`Patch06` 是 openEuler EPOL 官方补丁，逐字节取自上述 src.rpm，
顺序与官方 spec 一致，不为下游改写；六者均不触及本目录 `Patch300` 修改
的四个文件。

`Patch300`（`300-fix-sidebar-thread-lifecycle.patch`）是唯一的下游补丁：

- `side-bar-net-work-item.cpp`：`querySharedFolders()` 去掉槽内的
  `delete thread;`，改接 `QThread::finished` → `QObject::deleteLater`，
  线程对象在其 `run()` 返回之后才销毁；`unmount()` 改为在
  `syncFinished` 槽内 `quit()`，并以 `finished` 触发 `SyncThread` 与
  `QThread` 各自的 `deleteLater`。
- `side-bar-file-system-item.cpp`、`intel-side-bar-file-system-item.cpp`：
  `unmount()`/`eject()` 采用同一清理序列，去掉永不退出的线程与悬空
  注释。
- `sync-thread.cpp`：`parentStartedSlot()` 的提前返回分支以
  `QMetaObject::invokeMethod(QThread::currentThread(), "quit")` 结束线程
  事件循环，使 `finished` 清理链在该分支同样生效，且不触发卸载动作。

清理链只改变线程对象的销毁时机，不改变工作内容与卸载/弹出顺序；线程
退出由事件循环驱动，不使用阻塞等待或外力终止。

## 验证

构建验证走标准环境镜像装配（`ci/suites/distro/run-image-ci.sh` 的
desktop 剖面，`default_specs()` 已包含本目录），不在源码区本地构建。
实机回归判据：

1. 打开侧边栏网络视图，多次切换网络/计算机页面触发共享文件夹查询；
2. 对已挂载的远程服务器或可移动介质执行卸载、弹出，重复多次；
3. `coredumpctl` 无新的 `peony` core，journal 无
   `QThread: Destroyed while thread is still running` 或 SIGABRT 记录；
4. 桌面会话连续观察 24 小时无 `peony`/`peony-qt-desktop` 异常退出。

## 维护

冻结点滚动时：

1. 更新本目录 spec 的 `Version`/`Release` 与 `source-rpm` 摘要；
2. 逐个 rebase 上游补丁，失败的补丁随新 src.rpm 一并替换，不保留死补丁；
3. 复跑 `ci/suites/distro/run-image-ci.sh` 的 RPM 段与装机冒烟，并按上述
   判据做侧边栏网络视图回归。
