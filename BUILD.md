# 开发与本机验证

普通用户按 [使用指南](GUIDE.txt) 安装即可。首次打开不需要配置服务器、Python 或 API 密钥。只有选择接入项目时才需要本机 Codex。MCP 注册不会导入聊天历史，进度来自新提交的简报或用户另外授权的兼容任务文件。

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
