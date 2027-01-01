# Build in an isolated environment. The resulting EXE needs no external Python.
param([string]$Python = "python", [ValidatePattern("^LightLink(-[0-9.]+)?$")][string]$Name = "LightLink")
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$venv = "$PWD\.tools\winenv"
$builder = "$venv\Scripts\python.exe"
if (!(Test-Path $builder)) {
    & $Python -m venv --without-pip $venv
    if ($LASTEXITCODE) { throw "venv creation failed" }
}
if (!(Test-Path "$venv\Lib\site-packages\PyInstaller") -or !(Test-Path "$venv\Lib\site-packages\websockets")) {
    & $Python -m pip --python $builder install --only-binary=:all: pyinstaller==6.22.3 cryptography==50.0.2 reportlab==4.4.9 websockets==15.0.1
    if ($LASTEXITCODE) { throw "Build dependencies unavailable" }
}
$work = "$PWD\.tools\windows"
New-Item -ItemType Directory -Force $work | Out-Null
$env:PYINSTALLER_CONFIG_DIR = "$work\cache"
& $builder -c 'import tkinter as tk; tk.Tcl().eval("info library")'
if ($LASTEXITCODE) { throw "Tcl/Tk unavailable. Build stopped before replacing the desktop EXE." }

# Reproduce the link mark from the Android launcher in Windows icon sizes.
@'
from PIL import Image, ImageDraw
from math import cos, sin, radians, sqrt
from pathlib import Path
im = Image.new("RGBA",(864,864))
draw = ImageDraw.Draw(im)
draw.rounded_rectangle((0,0,863,863),radius=192,fill="#006b61")
def arc(cx,cy,start,end):
    return [(cx+sqrt(200)*cos(radians(a)),cy+sqrt(200)*sin(radians(a))) for a in range(start,end+1)]
line = [(57,36)] + arc(73,40,225,405) + arc(54,59,45,135)
for sign,color in [(1,"white"),(-1,"#92f8cb")]:
    pts = [(round(432+sign*8*(x-54)),round(432+sign*8*(y-54))) for x,y in line]
    draw.line(pts,fill=color,width=56,joint="curve")
    for x,y in (pts[0],pts[-1]):
        draw.ellipse((x-28,y-28,x+28,y+28),fill=color)
im.save(Path(".tools/windows/LightLink.ico"),sizes=[(s,s) for s in (16,24,32,48,64,128,256)])
'@ | & $builder -
if ($LASTEXITCODE) { throw "Icon generation failed" }
$extra = @('--add-data', "$work\LightLink.ico;.", '--add-data', "$PWD\question_card.ps1;.")
# Codex's bundled Python has a patched ssl.py that always reads this file.
$rejected = & $builder -c 'import ssl, pathlib; print(pathlib.Path(ssl.__file__).with_name("codex-rejected-cas.pem"))'
if (Test-Path -LiteralPath $rejected) {
    $extra += @('--add-data', "${rejected};.")
}
& $builder -m PyInstaller --noconfirm --onefile --windowed --noupx --python-option utf8 --name $Name --collect-submodules reportlab.graphics.barcode @extra --icon "$work\LightLink.ico" --specpath $work --workpath "$work\build" --distpath "$PWD\dist" --log-level WARN "$PWD\windows_host.py"
if ($LASTEXITCODE) { throw "PyInstaller failed" }
Get-Item "dist\$Name.exe" | Select-Object FullName,Length
