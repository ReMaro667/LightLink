"""Run the real Windows accessibility selection logic against a disposable Chromium form."""
import base64
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time


def main(tmp):
    chromium = Path(os.environ["ProgramFiles"])/"Google/Chrome/Application/chrome.exe"
    powershell = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    mock = tmp/"card.html"
    mock.write_text("""<!doctype html><meta charset="utf-8"><title>LightLink fixture</title>
    <p>选择测试颜色</p>
    <section role="group" aria-label="问题卡片">
      <p>喜欢哪个颜色？</p>
      <div role="radiogroup" onchange="document.querySelector('button').disabled=false">
      <input type="radio" name="color" value="blue" aria-label="蓝色">蓝色
      <input type="radio" name="color" value="orange" aria-label="橙色">橙色
      </div><input aria-label="其他"><button disabled onclick="
        document.title='LightLink '+document.querySelector('input:checked').value">发送</button>
    </section>""","utf8")
    proc = subprocess.Popen([str(chromium),"--app="+mock.as_uri(),"--no-first-run","--disable-sync",
                             "--no-default-browser-check","--disable-background-networking",
                             "--user-data-dir="+str(tmp/"profile"),"--force-renderer-accessibility",
                             "--window-size=540,400"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        time.sleep(3)
        script=Path("question_card.ps1").read_text("utf8")
        # Replace only the window locator. This test cannot target the user's Codex.
        script=script[:script.index("function Get-CodexWindow")] + """
function Get-CodexWindow {
    $win=Get-Process -Id %d
    if ($win.ProcessName -ne 'chrome' -or $win.MainWindowTitle -notlike '*LightLink fixture*') {throw 'Not fixture'}
    $u::FromHandle($win.MainWindowHandle)
}
""" % proc.pid + script[script.index("function Get-Card"):]
        script += "\nStart-Sleep -Milliseconds 350\n(Get-Process -Id %d).MainWindowTitle\n" % proc.pid
        command=base64.b64encode(script.encode("utf-16le")).decode()
        def answer(options,anchor="选择测试颜色"):
            data=dict(anchor=anchor,questions=[dict(title="喜欢哪个颜色？",options=options)],choices=[1])
            result=subprocess.run([str(powershell),"-NoProfile","-NonInteractive","-EncodedCommand",command],
                                  input=json.dumps(data).encode(),capture_output=True,timeout=18)
            if result.returncode:
                raise RuntimeError(result.stderr.decode(errors="replace")[:900])
            return result.stdout.decode(errors="replace").strip()
        assert answer(["橙色","蓝色"]).startswith("mismatch")
        assert answer(["蓝色","橙色"],"别的会话").startswith("mismatch")
        result=answer(["蓝色","橙色"])
        assert result.startswith("sent") and "LightLink orange" in result,result
        print("PASS separate Chromium fixture: rejects mismatches and submits only selected option")
    finally:
        if proc.poll() is None:
            subprocess.run([str(powershell),"-NoProfile","-NonInteractive","-Command",
                            f"(Get-Process -Id {proc.pid}).CloseMainWindow()"],timeout=5,capture_output=True)
            try:
                proc.wait(6)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(5)


if __name__=="__main__":
    with tempfile.TemporaryDirectory(dir=".tools",ignore_cleanup_errors=True) as path:
        main(Path(path).resolve())
