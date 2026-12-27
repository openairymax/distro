# ukui-media — 下游重建

## 目的

音量控制小程序 `ukui-volume-control-applet-qt` 在开机高负载窗口偶发
`SIGSEGV`（aarch64 USB 冷启验收实测 320 s：`ukui-volume-con (PID 4919)
dumped core`），T23 系统完整性因此由绿转红。

根因是 `UkmediaVolumeControl` 把 PulseAudio 回调期间借用的结构体指针
长期保存：

- `sinkCb()` 收到 `const pa_sink_info *i` 后执行
  `w->m_pDefaultSink = i;`，而 `i` 由 libpulse 在回调栈帧内持有，回调
  返回即释放。
- 后续 `setSinkVolume()`、`setSourceVolume()`、`setSinkInputVolume()`、
  `setSourceOutputVolume()` 均以 `m_pDefaultSink->volume` 作为
  `pa_cvolume` 初值读取；在启动初始化（`QTimer::singleShot`）或用户
  调节音量时命中已释放堆内存。上游 openEuler 的 0003 补丁只加了
  `m_pDefaultSink == nullptr` 判空，既不解决回调后的悬空，也不校验
  通道数上界。
- 四个设置路径还直接把 `channel`/`inputChannel`/`sourceOutputChannel`
  写进 `pa_cvolume.channels` 后按该值遍历 `values[]`，来自 D-Bus 的
  通道数没有 `PA_CHANNELS_MAX` 上界，越界会写坏栈上的 `pa_cvolume`。

## 上游与适用 EVR

| 项 | 值 |
|----|----|
| 上游 src.rpm | `https://repo.openeuler.org/openEuler-24.03-LTS-SP3/EPOL/main/source/Packages/ukui-media-3.1.0-5.oe2403sp3.src.rpm` |
| src.rpm SHA-256 | `05131c40b1a23f19cb18e2140eb82efdbcada4b45905eb9bbd2092e2dc9d903f` |
| 上游 EVR | `3.1.0-5.oe2403sp3` |
| 本目录 EVR | `3.1.0-5.oe2403sp3.airy1` |
| License | GPL-2.0-or-later and GPL-3.0-or-later and BSD-3-Clause |

tarball 不入库：配方用 `source-rpm` 声明官方 src.rpm 的摘要，构建驱动
下载、校验后从中取出 `ukui-media-3.1.0.tar.gz`。摘要钉住整份 src.rpm，
成员内容随之被传递固定。

## 补丁序列

`Patch01`–`Patch04` 是 openEuler EPOL 官方补丁，逐字节取自上述 src.rpm，
顺序与官方 spec 一致，不为下游改写。

`Patch05`（`0005-fix-sink-info-use-after-free.patch`）是唯一的下游补丁：

- `ukmedia_volume_control.h` 删除 `m_pDefaultSink` 成员，不再保存
  libpulse 回调借用的指针；
- `ukmedia_volume_control.cpp` 构造函数初始化 `m_defaultSinkVolume`；
  `updateSink()` 仅在默认 sink 上复制 `pa_cvolume`/`pa_channel_map`，
  `sinkIndexCb()` 同样刷新这份自有副本；`sinkCb()` 删除悬空赋值；
- `setSinkVolume()` 使用对象自有的 `m_defaultSinkVolume` 副本；
  `setSourceVolume()`、`setSinkInputVolume()`、`setSourceOutputVolume()`
  构造独立的零初始化 `pa_cvolume`，四个路径统一拒绝非正通道数并把
  通道数钳制到 `PA_CHANNELS_MAX`。

声音输出行为、音量数值与 D-Bus 接口保持不变；补丁只改变音量结构体
的所有权与边界检查。

## 验证

构建验证走标准环境镜像装配（`ci/suites/distro/run-image-ci.sh` 的
desktop 剖面，`default_specs()` 已包含本目录），不在源码区本地构建。
实机回归判据：

1. aarch64 与 x86_64 冷启进入桌面后，`ukui-volume-con` 进程 PID 在
   冒烟首尾快照中稳定；
2. `coredumpctl list` 无 `ukui-volume-con` 新转储，journal 无
   `ukui-volume-con ... dumped core` 或 `Segmentation fault`；
3. 面板音量图标、静音切换、输出/输入设备切换与滑块调节均有响应，
   默认输出音量初始化仍按 `customSoundFile` 首启逻辑写入。

## 维护

冻结点滚动时：

1. 更新本目录 spec 的 `Version`/`Release` 与 `source-rpm` 摘要；
2. 逐个 rebase 上游补丁；若新 src.rpm 已修复 `m_pDefaultSink` 生命周期，
   删除 `Patch05` 并恢复零下游补丁，避免死补丁堆积；
3. 复跑 `ci/suites/distro/run-image-ci.sh` 的 RPM 段与装机冒烟，并按上述
   判据做音量控制回归。
