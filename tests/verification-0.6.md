# 轻连 0.6 检查记录

## 已验证

- 34 项 Python 用例中 33 项通过，跳过会向模型发送真实消息的 test_live。新增测试覆盖 DPAPI 保存失败、重启时复用端口和证书、撤销后重启、过期请求、重放、篡改与响应匹配。
- Windows 原生窗口测试、局域网 JVM 通信、临时项目列表与回执测试通过。独立 EXE 在临时空目录中启动，监听指定接口并正常关闭。
- Android 版本 0.6，versionCode 6，APK 签名 v2 和 v3 验证通过。
- 本地使用 Cloudflare Miniflare 和 workerd。测试桌面程序在模拟配对后重启，JVM 运行实际 Link.java 和 Remote.java。从局域网同步远程配置，把测试客户端的直连端口改为不可用，验证能切换中转、读取模拟会话、同一消息编号提交两次只触发一次处理、恢复局域网直连并停用远程访问。
- 同一流程在专用 Cloudflare Worker 和 Durable Object 上实测。公网测试使用系统信任链、临时设备身份和模拟对话，电脑与 JVM 在同一台测试机。没有使用真实 Codex 会话，也没有模拟手机基站环境。

## 复现本地测试

准备主 README 列出的依赖、JDK 17、Node.js、pnpm 和 .tools/json-test.jar。用 PowerShell 7 在仓库根目录执行。只使用自己的临时测试数据。

```powershell
.\tests\run-windows.ps1 -Window -Wire
New-Item -ItemType Directory -Force .tools/worker | Out-Null
pnpm --dir .tools/worker add miniflare@4.20250428.1 --ignore-scripts
$env:PYTHONPATH="$PWD"
.\.tools\winenv\Scripts\python.exe -B -X utf8 tests/remote_contract.py
```

## 尚未覆盖

- Android 真机安装、Android Keystore 保存与恢复、摄像头扫码、后台休眠和运营商网络切换。
- 公网长期运行、不同地区的延迟和可用性、账号流量额度、独立安全审计。
- 电脑在运行中更换网卡或局域网 IP 后需要重启服务。未设置远程时，地址变化可能需要重新扫码。
