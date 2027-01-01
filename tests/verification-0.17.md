# 轻连 0.17 附件测试记录

## 结果

- Python 回归测试共 59 项，58 项通过，跳过需要已登录 Codex 的真实消息测试。附件用例覆盖只读项目发图、普通附件上传权限、分块位置、跨工具隔离、重复提交、文件变更、硬链接、下载授权保存和撤销。
- Android 14 的 Robolectric 界面测试 15 项通过。附件用例覆盖小屏深色布局、附件草稿恢复与移除、会话卡片刷新、打开图片选择和创建下载文档的系统请求。Windows 原生界面测试覆盖了 OpenCode 项目下载开关和配置保存。
- 本机 Codex App Server 和 OpenCode 1.19.6 分别连接回环模拟模型。两者均在请求中保留了图片输入，能从会话记录中取回图片。普通上传文件保存在临时项目中，模型请求包含相应的项目相对路径。
- 使用 Android 的 Link、Remote 通信代码，在本机局域网 HTTPS 和本地 Miniflare 中转分别发送一张 PNG 和一个 800123 字节的文件。测试核对同一消息的重复请求只写入一次、目录列表和会话中的文件路径一致、下载后图片和文件的字节与原件一致。
- APK 版本号 0.17，versionCode 18，通过 v2、v3 签名验证。Windows EXE 已打包并检查归档中包含附件模块。

## 复现

按 [0.9 测试记录](verification-0.9.md) 准备本地测试依赖，并安装 Codex 和 OpenCode。可将 LIGHTLINK_OPENCODE 指向 OpenCode 可执行文件的绝对路径。在仓库根目录运行下列 PowerShell 命令。

~~~powershell
.\build.ps1
.\tests\run-sidebar.ps1
.\tests\run-windows.ps1 -Wire -Window
$env:PYTHONPATH="$PWD"
$env:PYTHONUTF8="1"
.\.tools\winenv\Scripts\python.exe -B tests\codex_questions.py
.\.tools\winenv\Scripts\python.exe -B tests\opencode_live.py
.\.tools\winenv\Scripts\python.exe -B tests\remote_contract.py
.\build-windows.ps1
~~~

未使用 Android 真机、移动网络、公网中转或实际付费模型。系统文档提供方的读写行为以及不同模型对图片和文件格式的支持仍可能有差异。
