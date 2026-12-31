# 开发与本机验证

普通用户按 [使用指南](GUIDE.txt) 安装即可。首次打开不需要配置服务器、Python 或 API 密钥。只有选择接入项目时才需要本机 Codex。历史整理、MCP 简报和兼容任务文件各自授权。

## 从源码构建

在 macOS 13 以上安装带 Swift、Clang、macOS SDK 和系统磁盘工具的开发环境。构建和测试脚本使用 Python 3.11 以上版本。以下命令从仓库根目录执行。

```sh
python3 -B -m unittest discover -s tests
bash portable/build.sh
bash portable/image.sh
bash portable/install-test.sh
python3 -B portable/verify.py "$(cat .local/distribution/installation)/new/Applications/拾进度.app"
bash portable/window-test.sh
python3 -B portable/codex-test.py
```

第一次构建从 python.org 获取固定版本的 universal2 安装包，校验摘要和签名，只解包使用。也可预先放到 `.local/distribution/runtime.pkg`。应用包含两种 Mac 架构，使用本机临时签名。DMG 写入 `dist/`，同名文件存在时请先保存至其他目录。安装测试只读挂载并复制到隔离目录。WebKit 用例用临时项目代替手动选目录和确认规则，最后一条需要本机可执行的 Codex CLI，仅使用临时配置，不发起模型对话。

应用运行数据位于当前账号的 `~/Library/Application Support/Shijindu`，请勿提交数据库和导出文件。测试始终使用临时 HOME 和 CODEX_HOME。不要以日常用户直接运行测试用的命令行写入示例。

## 后台和隐私自检

构建、制镜前会执行 `python3 -B portable/privacy_check.py`。检查发布源文件中的用户主目录、检出路径和链接。日志、构建缓存、用户配置禁止纳入发布。版本变更时同步修改 `src/shijindu/care.py` 的版本标记。窗口测试使用独立 HOME，模拟关闭窗口、周期读取、内置进程退出与恢复，不修改系统登录项。

## MCP 资源回归

在 macOS 使用 `python3 -B portable/bench_mcp.py /path/to/previous.app /path/to/current.app` 比较旧的独立进程版本和共享进程版本。仅传入自己构建并核验过的应用。测试创建临时用户目录、两个授权项目和一个无权限目录，无需运行 GUI。每组同时连接 1、5、10 或 20 个入口，预热后运行 30 批 list_projects，每批每连接一个请求。输出进程数、物理内存占用、RSS、就绪时间、整批延迟和进程 CPU 时间。最后等待 63 秒，检查空闲退出、唤醒、越权和即时撤权。不同机器的结果会有差异。

## 安装包与构建缓存

`bash portable/image.sh` 成功制作并验证 DMG 后，自动核对 `dist/` 中每个标准版安装包及其 SHA-256 清单，按主版本、次版本和补丁号的数值保留最新两个版本。新版本低于已有版本、校验失败或清单缺失时停止清理。若同版本重新构建，先将旧包和清单一起移出 `dist/`。

清理仅针对本仓库识别出的历史构建目录、临时镜像、模拟安装与窗口测试环境、Python 解压文件和 Swift 模块缓存。保留本次安装验证需要的 `stage`、校验过的 `runtime.pkg`、非标准安装包、独立备份和验收日志。测试环境是临时的，打包后按上面的顺序重新运行验收。构建与验收脚本互斥运行。

```sh
python3 -B portable/clean_build.py          # 只预览
python3 -B portable/clean_build.py --apply  # 执行清理
```

## 2.0 会话兼容性

`src/shijindu/history.py` 在授权后解析 CODEX_HOME（默认 ~/.codex）下 sessions、archived_sessions 的 JSONL。识别首行 session_meta 的 cwd 和 id，按 event_msg 或 response_item 中的可见消息整理。普通记录每行限 2 MiB，可识别的用户消息行最多读取 16 MiB，不跟随符号链接，末尾未换行时等下次补读。历史是本地格式适配，遇到新格式先用脱敏样例扩充测试。读取范围保存在用户数据目录的 codex-scope.json，消息摘要仅驻留当前服务进程。

`src/skills/shijindu-progress/SKILL.md` 随应用打包，确认后装入当前用户的 Codex skills 目录。用真实 Codex app-server 测试发现和工具时不调用模型。不要在有私人会话的 HOME 中运行验收。

## 需求与经验复核

本机解析在 src/shijindu/digest.py。只使用授权的普通和委派会话。语义复核的交换格式是带有 batch 和 groups 字段的 JSON 对象，groups 是非空引用数组的数组。按批次校验引用并限制同一目录。只有用户确认后才更改分组。历史内容变化时不能重用不存在的引用。

src/shijindu/lessons.py 将经验限制在获准项目、主题与环境内。report_progress 的回执和主题必须可关联，简报只证明有人报告了结果，不能证明测试真的执行过。经验面板只展示最近的版本。移除两个 Skill 会撤销经验工具。只启用普通 MCP 时仍有 8 个工具，启用经验后有 10 个。

## 代码布局

