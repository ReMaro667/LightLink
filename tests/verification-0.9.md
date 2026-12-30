# 轻连 Android 0.9 检查记录

配套 Windows 0.7。使用现有电脑端和中转协议，Android 应用包名保持 local.lightlink。

## 已检查

- 使用 Robolectric 在 Android 14 的 JVM 测试环境中运行 5 项原生界面测试。覆盖 375 × 728 dp 的侧栏展开、项目筛选、搜索、返回顺序、打开会话、草稿恢复、按项目新建、过期列表结果丢弃及断线时打开电脑列表。检查 320 × 568 dp 深色环境中项目区的滚动边界、聊天正文和输入栏的可用空间。
- 测试通过真实控件触发筛选，核对项目切换前后侧栏实例相同、没有新弹层、正在阅读的会话未被替换。点会话才进入目标项目。测试用两条编号相同但分属不同项目的会话检查草稿隔离。
- JVM 模拟了旧版配对记录恢复、按电脑记住最近会话、隐藏项目过滤、同名电脑切换、重新配对和断开单台电脑。使用本机的两个临时 HTTPS 服务验证切换和回执。通过本地 Miniflare 中转测试五种状态下的心跳、消息去重及恢复直连。
- Python 回归共 38 项，37 项通过，跳过需要向真实 Codex 发送消息的用例。
- 版本号 0.9，versionCode 10。APK 通过 v2/v3 签名验证，签名证书和 0.8.1 相同。Windows 可执行文件保持不变。

## 复现

先按主说明准备 JDK 17 和本地构建依赖。界面测试使用可选的独立目录 .tools/ui-test，将 JUnit 4.13.2、Robolectric 4.14.1 及其运行依赖的 JAR 放在此目录内。AndroidX Test monitor 1.7.2、espresso-idling-resource 3.6.1 需要从 AAR 各自提取 classes.jar 并重命名以免覆盖。离线 SDK 使用 org.robolectric 的 android-all-14-robolectric-10818077.jar 和 android-all-15-robolectric-12650502.jar。测试脚本不会下载依赖或把测试代码放进 APK。局域网和中转测试依赖另见 [0.8 测试说明](verification-0.8.md)。

~~~powershell
.\build.ps1
.\tests\run-sidebar.ps1
.\tests\run-windows.ps1 -Wire
$env:PYTHONPATH="$PWD"
.\.tools\winenv\Scripts\python.exe -B -X utf8 tests\remote_contract.py
~~~

## 未覆盖

未在 Android 真机上检查覆盖安装、系统密钥库、相机、软键盘、手势、动画流畅度或移动网络。本次未向真实项目发消息，也未改动公网中转。
