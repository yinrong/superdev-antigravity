# superdev-antigravity

**面向 Google Antigravity 的原生执行可靠性与信息流控制塔。**

[English](README.md) · **简体中文** · [需求矩阵](docs/REQUIREMENTS.md) · [架构设计](docs/ARCHITECTURE.md)

`superdev-antigravity` 将 [superdev](https://github.com/yinrong/superdev) 的确定性工程纪律，直接融入 **Google Antigravity 原生插件、生命周期 Hook、`run_workflow` 并行编排与 `swarm` 隔离工作区**，并补齐了长周期复杂产品开发最容易漏掉的一整套机制：

- **用户信息流闭环（`intake`）**：用户输入 → 模糊词单问澄清（`clarify`）→ 归类并落盘嵌入任务/评审角色/永久规则/UFB 缺陷 → `strict` 模式下未归类直接拦截收工，彻底避免"说过一次下轮就忘"。
- **永久评审团与指纹保鲜（`council`）**：评审角色持久化在 `.superdev/council.yml`，通过原生 `run_workflow` 并行拉起并返回结构化 JSON 裁决；任何源码修改都会刷新仓库指纹，自动作废旧的 `PASS` 结论。
- **UFB 零回退台账（`ufb`）**：用户实测问题统一赋递增 `UFB-XX` 编号，必须关联真实无后门自动化测试并通过门禁后才可关闭。
- **无后门与真实证据门禁（`evidence` + `gate`）**：跨语言质量门禁（`.superdev/gate.yml`）、禁止删除测试文件、静态扫描测试后门，并严格区分纯 Mock 单测与实机证据。
- **探索/严格双模式（`mode`）**：`explore` 模式下快速试错与调 UI；进入加固阶段切到 `strict`，由有界同步 `Stop` Hook 守住全部底线。

---

## 15 秒离线演示

```bash
python examples/see_antigravity_lifecycle.py
```

## 60 秒安装与启用

```bash
git clone https://github.com/yinrong/superdev-antigravity
cd superdev-antigravity
pip install -e ".[dev]"
python -m pytest -v
```

在任意业务仓库初始化 `.superdev/` 并安装原生 Antigravity 插件：

```bash
superdev-agy init /path/to/your/repo --mode explore
```

全局安装 Antigravity 插件：

```bash
superdev-agy install-plugin --global
```

## 开源协议

[Apache-2.0](LICENSE)
