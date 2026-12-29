# LightLink 轻连

在 Android 手机上继续 Windows 电脑里的 Codex 对话。通过局域网扫码配对，按项目查看历史、追问或新建会话。

**Windows x64 · Android 8.0+ · v0.5 测试版**

一台电脑可配对一部手机。电脑运行已登录的 Codex，手机通过 HTTPS 访问电脑上的轻连，无需另搭中转服务器。本版只支持 Codex，不包含 OpenCode、外网中继、远程审批、代码编辑和后台通知。

[从源码构建](#从源码构建) · [使用说明](Windows使用说明.txt) · [测试记录](tests/verification-0.5.md)

## 0.5 使用提示

- 电脑端按 Ctrl+F 搜索项目名或目录，Esc 收起。筛选只影响电脑列表。启动时不可用的项目单列，接回磁盘后点「重试」，保留原来的可见性。
- 同一台轻连电脑端的项目共用一个按需启动的 Codex 读取进程。每个正在发送的项目仍使用独立的写入进程，写入互斥规则不变。
- 两端均为 0.5 时，一次请求汇总所有启用项目，内容不变时只传更新状态。旧端仍可通过原接口通信。没有新消息时仍会检查 Codex，减少的是重复传输量。
- 手机查看长回复时可以向上翻阅，点「最新消息」回到底部。回复支持复制全文，围栏代码块支持横滑、换行及单独复制。返回会话列表时恢复筛选、搜索和阅读位置。
- 仅对本次手机发起的任务尝试展示生成中的助手正文。回复结束后重新读取 Codex 保存的正式会话。网络断开不会自动重发，手机会在同一配对下尝试补查回执。电脑内存保留最近 128 条提交结果，不将消息内容写入项目缓存。电脑重启、配对变化或回执已淘汰时，先查看会话再决定是否重发。
- 页面恢复依赖 Android 保留该任务的状态，按最近编辑优先，草稿快照总量约 96,000 个 UTF-16 单位。主动退出、强制停止、清理任务或重新配对后请勿依赖草稿恢复。代码或回复复制后会出现在系统剪贴板。

## 从源码构建

仓库提供源码和构建脚本，安装包、开发工具和个人签名文件不随源码提交。请在 Windows 上使用 PowerShell 7，从仓库根目录运行命令。

### Windows

安装带有 Tcl/Tk、venv 和 pip 的 Python 3.12 x64，执行以下命令。脚本会在 `.tools/winenv` 内安装打包依赖，生成 `dist/LightLink.exe`。

```powershell
.\build-windows.ps1 -Python python
```

### Android

准备 JDK 17 并配置 `JAVA_HOME`，或把 JDK 放在 `.tools/jdk-17*`。按下表放置 Android SDK 与扫码依赖。

| 依赖 | 本地位置 |
| --- | --- |
| Android SDK Build Tools 35 | `.tools/android-15/` 下直接包含 aapt2.exe、zipalign.exe 和 lib 目录 |
| Android SDK Platform 35 | `.tools/android-35/android.jar` |
| [ZXing Core](https://github.com/zxing/zxing) 3.5.3 | `.tools/zxing.jar` |

```powershell
.\build.ps1
```

构建生成 `LightLink.apk`。首次运行会创建本地测试签名。请私下备份 `.tools/local.p12` 和 `.tools/local.pass`，后续覆盖安装需要相同签名。

## 开始使用

**Windows 免安装版**　构建完成后，另一台 Windows x64 电脑可直接运行 `dist\LightLink.exe`，选择 Codex 项目文件夹。无需安装 Python，目标电脑需有已登录的 Codex。运行 `.\dist\LightLink.exe --check` 可进行本机自检。源码启动脚本 Start.cmd 需本机 Python 环境已安装 cryptography、reportlab 和 Pillow。

1. 更新两端并关闭旧版。双击 `dist\LightLink.exe`，在独立的“共享项目”窗口中逐个添加文件夹。最小化后仍在运行。界面由 Tk 绘制，控制操作直接调用本地服务，无需浏览器和控制台。若 Windows 提示防火墙授权，仅在可信的专用网络使用。
2. 将 `LightLink.apk` 传给手机安装，打开“轻连”，允许相机权限。手机连接相同局域网，在电脑“共享项目”页顶部点“显示配对码”，用手机应用扫描二维码。二维码是临时凭证，只用一次，5 分钟有效，请勿分享。配对成功后自动收起二维码，顶部显示连接状态、上次联系时间和“解除配对”。
3. 默认合并所有已启用项目的最近会话，每个项目最多读取 50 条，按更新时间排序。点项目名筛选，或搜索项目名、标题与摘要。点月亮或太阳切换配色，初始跟随系统，手动切换后记住选择。每条会话最多展示最近 100 条用户及助手文本。界面在前台每 2 秒检查对话变化，手机提交的任务回复中约每 0.9 秒检查一次，列表每 6 秒更新。草稿按项目和会话分开，Android 回收页面后通过系统保存的页面状态尝试恢复。重新配对会清空草稿。
4. 手机前台约每 4 秒检查连接，网络中断时显示横幅，自动重连不重发。切到后台时尝试通知电脑。电脑收到后台通知后显示“手机在后台”，约 60 秒后转为“已配对 · 暂无活动”。未收到后台通知、约 14 秒无请求时也会显示暂无活动。Android 熄屏后可能暂停网络，桌面端无法据此确认手机是否仍在线。
5. 等手机显示回复、恢复可发送状态后，再从电脑端打开同一条会话。关闭轻连窗口即可停止服务。重启后自动恢复上次的共享项目，手机点右上角状态，选“重新扫码 / 更换电脑”。关闭“在手机端显示”后，项目留在电脑列表，手机不能继续请求该项目。已经开始的任务会继续。点击“•••”可确认移除轻连项目记录，保留文件和 Codex 会话。
6. “运行日志”显示本次运行最近 300 条事件，不写入磁盘。项目名称在添加时从本机 Codex 的 local-projects 记录只读匹配，未匹配时使用文件夹名。手机的项目列表不再包含完整路径。

**项目缓存**　添加、切换显示或移除项目后立即保存到 EXE 旁的 `data/projects.json`，源码版以 dashboard.py 所在目录为准。缓存包含项目显示状态、排序、绝对路径及最近 12 个手动添加的项目，不保存配对凭证。旧版 AppData 记录只导入最近使用，升级后需手动重新添加一次。将轻连解压到可写目录，更新时保留 data 文件夹。保存失败会提示，不回退到系统盘。请勿随安装包分发自己的项目缓存。

首次启动没有默认共享项目。普通启动在「目录暂不可用」中保留无法访问的目录。显式传入 `--project` 会替换并保存共享列表。要指定启动项目或网卡，可在 PowerShell 中替换下面的路径和地址。

```powershell
.\Start.cmd --project "D:\projects\my-app" --ip 192.168.1.20
.\dist\LightLink.exe --project "D:\projects\app" --project "D:\projects\api"
```

如果桌面占用会话，仍可以阅读。发送会提示占用，保留草稿，不会新建分支或自动重试。仅切换聊天不足以释放写锁。在确保桌面任务结束后，可以完全退出官方桌面客户端，再在手机上重试。不要为测试中断正在运行的任务。手机发起的每轮都会在结束后关闭独立写入进程。

**使用范围**　手机端新建和恢复会话时使用 Codex 的 read-only 沙箱，不提供命令审批。此模式仍可读取文件并调用已配置的模型，请仅配对自己的设备。项目筛选限制会话列表和历史，不能作为文件系统隔离。试用期间不建议在含敏感数据的项目运行。没有自动开放防火墙或添加开机启动项。

## 验证与构建

- 0.5 本地回归使用模拟项目和事件。网络测试使用隔离的 HTTPS 服务，不启用 LIVE_CODEX。Windows 可在 PowerShell 7 里运行 `./tests/run-windows.ps1 -Window -Wire`，省略开关时只运行回环测试和离线 Java 用例。需要本地构建依赖和 .tools/json-test.jar。详见 [0.5 检查记录](tests/verification-0.5.md)。
- Python 回归运行 `python -B -m unittest test_bridge test_sync`。Windows 界面回归在项目根目录将 PYTHONPATH 设为当前目录，再运行 `python -B tests/windows_smoke.py`。
- Java 端回归使用 JDK 17 与已有 .tools/json-test.jar。编译 tests/MobileContract.java、android/Link.java、android/DraftBook.java、android/ReplyParts.java 到 .tools/wire，再运行 `python -B tests/mobile_contract.py java`。它会在本机私有地址短暂提供模拟项目，检查客户端和电脑端的实际通信。
- 0.4.1 Windows 将配对和手机状态合并到共享项目页，采用抗锯齿图标和纯黑日志面板。已有 Android 0.4 无需更新。
- 0.4 已验证 Windows 原生界面、项目开关、隐藏后访问限制和缓存恢复。Java 客户端使用模拟会话与 Windows 服务联调，通过排序、隐藏与恢复测试。Android APK 编译和签名通过，尚未在真机上检查界面。
- 0.3 已检查打包版窗口、自检对话框和监听端口，测试了原生窗口项目管理、运行日志、后台状态和名称回退。Android 端编译和签名通过，未在手机上实测熄屏行为。

- 0.2 通过了 6 项本地测试，包括多项目隔离、占用冲突和真实会话接续。浏览器测试覆盖添加、移除、重新添加和在线状态变化。使用桌面 JVM 测试了手机端请求多项目列表、断线、恢复和解除配对，尚未在 Android 真机上验证新版界面。

- 本地已通过配对防重放、过期、跨项目限制和 Codex 实际收发与占用冲突测试。WLAN 测试使用桌面 JVM 运行 Android 的 Link.java 与测试数据，验证证书指纹、配对、列表。ZXing 已反向解析二维码图案。未做 Android 实机安装、相机预览和触摸测试。
- 官方桌面打开后切走约 38 分钟，两个测试会话仍拒绝另一个写入进程。未修改官方桌面配置，也没有验证让桌面自身主动卸载会话的方法。
- 运行环境为 Windows Python 3.12、cryptography、reportlab、codex.exe。本机启动脚本会寻找 Codex 自带的 Python。运行 `python test_bridge.py` 测试离线逻辑，设环境变量 `LIVE_CODEX=yes` 会额外创建真实测试会话并消耗模型请求。
- 本机 PowerShell 7 执行 `.\build.ps1` 重新编译。依赖位于 .tools，包含 Microsoft JDK 17、Android Build Tools 35、Android Platform 35 和 ZXing Core 3.5.3。APK 是本地测试签名，.tools/local.p12 和 .tools/local.pass 仅供本机后续更新使用，勿上传或发送。扫码库见 [ZXing](https://github.com/zxing/zxing)。

## 早期 Codex Windows 共用会话验证记录

2026-12-28 本机实测，桌面端配套的 codex.exe 版本为 0.180.0-alpha.5.1。用 Windows 上的独立 Python 进程模拟手机端的本地代理。未连接 Android 或云服务器。未验证 OpenCode。

## 实测结果

- 独立 App Server 通过 thread/list 和 thread/read 读到了当前 Codex Desktop 发起的会话。
- 首轮测试继承了桌面环境。复测移除了子进程的 CODEX_* 环境变量（保留 CODEX_HOME），新会话来源标识确认为 sync_probe。
- 两个独立进程先后接续同一条测试会话，第二个进程能引用第一个进程收到的回复。
- 通过 Windows 的 Codex 会话链接在桌面继续对话，独立读取端能观察到新增消息。轮询时间包含模型响应耗时。
- 两个独立进程同时恢复同一会话时，后者收到 already has an active writer。首轮测试还确认，真实桌面加载该会话后，独立进程恢复也被拒绝。桌面切到另一条会话约 4 秒后仍然拒绝。未测自动释放时限。

## 复现

在 Windows 上使用已登录的 Codex、Python 3.10+，确保 codex.exe 在 PATH 中。从项目目录执行以下命令。第一条会在当前项目新建持久会话，消耗两次模型请求。第二条只读取指定会话，不打印消息内容。

```powershell
python sync_probe.py --test
python sync_probe.py --desktop <替换为会话ID> --watch 60
```

第一条完成后，在 Windows PowerShell 用 `Start-Process 'codex://threads/替换为会话ID'` 打开测试会话。在轮询期间从桌面端要求复述上条回复并追加 /PC，观察消息数从 4 变为 5 和 6。桌面操作与检查由本次验证单独执行，Python 脚本本身不操作图形界面。

## 共享后台对照实验

本机桌面版 26.1218.6710.0 的日志显示本地连接为 `hostId=local transport=stdio`。检查时该进程没有监听 TCP 端口，`codex app-server proxy` 和 `codex app-server daemon version` 均无法连接默认控制套接字（Windows 10050）。不能据此排除其他版本或其他连接配置。上次测试会话切走约 15 分钟后仍返回 active writer。

在 PowerShell 7 中运行以下命令。默认只测试两个客户端能否看到同一进程加载的会话。加上 -Chat 会新建持久测试会话并发送两条模型请求。脚本临时打开仅绑定 127.0.0.1 的随机端口，使用随机令牌鉴权，最后停止测试进程。

```powershell
.\shared_probe.ps1
.\shared_probe.ps1 -Chat
```

B 能从 thread/loaded/list 看到 A 新建的会话。空会话在首条消息前尝试恢复时出现 no rollout found，所以先让 A 发出第一条消息。A 不断开，B 成功 thread/resume 并发起第二轮。双方收到了同一 turn/completed 事件，并读到相同的最终回复。

该实验确认共享后台可以交替发送消息。两个测试客户端都是脚本，未证明 Windows 桌面应用可切换到指定后台。验证真实接入时，应让桌面先打开测试会话，外部连接在恢复前从 thread/loaded/list 找到该 ID，然后发起新轮次，确认桌面自动显示回复并可继续发送。

## 借鉴 T3 Code 的主动交接实验

T3 Code 让自己的桌面和移动客户端共用服务端。其 [启动参数](https://github.com/pingdotgg/t3code/blob/b046b094619084c3e507d6ddfbf23da9b6817d5a/apps/server/src/provider/codexLaunchArgs.ts)在支持的版本上设置 `thread_unload_delay_secs=0`，其 [适配器](https://github.com/pingdotgg/t3code/blob/b046b094619084c3e507d6ddfbf23da9b6817d5a/apps/server/src/orchestration-v2/Adapters/CodexAdapter.ts#L10746-L10784)主动取消自身订阅。[Codex 官方测试](https://github.com/openai/codex/blob/main/codex-rs/app-server/tests/suite/v2/thread_unsubscribe.rs)覆盖了卸载延迟和保持订阅的情况。

在本机用两个独立进程复现，测试对象是 shared_probe.ps1 -Chat 已完成的两轮会话。请在桌面尚未打开该测试会话时运行。脚本只恢复和检查历史，不发起模型请求。

```powershell
python handoff_probe.py "替换为测试会话ID"
```

未指定延迟时，持有者返回 unsubscribed 后 45 秒仍加载。仅对测试进程指定 1 秒或 0 秒时，持有者均收到 thread/closed，另一进程成功恢复。0 秒实验完成两次进程间交接，全程两进程在线，历史一致。非持有者请求取消订阅得到 notLoaded，接管仍遭拒绝。设置卸载延迟不能让另一个仍订阅的桌面进程交出会话。未修改桌面配置。

## 对产品的影响

独立服务可以读取已打开的会话。写入前必须处理占用冲突，不能假设切换会话就能接管。桌面已占用时，本次通过 UI Automation 让桌面自身发送消息，依赖可交互的 Windows 会话、正确的窗口和空白输入框。未验证锁屏、无人值守或后台无焦点操作。正式实现应优先验证可否由桌面现有进程提供受支持的共享连接。禁止直接改写历史文件或强制清理写锁，以免丢失消息。
