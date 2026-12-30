# 轻连 Android 0.8 检查记录

本次只升级手机端，配套 Windows 0.7。电脑端协议和中转服务均未改动。

## 已验证

- 在桌面 JVM 上运行手机应用使用的 ComputerBook、DraftBook、Link 和 Remote。旧版单电脑记录迁移后保留原凭证和自建中转设置。两台电脑名称和局域网地址相同时，仍能独立选择、保存备注、恢复选中项和清除单台电脑的草稿与回执。相同证书重新配对后只保留新授权。
- 在本机启动两个独立的 HTTPS 电脑端服务，使用临时目录和模拟会话。每台配对一次，再序列化、重新加载并交替选择 6 次。两端刻意使用相同的项目编号与消息编号，检查各端仅接收到自己的提交。第一台解除配对后，第二台仍能读取正确回执。
- 在本地 Miniflare / workerd 上，验证切换到其他电脑再切回后能恢复中转配置，直连不可用时通过中转收发，重复提交去重，恢复局域网后重新直连。未使用公网凭据。
- Python 测试共 38 项，通过 37 项，跳过向真实 Codex 提交消息的测试。隔离的 Windows 窗口回归通过。
- 轻连 APK 版本号 0.8，versionCode 8，包名 local.lightlink。v2 和 v3 签名验证通过，签名证书和 0.7 安装包一致。

## 0.8.1 远程心跳回归

- 桌面 JVM 使用 0.8 客户端代码复现了连续远程心跳和后台通知缺少 directRelay 标记的问题。修复后，局域网直连、首次切入中转、连续远程心跳、后台通知、恢复局域网五个阶段都收到了该标记。
- APK 版本号 0.8.1，versionCode 9。v2 和 v3 签名验证通过，签名证书与 0.7 和 0.8 一致。构建脚本将 APK 放在 dist 目录。

## 复现

使用 PowerShell 7，按主说明准备好本机依赖后在项目根目录运行。

~~~powershell
.\tests\run-windows.ps1 -Window -Wire
$env:PYTHONPATH="$PWD"
.\.tools\winenv\Scripts\python.exe -B -X utf8 tests\remote_contract.py
.\build.ps1
~~~

## 尚未实测

没有在 Android 真机或模拟器上操作。覆盖安装后读取 Android Keystore、相机授权、扫码取消、深浅色界面和移动网络切换仍需实机检查。两台电脑的局域网测试使用本机两个服务实例。本次未连接公网自建中转。
