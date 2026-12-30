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
# CommonMark runs entirely on the device. Only a clean build needs Maven Central.
$markdown = @{
    'commonmark' = '679338E0B7FC15C02D275D598654B01A149893BC28A87992E90123C8D06AF25B'
    'commonmark-ext-gfm-strikethrough' = '7385CB637F04DC4CBDA4DDCA9C2FCD2AF7AC536A50E4C8D2C77F4748BB14BF41'
    'commonmark-ext-gfm-tables' = 'B54DC332F931E6D07C2766144C087B08F3693677E368151A67020B4E95BB4B99'
}
$jars = foreach ($name in $markdown.Keys) {
    $jar = ".tools\$name.jar"
    if (!(Test-Path $jar)) {
        Invoke-WebRequest "https://repo.maven.apache.org/maven2/org/commonmark/$name/0.24.0/$name-0.24.0.jar" -OutFile $jar
    }
    if ((Get-FileHash $jar).Hash -ne $markdown[$name]) { throw "Unexpected checksum for $jar" }
    $jar
}
$classpath = ($jars -join ';')
$resources = "$work\markdown"
New-Item -Force -ItemType Directory $resources | Out-Null
Push-Location $resources
try {
    Invoke-BuildStep "$java\jar.exe" xf "$PSScriptRoot\.tools\commonmark.jar" org/commonmark/internal/util/entities.txt META-INF/LICENSE.txt
    Copy-Item -LiteralPath META-INF/LICENSE.txt -Destination commonmark-LICENSE.txt -Force
} finally { Pop-Location }
Invoke-BuildStep "$build\aapt2.exe" compile --dir android\res -o "$work\res.zip"
Invoke-BuildStep "$build\aapt2.exe" link -o "$work\unsigned.apk" -I $api --manifest android\AndroidManifest.xml "$work\res.zip"
$sources = (Get-ChildItem -LiteralPath android -Filter '*.java' -File).FullName
Invoke-BuildStep "$java\javac.exe" -encoding UTF-8 -source 8 -target 8 -bootclasspath $api -classpath ".tools\zxing.jar;$build\core-lambda-stubs.jar;$classpath" -d "$work\classes" @sources
Invoke-BuildStep "$java\jar.exe" cf "$work\app.jar" -C "$work\classes" .
Invoke-BuildStep "$java\java.exe" -cp "$build\lib\d8.jar" com.android.tools.r8.D8 --min-api 26 --lib $api --output "$work\dex" "$work\app.jar" .tools\zxing.jar @jars
Invoke-BuildStep "$java\jar.exe" uf "$work\unsigned.apk" -C "$work\dex" classes.dex -C $resources org/commonmark/internal/util/entities.txt -C $resources commonmark-LICENSE.txt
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
