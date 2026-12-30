# 独立中转的部署和维护

已经在使用自建服务器时，无需重新安装或生成主机密钥。以下是另起一台服务器时的操作，示例环境为 Ubuntu 24.04、Python 3.12 和 systemd。仅适用于获授权的私人设备。部署前请向服务商核对公网访问、备案等适用要求。

## 服务组成

- 只需一台具有固定公网 IPv4 的服务器。从外部开放 TCP 443 给轻连，保留自己的管理通道。不要向公网开放电脑端的轻连局域网监听端口。
- 服务用独立的 systemd 动态用户运行。私钥和校验值通过 LoadCredential 以只读方式传递。应用不启用请求访问日志，无数据库或离线信箱。内存仅保留在线路由、临时请求及密文。系统与云服务商仍可能记录连接元数据。
- 每台电脑先完成 TLS 验证，再用 WSS 注册临时路由。电脑发给手机的两把加密密钥及配对凭据不交给服务器。每个设备票据最多同时处理 8 个请求，45 秒超时，单个回复帧最大 8 MiB。最多同时在线 8 个电脑端，每台电脑的配对关系独立。相同票据重连时只替换自己的旧连接。
- 证书和主机令牌都是私有部署的一部分。客户端使用指纹固定和证书有效期校验，不能用浏览器是否显示绿色锁判断可用性。手机无需安装额外根证书。

## 首次安装

确认 TCP 443 空闲，将本目录的 server.py 和 lightlink-relay.service 上传到自己控制的服务器，在文件所在目录执行。服务端不需要 Codex。请在干净目录运行，已有私钥和预设时不要重新初始化。

```bash
sudo install -d -m 755 /opt/lightlink-relay
sudo install -d -m 700 /etc/lightlink-relay
sudo install -m 644 server.py /opt/lightlink-relay/server.py
sudo install -m 644 lightlink-relay.service /etc/systemd/system/lightlink-relay.service
sudo python3 -m venv --without-pip /opt/lightlink-relay/venv
sudo python3 -m pip --isolated --python /opt/lightlink-relay/venv/bin/python install --index-url https://pypi.org/simple 'aiohttp>=3.13.4,<4'
```

上述方式使用系统 Python 的 pip 和 venv 模块，缺少时需安装 python3-pip 和 python3-venv。建议定期在测试环境验证安全更新。

用服务器实际公网 IPv4 替换文档示例地址。新建证书时服务器只保管 TLS 私钥，公钥证书可通过已验证的 SSH 连接取回。

```bash
IP=192.0.2.1
sudo sh -ec '
  cd /etc/lightlink-relay
  umask 077
  test ! -e tls.crt && test ! -e tls.key || exit 1
  openssl req -new -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -sha256 -nodes -days 1825 -subj /CN=LightLink -addext "subjectAltName=IP:$1" -addext basicConstraints=critical,CA:FALSE -addext keyUsage=critical,digitalSignature -addext extendedKeyUsage=serverAuth -keyout tls.key -out tls.crt
' sh "$IP"
sudo openssl x509 -in /etc/lightlink-relay/tls.crt -noout -dates -checkip "$IP"
```

## 主机配置

在受信任的管理电脑上，通过已核实主机指纹的 SSH 连接取得 tls.crt 公共证书，避免从未认证的网络请求导入指纹。以下示例使用项目的 Windows Python 环境、已有的 OpenSSH 配置别名和可免交互执行的 sudo。在仓库根目录运行，先替换示例 IP 和 SSH 配置。不要在已有部署上覆盖正在使用的配置。脚本不会把明文令牌写到终端。

```python
from pathlib import Path
from hashlib import sha256
import secrets, ssl, subprocess
from pairing import Pairing
from relay_client import validate_setup

ip = "192.0.2.1"  # 换成真实公网地址
ssh = ["ssh", "-o", "StrictHostKeyChecking=yes", "my-relay"]
store = Pairing(Path("dist/data/relay-direct.bin"))
if store.path.exists():
    raise SystemExit("已有本机配置，停止初始化")
pem = subprocess.check_output(ssh + ["sudo -n cat /etc/lightlink-relay/tls.crt"])
pin = sha256(ssl.PEM_cert_to_DER_cert(pem.decode("ascii"))).hexdigest()
token = secrets.token_urlsafe(32)
store.save(validate_setup(ip, "LL1_" + pin + "_" + token))
digest = sha256(token.encode("ascii")).hexdigest().encode("ascii")
subprocess.run(ssh + ["sudo -n sh -c 'umask 077; set -C; cat > /etc/lightlink-relay/host.sha256'"],
               input=digest, check=True)
```

确认三个凭据文件均存在后再启动。

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now lightlink-relay
systemctl is-active lightlink-relay
systemctl is-enabled lightlink-relay
```

## 维护

- 查看运行状态可执行 `systemctl status lightlink-relay`，查看最近事件可执行 `sudo journalctl -u lightlink-relay -n 30`。不要将密码、令牌、私钥或完整连接信息写入日志。
- 查看证书时间可执行 `sudo openssl x509 -in /etc/lightlink-relay/tls.crt -noout -dates`。此方式使用约五年的专用证书，不自动续签。提前安排更换。地址或证书变更时，安全取得新证书指纹，更新完整主机密钥和电脑预设，再在局域网同步每部已配对手机。切勿跳过 TLS 校验。
- 主机令牌遗失或泄露时，在受信任的管理电脑上重新生成随机令牌，轮换服务器校验值，重启服务，更新所有授权电脑。服务端的校验值无法直接当成主机密钥使用。
- 更新程序前备份 server.py 与 service 文件，替换后使用 `sudo systemctl daemon-reload` 和 `sudo systemctl restart lightlink-relay`。重启会断开当前请求，不会自动重发。停用可执行 `sudo systemctl disable --now lightlink-relay`。