- `src/desktop.py` 负责本机命令、项目授权和 Codex 配置。只有用户确认后才会通过 `src/rules.py` 写入 AGENTS.md。
- `src/shijindu/` 负责个人记录、项目来源、回环 HTTP 和标准输入输出 MCP。
- `src/web/` 是窗口加载的静态资源。`src/transfer.py` 处理个人库迁移。
- `portable/` 包含 macOS 窗口、内嵌运行时入口、构建和验收脚本。打包按明确文件清单执行。

## 可选的任务卡格式

普通项目只接收简报，不需要任务卡。已采用文件跟踪的项目可以选择读取以下格式。解析器只支持简单的缩进列表或单行 JSON 对象，不支持任意 YAML 指令。

在项目内创建 `work_tracker/active_tasks.yml`，例如

```yaml
tasks:
  - id: signup
    title: 报名表
    status: active
    task_file: tasks/signup.md
```

对应的 `work_tracker/tasks/signup.md` 使用 Markdown 表格字段 `id`、`status`、`current_step`、`next_action`。索引和原卡不一致时保留上次快照并标记冲突。已读任务归档后，按 `work_tracker/archive/YYYY/编号.md` 核对 id、完成或取消状态和 `## Closeout` 节中的 `final_state`、`archive_reason`。不会批量导入历史归档或改动原卡。

## 许可

项目代码见 [MIT](LICENSE.md)。内嵌的 Python 及其组件保留[原有许可](Python-LICENSE.txt)。第三方工具和服务不随项目授权。

## 可选的 Codex 深度整理

基础测试不联网。模型功能需要兼容 codex exec 的已登录 CLI，必须支持临时模式、忽略用户配置和规则、禁用记忆与子代理、只读沙盒、JSON 事件及输出 schema。默认探测 Applications 下的 Codex 和 ChatGPT、Homebrew、用户 .local/bin。调用失败时暂停，不降级为可写模式。

在专用测试账号创建两条虚构会话，跨会话更正同一项格式要求，另加一项受阻需求。选该目录，在深度整理中核对预览并确认调用。核对分组、状态、旧经验失效与依据。开启自动整理后，验证无变化不重复调用，追加虚构样本后再次调用。停止后确认结果清空。真实模型测试可能联网并使用额度。

## 持续整理回归

运行 python3 -B -m unittest discover -s tests。test_automation.py 使用临时目录和离线模型替身，覆盖跨项目轮换、授权范围、每日上限、归档、变更、启动恢复与迟到回复。安装后 portable/verify.py 检查持续授权、暂停和重开。真实模型试用前在专用账号确认所有目录，避免在含有未经授权资料的账号勾选自动整理。

## 经验验证与 Skill 隐私

在临时账号跑 portable/window-test.sh 后运行 python3 -B portable/codex-test.py，检查工具、钩子发现、隔离目录、历史候选复验与停用。不要用日常账号运行验收。测试命令只验证发现和处理器，不会替用户信任钩子。
每次修改两个 Skill 需审核全文及目录，排除机器、组织、任务、账号、会话、真实样本和凭据，再更新 portable/package.py 的 SHA-256 清单。若要兼容原版升级，只向 src/desktop.py 的 PREVIOUS 添加核实过的旧版摘要。

## 回合结束自动复核

test_results.py 覆盖匹配、重复、终止、范围撤销和运行器格式。portable/codex-test.py 检查 Codex 发现四项钩子，执行隔离的真实单元测试，将其退出码和输出按钩子协议回放给安装副本。未代替用户信任钩子，也不等于已验证所有客户端的自然触发。

## GitHub 自动发布

公开仓库推送与应用版本一致的正式标签（如 `v2.6.0`）后，GitHub Actions 在 macOS 上从该提交的源码构建。普通分支推送不发布。发布前先更新版本号和变更记录。流程运行隐私检查、单测、双架构构建、挂载安装和隔离用户验证，通过后才用 GitHub 临时令牌创建 Release。仅附加通用 DMG 和对应的 SHA-256 校验文件。云端重新构建的镜像可能与本地镜像字节不同，请用同一次发布的校验文件验证。

窗口交互和真实 Codex 接入仍在本机验收。工作流不使用个人配置或 Apple 开发者证书。

## Windows x64 测试版

Windows 分支和标签使用独立的 [Windows Beta 工作流](.github/workflows/windows.yml)。测试分支只验证，不发布。与安装程序版本一致的 windows-v 开头的 Beta 标签通过验收后创建 GitHub 预发布，保持 Mac 的 Latest 不变。

构建使用 GitHub 托管 Windows 2025、PowerShell 7、.NET Framework、WebView2、Inno Setup 6 和 Python 3.12+。下载的 Python 嵌入包及 WebView2 SDK 固定版本并校验哈希。可在独立虚拟机的干净源码根目录设置 RUNNER_TEMP 为新的临时文件夹，执行以下命令。

~~~powershell
./windows/runtime.ps1
python -X utf8 -B portable/verify.py .local/win
pwsh -File windows/build.ps1
~~~

安装卸载脚本仅供一次性 GitHub 虚拟机，会使用当前用户的标准安装位置。真实 Codex CLI 集成测试使用临时目录，无账号、无模型回合，不读取本机项目。安装包不包含测试程序、测试数据或 Codex CLI。完整 Win10/11 桌面兼容性、系统登录和模型效果还需实机反馈。
