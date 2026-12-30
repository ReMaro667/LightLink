# 轻连 0.7 检查记录

## 已验证

- Python 38 项中 37 项通过，跳过向真实 Codex 发送消息的 test_live。新增自建密钥和地址匹配、错误证书拒绝、手机配置不含主机令牌的检查。
- 隔离的 Windows 窗口验证了自建配置优先、密钥遮罩、单独复制密钥、整组粘贴、文件迁移、取消导入、旧预设保留、项目显示和解除授权。
- 桌面 JVM 运行 Android 的 Link 和 Remote，使用真实局域网地址及公网 IP 中转。临时电脑端重启后恢复证书、端口、配对和项目，手机模拟直连中断，经过 HTTPS 和 WSS 收发模拟对话。同一消息编号提交两次，模拟处理仅触发一次。恢复局域网后切回直连。错误证书指纹测试通过。
- 自建公网中转验证了主机认证、拒绝匿名请求、两个临时电脑通道并发和隔离、过期会话、断线释放请求、自动重连。通过 systemd 确认服务运行和开机自启，未重启整台服务器。
- 使用隔离的空项目目录启动打包后的 EXE，确认它能恢复临时配对、连上公网自建中转并正常退出。APK 为 versionCode 7，已通过 v2/v3 签名验证。
- 旧版 Cloudflare 兼容路径已通过本地 Miniflare / workerd 验证。没有改动原有云服务。

## 复现

用 PowerShell 7 在仓库根目录执行。需具备主说明列出的本地构建与测试依赖。旧版中转本地运行时依赖见 [0.6 测试记录](verification-0.6.md)。

```powershell
.\tests\run-windows.ps1 -Window -Wire
$env:PYTHONPATH="$PWD"
.\.tools\winenv\Scripts\python.exe -B -X utf8 tests\remote_contract.py
```

以下命令仅用于自己的已授权公网中转，按需指定当前用户的本机预设。测试使用独立临时票据，不需要真实项目或 Codex 令牌。

```powershell
.\.tools\winenv\Scripts\python.exe -B -X utf8 tests\remote_contract.py --direct dist/data/relay-direct.bin
.\.tools\winenv\Scripts\python.exe -B -X utf8 tests\direct_channels.py dist/data/relay-direct.bin
```

## 未覆盖

未在真实 Android 手机上验证相机、后台休眠、Android Keystore、移动数据和运营商网络。两个临时电脑通道在同一台测试机上运行。未用真实模型对话做公网测试。未进行长期负载测试或独立安全审计。
