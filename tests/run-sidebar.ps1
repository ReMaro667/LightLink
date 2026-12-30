# Optional offline Android view tests. See verification-0.9.md for the JVM and test classpath.
$ErrorActionPreference='Stop'
Push-Location (Split-Path $PSScriptRoot -Parent)
try {
    $jdk=(Get-ChildItem .tools -Directory -Filter 'jdk-17*' | Select-Object -First 1).FullName
    if (!$jdk) { $jdk=$env:JAVA_HOME }
    $lib=Join-Path $PWD '.tools\ui-test'
    $classes=Join-Path $PWD '.tools\out\classes'
    if (!(Test-Path "$classes\local\lightlink\Sidebar.class")) { throw 'Run build.ps1 first' }
    if (!(Test-Path "$lib\robolectric-4.14.1.jar")) { throw 'Missing Robolectric test dependencies in .tools/ui-test' }
    $cp="$lib;$classes;$PWD\.tools\zxing.jar;$PWD\.tools\commonmark.jar;$PWD\.tools\commonmark-ext-gfm-tables.jar;$PWD\.tools\commonmark-ext-gfm-strikethrough.jar;$lib\*"
    & "$jdk\bin\javac.exe" -encoding UTF-8 -cp $cp -d $lib tests\SidebarTest.java
    if ($LASTEXITCODE) {throw 'Could not compile SidebarTest'}
    & "$jdk\bin\java.exe" "-Djava.io.tmpdir=$lib" "-Drobolectric.dependency.dir=$lib" "-Drobolectric.offline=true" "-Drobolectric.usePreinstrumentedJars=false" "-Duser.home=$lib" -cp $cp org.junit.runner.JUnitCore local.lightlink.SidebarTest
    if ($LASTEXITCODE) {throw 'Sidebar tests failed'}
} finally { Pop-Location }
