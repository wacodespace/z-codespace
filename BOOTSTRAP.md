# BOOTSTRAP.md — 新机器软件清单与约束

本文件是冷启动**第三层**：供新机器上已经跑起来的 Agent（或人）按平台安装软件。只写**期望结果**和**已知约束**，安装方式由 Agent 按当下系统环境现场执行。

## 冷启动三步

```bash
git clone https://github.com/wacodespace/z-codespace.git
cd z-codespace
bash install.sh                              # GPU 容器里显式加 --profile=ubuntu-server
source ~/.bashrc && proxy && icc             # 或 icx / igk，拉起第一个 Agent
```

> **Profile 检测约束**：没有 `SSH_CLIENT` / `SSH_TTY` 的 Linux shell 会被 `install.sh` 当成 `ubuntu-desktop`。在 GPU 容器或无 SSH 变量的终端里，显式执行 `bash install.sh --profile=ubuntu-server`。

---

## 期望软件与已知约束

### 1. 基础 CLI 与 Neovim（全平台）

- **期望工具**：`git`、`curl`、`tmux`、`neovim`（**≥ 0.11.2**）、`ripgrep`（`rg`）、`fd`、C 编译器（`gcc` 或 `clang`，Treesitter parser 编译需要）、`node`、`fzf`、`lazygit`。
- **Neovim 配置**：`install.sh` 已将 `configs/nvim` 软链到 `~/.config/nvim`；装好 Neovim ≥ 0.11.2 后直接打开 `nvim`，由 LazyVim 自动拉取插件。
- **Debian / Ubuntu 的 `fd`**：apt 包名为 `fd-find`，二进制名为 `fdfind`，需软链成 `~/.local/bin/fd`。
- **无 sudo 环境**：预编译 / 静态二进制统一放 `~/.local/bin`（已在 `.bashrc` 的 `PATH` 中）。

### 2. Antigravity（CLI + App）

- **期望结果**：
  - 全平台：Antigravity CLI（命令 `agy`，放 `~/.local/bin/agy`）。
  - Desktop profile（`macos-desktop` / `ubuntu-desktop`）：另装 Antigravity App（macOS 用 Homebrew cask `antigravity`；Linux 桌面用官方 AppImage，启动器放 `~/.local/bin/antigravity`）。`ubuntu-server` 只装 CLI。
- **关键约束**：Antigravity 官方安装器会改写 `~/.bashrc` / `~/.profile`，而这些文件是指向本仓库的软链接。
  - 安装 CLI 时带 `--skip-path` / `--skip-aliases`。
  - 若安装器仍改写了指向仓库的 rc 文件，立即 `git checkout` 还原仓库文件。`~/.local/bin` 已在 `configs/common/.bashrc` 的 `PATH` 里，不需要安装器追加。

### 3. Orca（仅 Desktop）

- **期望结果**：桌面环境安装 Orca；`ubuntu-server` 跳过。
- **macOS 约束**：Homebrew cask 名必须写全名 `stablyai/orca/orca`（裸名 `orca` 是 Plotly 的另一个软件）。CLI 随应用提供（`orca`）。
- **Linux 桌面约束**：使用官方 AppImage，启动器命名必须为 `orca-ide`（放在 `~/.local/bin/orca-ide`），不要占用 `/usr/bin/orca`（GNOME 屏幕阅读器）。

### 4. macOS 桌面应用（仅 `macos-desktop`）

- **期望应用**：Homebrew、Ghostty、cmux（`manaflow-ai/cmux`，复用 `~/.config/ghostty/config`）、Rectangle、Flameshot、MesloLG Nerd Font（`font-meslo-lg-nerd-font`）。
- **Flameshot 安装与快捷键（区域截图 `Option+1`）**：
  - 官方 Homebrew cask 因未公证已停用，必须通过本仓库提供的 cask（`Casks/flameshot.rb`）安装：
    ```bash
    brew tap wacodespace/z-codespace https://github.com/wacodespace/z-codespace
    brew install --cask wacodespace/z-codespace/flameshot
    ```
  - 区域截图快捷键由 `configs/desktop/macos/.config/flameshot/flameshot.ini` 配置为 `TAKE_SCREENSHOT=Alt+1`（Qt 跨平台键位序列将 macOS 的 `Option` 键映射为 `Alt`），并由 `install.sh`（`scripts/profile-desktop.sh`）自动软链到 `~/.config/flameshot/flameshot.ini`。
  - 安装后确认 `~/.config/flameshot/flameshot.ini` 指向本仓库软链；首次启动需在 macOS「系统设置 → 隐私与安全性」中批准并授予「屏幕录制」权限。若修改配置或更新软链时 Flameshot 已在运行，需重启 Flameshot 使 `Option+1` 生效。
