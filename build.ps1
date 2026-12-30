# PowerShell 7, JDK 17, Android platform/build-tools 35, ZXing 3.5.3
$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
$build = Join-Path $PSScriptRoot ".tools\android-15"
$api = Join-Path $PSScriptRoot ".tools\android-35\android.jar"
$jdk = (Get-ChildItem .tools -Directory -Filter 'jdk-17*' | Select-Object -First 1).FullName
if (!$jdk) { $jdk=$env:JAVA_HOME }
$java = "$jdk\bin"
$work = ".tools\out"
$dist = Join-Path $PSScriptRoot 'dist'
$apk = Join-Path $work 'LightLink.apk'
New-Item -Force -ItemType Directory $dist | Out-Null
New-Item -Force -ItemType Directory "$work\classes","$work\dex" | Out-Null
function Invoke-BuildStep($exe) {
    & $exe @args
    if($LASTEXITCODE -ne 0){throw "Build failed in $exe"}
}
Invoke-BuildStep "$build\aapt2.exe" compile --dir android\res -o "$work\res.zip"
Invoke-BuildStep "$build\aapt2.exe" link -o "$work\unsigned.apk" -I $api --manifest android\AndroidManifest.xml "$work\res.zip"
$sources = (Get-ChildItem -LiteralPath android -Filter '*.java' -File).FullName
Invoke-BuildStep "$java\javac.exe" -encoding UTF-8 -source 8 -target 8 -bootclasspath $api -classpath ".tools\zxing.jar;$build\core-lambda-stubs.jar" -d "$work\classes" @sources
Invoke-BuildStep "$java\jar.exe" cf "$work\app.jar" -C "$work\classes" .
Invoke-BuildStep "$java\java.exe" -cp "$build\lib\d8.jar" com.android.tools.r8.D8 --min-api 26 --lib $api --output "$work\dex" "$work\app.jar" .tools\zxing.jar
Invoke-BuildStep "$java\jar.exe" uf "$work\unsigned.apk" -C "$work\dex" classes.dex
Invoke-BuildStep "$build\zipalign.exe" -f 4 "$work\unsigned.apk" "$work\aligned.apk"
$key = ".tools\local.p12"
if(!(Test-Path $key)){
    $env:LOCAL_SIGN_PASS=[Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(24))
    Set-Content .tools\local.pass $env:LOCAL_SIGN_PASS
    Invoke-BuildStep "$java\keytool.exe" -genkeypair -keystore $key '-storepass:env' LOCAL_SIGN_PASS -keyalg RSA -keysize 2048 -alias local -validity 3650 -dname 'CN=LightLink Local Debug'
}else{
    $env:LOCAL_SIGN_PASS=Get-Content .tools\local.pass
}
try {
    Invoke-BuildStep "$java\java.exe" -jar "$build\lib\apksigner.jar" sign --ks $key --ks-pass env:LOCAL_SIGN_PASS --out $apk "$work\aligned.apk"
    Invoke-BuildStep "$java\java.exe" -jar "$build\lib\apksigner.jar" verify --verbose $apk
} finally { Remove-Item Env:LOCAL_SIGN_PASS }
Copy-Item -LiteralPath $apk -Destination $dist -Force
Get-Item -LiteralPath "$dist\LightLink.apk" | Select-Object FullName,Length
