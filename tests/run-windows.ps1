# Local regression suite. Use -Window for isolated Tk checks, -Wire for the JVM/HTTPS contract.
param([switch]$Window,[switch]$Wire)
$ErrorActionPreference='Stop'
Push-Location (Split-Path $PSScriptRoot -Parent)
$previousPath=$env:PYTHONPATH
$previousLive=$env:LIVE_CODEX
function Invoke-LightLinkTest([string]$Executable) {
    & $Executable @args
    if ($LASTEXITCODE) { throw "Tests failed in $Executable" }
}
try {
    $env:PYTHONPATH="$PWD"
    $env:LIVE_CODEX="no"
    $python=Join-Path $PWD '.tools\winenv\Scripts\python.exe'
    if (!(Test-Path -LiteralPath $python)) {$python='python'}
    Invoke-LightLinkTest $python -B -m unittest test_bridge test_sync test_remote test_firewall test_attachments
    if ($Window) {
        Invoke-LightLinkTest $python -B tests\windows_smoke.py
    }
    $jdk=(Get-ChildItem .tools -Directory -Filter "jdk-17*"|Select-Object -First 1).FullName
    if (!$jdk) {$jdk=$env:JAVA_HOME}
    if (!$jdk -or !(Test-Path .tools\json-test.jar)) {throw "Need JDK 17 and .tools/json-test.jar for JVM tests"}
    New-Item -ItemType Directory -Force .tools\wire | Out-Null
    Invoke-LightLinkTest "$jdk\bin\javac.exe" -encoding UTF-8 -cp .tools\json-test.jar -d .tools\wire android\Link.java android\Remote.java android\ComputerBook.java android\ThreadIndex.java android\DraftBook.java android\ReplyParts.java android\ChatRows.java tests\MobileContract.java
    if ($Wire) {
        Invoke-LightLinkTest $python -B tests\mobile_contract.py "$jdk\bin\java.exe"
    } else {
        Invoke-LightLinkTest "$jdk\bin\java.exe" -cp ".tools\json-test.jar;.tools\wire" local.lightlink.MobileContract
    }
} finally {
    $env:PYTHONPATH=$previousPath
    $env:LIVE_CODEX=$previousLive
    Pop-Location
}