- **Alacritty**：macOS 已停用，不再安装。Linux 桌面如使用 Alacritty，其配置已由 `install.sh` 软链。

### 5. Claude Code 与 Codex（CLI + macOS App）

- **期望结果**：
  - 全平台：Claude Code CLI（命令 `claude`）和 Codex CLI（命令 `codex`）。
  - `macos-desktop`：另装两个桌面应用。Claude Code 的图形界面在 `Claude.app`（Homebrew cask `claude`）的 Code 里，没有单独的 Claude Code.app。Codex 桌面版已并入 `ChatGPT.app`（Homebrew cask `chatgpt`），打开后选 Codex。
  - `ubuntu-desktop` / `ubuntu-server`：只装 CLI，不装桌面应用。
- **macOS 安装**：
  ```bash
  brew install --cask claude-code codex claude chatgpt
  ```
  `claude-code` 和 `codex` 只提供 CLI，二进制在 `$(brew --prefix)/bin`。不要装已废弃的 cask `codex-app`（它会装旧的 `Codex.app`）。
- **关键约束**：
  - 官方已弃用 `npm install -g`。`icc` / `icx` 仍是没有 Homebrew 时的 npm 冷启动入口，装到 `~/.npm-global`。本清单的 cask 装好后不要再跑 `icc` / `icx`：`~/.npm-global/bin` 在 `configs/common/.bashrc` 里排在 Homebrew 前面，npm 副本会盖住 cask。若已经有 npm 副本，卸掉 `@anthropic-ai/claude-code` 和 `@openai/codex`。
  - Linux 用官方安装脚本，二进制放 `~/.local/bin`。安装器若改写指向本仓库的 `~/.bashrc` / `~/.profile`，立即 `git checkout` 还原。
  - 不在本仓库保存登录态、API Key 或 Base URL。桌面版和 CLI 各自登录；Codex 的 ChatGPT 登录在 `~/.codex/auth.json`，CLI 和桌面版读同一份。

### 6. AI 中转切换器（按需）

- **期望结果**：macOS 装桌面版 CC Switch（`brew install --cask cc-switch`）；Linux 装 `cc-switch-cli`（放 `~/.local/bin/cc-switch`）。
- **关键约束**：本仓库只记录工具，**绝不保存 AI API Key / Base URL**。中转 provider 列表由切换器写入各 CLI 的原生配置（`~/.claude/settings.json`、Codex `config.toml`），`cc` / `cx` 启动器裸调即可生效。

### 7. Magpie（CLI + App，按需）

- **期望结果**：
  - 全平台：Magpie（`yetone/magpie`，`usemagpie.ai`，AI 编码 Agent 本地模型网关）CLI（命令 `magpie`）。
  - Desktop profile（`macos-desktop` / `ubuntu-desktop`）：装桌面应用；`ubuntu-server` 只装终端版 CLI（`magpie-cli`，二进制放 `~/.local/bin/magpie`）。
- **macOS 约束**：
  - 官方 Homebrew cask 为 `magpie`（`brew install --cask magpie`，安装 `/Applications/magpie.app`）；如需终端 CLI，可配合官方 tap `yetone/magpie-releases`（formula `magpie`）或官方安装脚本安装。
- **Linux 约束**：
  - 桌面版依赖 GTK 3 和 WebKitGTK 4.1；无头环境（`ubuntu-server`）使用终端版 `magpie-cli`，二进制放 `~/.local/bin/magpie`。
  - 若使用官方安装脚本且其改写了指向本仓库的 `~/.bashrc` / `~/.profile`，立即 `git checkout` 还原。
- **关键约束**：本仓库只记录工具，**绝不保存**登录态、API Key 或 `~/.config/magpie/` 下的配置文件。
