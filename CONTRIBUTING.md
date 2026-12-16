# 贡献指南 - distro 子仓（发行构建）

> **治理依据**：[`docs/docs-linux/50-engineering-standards/07-maintainers-and-governance.md`](https://github.com/openairymax/docs/blob/main/AirymaxOS/50-engineering-standards/07-maintainers-and-governance.md)
> **开发流程**：[`docs/docs-linux/50-engineering-standards/05-development-process.md`](https://github.com/openairymax/docs/blob/main/AirymaxOS/50-engineering-standards/05-development-process.md)

Copyright (c) 2025-2026 SPHARX Ltd. All Rights Reserved.

License: AGPL-3.0-or-later OR Apache-2.0

---

## 1. 子仓职责

distro 子仓负责 AirymaxOS 发行镜像的组装层，只保存配方与配置，不承载
内核或系统组件的实现源码。主要目录：

- `specs/`：RPM 配方（发行标识、系统组件、内核包、固件配对）
- `comps/`：包组定义（`airymaxos-comps.xml` 与本地 DTD）
- `kickstart/`：无人值守安装配方与共享安装脚本
- `desktop/`：UKUI 集成载荷
- `firmware/`：固件覆盖清单、豁免记录与扁平化脚本
- `lockfile/`：冻结策略与输入
- `network/`、`presets/`、`login/`、`repo/`：运行时系统配置
- `ostree/`：rpm-ostree 组装定义
- `release/`：发行身份唯一事实源（`os-release`、`motd`）
- `boot/`、`scripts/`、`tools/`：启动品牌、镜像组装驱动与静态检查器
- `tests/`：规则回归测试；静态门禁、冒烟矩阵与镜像入口集中到管理仓 `ci/suites/distro/`
- `ukui-patches/`：零补丁策略保留目录

## 2. 开发环境要求

- **Shell**：bash ≥ 5.0（门禁与组装脚本）
- **Python**：Python 3 标准库即可运行全部静态门禁与工具测试
- **发行工具**：`xmllint`、`mkksiso`、QEMU、`rpmbuild` 只在源码区之外的
  发布工作区使用，本仓不提供 Kbuild / CMakeLists 构建入口

### 镜像构建边界（硬规则）

- 本仓**消费**内核与系统组件产物，依赖方向单向：`distro` → 消费 kernel RPM
  与已打包的 `[SC]` UAPI 头文件；`kernel` 对 `distro` 一无所知
- 镜像与 RPM 构建**必须在源码区之外**的发布工作区执行，禁止在源码检出区
  内组装镜像或生成构建产物
- UKUI 补丁如确需引入，只能以配方加补丁形式落在 `ukui-patches/`，不得触碰
  kernel 子仓

## 3. 静态门禁与测试

```bash
../ci/suites/distro/run-lint.sh            # 完整静态门禁（七段，含工具回归测试）
../ci/suites/distro/run-lint.sh --no-tests # 仅前六段静态校验
```

门禁与测试约定：

- `bash -n` 解析所有 shell 入口，`desktop/xinitrc.d` 与 `boot/` 额外做
  POSIX `sh -n` 兼容检查
- `tools/banner_lint.py`、`spec_lint.py`、`comps_lint.py`、`ks_lint.py`、
  `preset_lint.py` 分别校验横幅版本、RPM 配方、包组、kickstart 与 systemd
  启用边界
- `tests/tools/` 为规则与构建驱动的回归测试，统一使用 Python 标准库
  `unittest`，通过 `python3 ../ci/suites/distro/par_tests.py` 并行执行
- 安装验证入口：`scripts/install-test.sh --iso PATH [--runs 3]`（需在发布
  工作区具备 QEMU 工具链）

## 4. 代码规范

- **SPDX 头**：所有 shell 与 Python 源文件必须包含
  `SPDX-License-Identifier: AGPL-3.0-or-later OR Apache-2.0` 与
  `SPDX-FileCopyrightText: 2025-2026 SPHARX Ltd.`
- **版本横幅**：源文件横幅中的版本号必须与 `release/os-release` 的
  `VERSION_ID` 一致，由 `banner_lint.py` 强制校验
- **kickstart 硬规则**：单一安装源、账号密码必须为 `--iscrypted` SHA-512、
  脚本段 `set -eu` 与 `%post --log`、`airymaxos-kernel` 显式安装且不得请求
  上游 `kernel` 包，详见 `README.md` 的 Static gates 章节
- **内核隔离边界**：见上文「镜像构建边界（硬规则）」

## 5. 提交规范

### 5.1 DCO 签名

```bash
git commit -s
```

### 5.2 提交信息格式

```
distro: 简短描述（≤72 字符）

详细说明 what 和 why，正文每行 ≤75 字符。

Signed-off-by: Your Name <your.email@example.com>
```

### 5.3 子系统前缀

| 前缀 | 范围 |
|------|------|
| `distro:` | distro/ 子仓整体 |
| `distro: specs:` | RPM 配方 |
| `distro: kickstart:` | 安装配方与共享脚本 |
| `distro: ci:` | 静态门禁与冒烟矩阵 |

## 6. 分支策略

分支策略与 `agent-linux` 其余叶子仓保持一致，具体分支名以
[README](README.md) 的 Branch strategy 章节为准。

## 7. 审查流程

1. 提交 PR 并确保 `../ci/suites/distro/run-lint.sh` 全段通过
2. CI 运行静态门禁与镜像门禁（`ci/suites/distro/run-image-ci.sh`）
3. 至少一名维护者审批
4. 合并前确认构建产物未污染源码区

## 8. 报告问题

- **Bug**：在 [distro issues](https://github.com/openairymax/distro/issues) 提交
- **设计讨论**：使用管理仓的 GitHub Discussions
