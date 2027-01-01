# 轻连 0.18 远程配对测试记录

- 回归测试共 61 项，60 项通过，跳过一项需要真实 Codex 登录的消息测试。新用例覆盖密钥过期、取消、替换、重复使用、扫码同时配对、手机授权保存失败及原手机同步。附件功能的模型测试见 [0.17 检查记录](verification-0.17.md)。
- 本机 Miniflare 中转测试关闭了电脑的局域网监听。Android JVM 客户端只收到测试密钥和本机模拟服务器的路由信息。首次配对、重新载入配对记录、状态检查和项目会话列表请求全部走中转。原手机只保留局域网凭据时也可输入新密钥同步。另一个没有配对记录的客户端无法使用同步密钥。
- 以上流程分别测试了域名模式及 IP 证书指纹模式。测试使用回环 HTTPS 和临时证书，域名和 IP 均映射到本机测试服务。未调用公网服务器。原有中转的文件传输、消息去重、审批、提问、恢复直连和撤销授权测试通过。
- 16 项 Android Robolectric 测试通过。小屏深色界面可从“添加电脑”打开密钥输入框，检查无效输入不会启动相机。独立 Windows 测试窗口通过配对密钥生成、复制、取消及原有局域网二维码测试。
- Android 版本 0.18，versionCode 19，APK 通过 v2、v3 签名验证。未在 Android 真机、运营商网络或生产中转上验证。

按 [0.9 测试记录](verification-0.9.md) 准备本地依赖后，可从项目根目录复现。

~~~powershell
.\build.ps1
.\tests\run-sidebar.ps1
.\tests\run-windows.ps1 -Wire -Window
$env:PYTHONPATH="$PWD"
$env:PYTHONUTF8="1"
.\.tools\winenv\Scripts\python.exe -B tests\remote_contract.py
.\build-windows.ps1 -Name LightLink-0.18
~~~
