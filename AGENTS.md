# Repository Guidelines

## Project Structure

LightLink connects an Android client to Codex and OpenCode sessions on Windows.

- Root Python modules implement the desktop host. Start with `windows_host.py` for startup, `dashboard.py` for the UI, and `bridge.py` for HTTPS requests and project access.
- `android/` contains the Java client, `AndroidManifest.xml`, and artwork in `res/drawable/`. Check `Link.java` alongside `bridge.py` when changing the protocol.
- `relay/` contains the optional self-hosted Python server and Cloudflare Worker.
- Root `test_*.py` files cover Python behavior. `tests/` holds integration scripts, Java tests, and release verification notes.

## Build and Run

Run commands from the repository root in PowerShell 7 on Windows.

- `.\build-windows.ps1 -Python python` creates `.tools/winenv` and packages `dist/LightLink.exe`. Use Python 3.12 x64 with Tcl/Tk, pip, and venv.
- `.\Start.cmd` launches the Windows host from source. Passing `--project` replaces the saved sharing list.
- `.\build.ps1` builds, signs, and verifies `dist/LightLink.apk`. Follow the [README](README.md#从源码构建) for JDK 17, Android SDK 35, and ZXing setup.

Overwrite `dist/LightLink.apk` and `dist/LightLink.exe` in place when rebuilding. Use the default filenames without version suffixes.

## Coding Style

Use four spaces for Python and Java and two for `relay/worker.mjs`. Use `snake_case` for Python functions, `lowerCamelCase` for Java methods, and `PascalCase` for classes. Keep Java source compatible with Java 8. No repository-wide formatter or linter is configured. Follow nearby code and preserve Chinese UI text.

## Testing

Run `.\tests\run-windows.ps1` for Python `unittest` and offline JVM contract tests. It requires JDK 17 and `.tools/json-test.jar`. Add `-Window` for Tk smoke tests or `-Wire` for JVM-to-host HTTPS checks.

After building Android, run `.\tests\run-sidebar.ps1` for JUnit/Robolectric UI tests. See [test setup](tests/verification-0.9.md) for local dependencies.

Name Python cases `test_<behavior>` in `test_<module>.py`. Add regression cases for changed behavior. No numeric coverage threshold is configured. Keep `LIVE_CODEX` unset for manual runs unless you intend to consume model requests.

## Commits and Pull Requests

Once a feature or fix is complete and relevant checks pass, commit the related changes and push the current branch to its upstream. Leave unrelated work uncommitted.

Write commit subjects in imperative English. Recent commits start with verbs such as `Support`, `Show`, and `Enable`.

In each pull request, describe the change and affected platforms, link relevant issues, and list checks run and skipped. Include screenshots for UI changes. Redact pairing codes and QR codes. Keep signing keys, local data, and build outputs out of Git.
