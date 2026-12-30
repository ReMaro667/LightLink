# 旧版 Cloudflare 中转兼容说明

此方案保持域名和系统信任链验证，仅支持一个在线电脑端。使用自建 IP 服务时无需部署此项。

## 已有中转时

若 EXE 旁有本机预配的 data/relay-setup.bin，窗口会自动填写地址。保留原地址、留空密钥，点“保存并连接”即可。预设文件由 Windows 当前用户加密，换电脑或用户后不能直接使用。关闭远程或解除配对会撤销手机访问，保留独立的本机预设。若不再需要，请另行移除该预设并停用云端 Worker。通用压缩包不附带预设。

1. 两端安装 0.7，在同一可信局域网扫码配对。电脑左侧点“远程连接”，填写自己的 Worker HTTPS 地址和部署时设置的 HOST_SECRET。不要把密钥发给他人。
2. 手机在同一局域网打开轻连，等待“远程设置已同步”。电脑的“就绪”只表示电脑已连上中转。展开手机侧栏底部的电脑列表，应显示“局域网 · 已配置远程”。
3. 关掉手机 Wi-Fi，打开移动数据，等待聊天页顶部变为“远程”。点开已有会话验证。重新打开 Wi-Fi，手机保持前台，通常在 30 秒左右切回局域网。
4. 在电脑端“远程连接”中点“关闭远程”，立即停止接受远程请求。手机下次局域网连接时清除中转信息。点“解除配对”会同时撤销本机授权并清除中转配置，云端 Worker 不会自动删除。

## 自行部署

仅在尚无专用中转时执行。需要自己的 Cloudflare 账号、Node.js、npm 和 PowerShell 7。可先查看 [Durable Objects 额度与计费](https://developers.cloudflare.com/durable-objects/platform/pricing/)。本项目使用 SQLite 类型的 Durable Object，转发程序不往数据库写聊天记录。账号需能创建 workers.dev 子域名。

在本文件所在的 relay 目录执行以下命令。把示例服务名换成账号下未使用的名字。同名部署会更新已有服务。

```powershell
$name = "lightlink-" + [guid]::NewGuid().ToString('N').Substring(0,10)
npx wrangler@4 login
npx wrangler@4 deploy --name $name
npx wrangler@4 secret put HOST_SECRET --name $name
```

用密码管理器生成并保存一个随机主机密钥，例如 32 字节随机数编码为 64 个十六进制字符。在 secret put 的交互提示中输入，避免放进命令行、截图、仓库或聊天。未配置密钥时服务拒绝电脑注册。记下部署返回的 https 地址。若域名在当前网络不可达，可先检查 workers.dev 访问情况或配置自己的 HTTPS 域名。
