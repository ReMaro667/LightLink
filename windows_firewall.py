"""Inspect the listener's Windows firewall profile. Only an explicit click may request UAC."""
import base64
import ctypes
from dataclasses import dataclass
import ipaddress
import json
import logging
from pathlib import Path
import subprocess
import sys


log = logging.getLogger("lightlink")


@dataclass(frozen=True)
class Check:
    state: str
    interface: str = ""
    index: int = 0


# Use the Windows modules, not scripts or profiles from the portable directory.
_INIT = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$env:PSModulePath = "$PSHOME\Modules"
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
"""
_NETWORK = r"""
$nic = Get-NetIPAddress -AddressFamily IPv4 -IPAddress $ip
if (@($nic).Count -ne 1) { throw 'Ambiguous interface' }
$network = Get-NetConnectionProfile -InterfaceIndex $nic.InterfaceIndex
if (@($network).Count -ne 1) { throw 'Unknown profile' }
$category = [string]$network.NetworkCategory
if ($category -eq 'DomainAuthenticated') { $category = 'Domain' }
if ($category -notin 'Private','Public','Domain') { throw 'Unknown profile' }
$profile = Get-NetFirewallProfile -PolicyStore ActiveStore -Name $category
$adapter = Get-NetAdapter -IncludeHidden -InterfaceIndex $nic.InterfaceIndex
$medium = switch ($adapter.InterfaceType) { 71 {'Wireless'} 6 {'Wired'} default {'Other'} }
"""
_QUERY = r"""
$rules = @(Get-NetFirewallApplicationFilter -PolicyStore ActiveStore |
    Where-Object Program -eq $exe | Get-NetFirewallRule |
    Where-Object { $_.Enabled -eq 'True' -and $_.Direction -eq 'Inbound' } |
    ForEach-Object {
        $ports = $_ | Get-NetFirewallPortFilter
        $addr = $_ | Get-NetFirewallAddressFilter
        @{
            action = [string]$_.Action
            profiles = [string]$_.Profile
            protocol = [string]$ports.Protocol
            ports = @($ports.LocalPort)
            sourcePorts = @($ports.RemotePort)
            local = @($addr.LocalAddress)
            remote = @($addr.RemoteAddress)
            aliases = @(($_ | Get-NetFirewallInterfaceFilter).InterfaceAlias)
            types = [string]($_ | Get-NetFirewallInterfaceTypeFilter).InterfaceType
            service = [string]($_ | Get-NetFirewallServiceFilter).Service
        }
    })
@{
    alias = $nic.InterfaceAlias
    index = $nic.InterfaceIndex
    prefix = $nic.PrefixLength
    medium = $medium
    profile = $category
    disabled = ($profile.Enabled -eq 'False' -or $nic.InterfaceAlias -in $profile.DisabledInterfaceAliases)
    defaultAllow = ($profile.DefaultInboundAction -eq 'Allow')
    denyInbound = ($profile.AllowInboundRules -eq 'False')
    denyLocal = ($profile.AllowLocalFirewallRules -eq 'False')
    rules = $rules
} | ConvertTo-Json -Depth 5 -Compress
"""

# Executed by system PowerShell after UAC. Revalidate the process and network here,
# including when the user changes Wi-Fi or the original EXE exits during the prompt.
_ADD = r"""
if ($category -ne 'Private' -or $nic.InterfaceIndex -ne $expectedIndex -or
    $nic.InterfaceAlias -ne $expectedAlias -or $medium -notin 'Wireless','Wired' -or
    $profile.Enabled -eq 'False' -or $profile.AllowInboundRules -eq 'False' -or
    $profile.AllowLocalFirewallRules -eq 'False' -or
    (Get-Process -Id $appId).Path -ne $exe) { throw 'Context changed' }
$alias = [Management.Automation.WildcardPattern]::Escape($nic.InterfaceAlias)
$id = 'LightLink-Private-' + (Get-FileHash -InputStream (
    [IO.MemoryStream]::new([Text.Encoding]::UTF8.GetBytes($exe.ToLowerInvariant() + '|' + $alias))
) -Algorithm SHA256).Hash
New-NetFirewallRule -Name $id -DisplayName 'LightLink (Private LAN TCP)' -Direction Inbound -Action Allow -Enabled True -Program $exe -Profile Private -InterfaceAlias $alias -InterfaceType $medium -RemoteAddress LocalSubnet -Protocol TCP -EdgeTraversalPolicy Block -ErrorAction Stop | Out-Null
"""


def _literal(value):
    # Paths and adapter names are data even if they contain quotes or PowerShell syntax.
    encoded = base64.b64encode(value.encode("utf-8")).decode("ascii")
    return "[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('" + encoded + "'))"


def _encode(script):
    return base64.b64encode(script.encode("utf-16le")).decode("ascii")


def _run(script, timeout=15):
    system = ctypes.create_unicode_buffer(32768)
    if not ctypes.windll.kernel32.GetSystemDirectoryW(system, len(system)):
        raise ctypes.WinError()
    ps = Path(system.value) / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    result = subprocess.run([str(ps), "-NoProfile", "-NonInteractive", "-EncodedCommand",
                             _encode(_INIT + script)], cwd=ps.parent, capture_output=True,
                            creationflags=subprocess.CREATE_NO_WINDOW, timeout=timeout, check=True)
    return result.stdout.decode("utf-8-sig").strip()


def _port_matches(entries, port):
    for entry in entries:
        lo, _, hi = str(entry).partition("-")
        if lo == "Any" or (lo.isdecimal() and int(lo) <= port <= int(hi or lo)):
            return True
    return False


def _covers(entries, target):
    for entry in entries:
        if entry == "Any" or entry in ("LocalSubnet", "LocalSubnet4"):
            return True
        try:
            network = ipaddress.ip_network(entry, strict=False)
            if network.version == 4 and target.subnet_of(network):
                return True
        except ValueError:
            continue
    return False


def classify(data, ip, port):
    alias, index = data["alias"], data["index"]
    def result(state):
        return Check(state, alias, index)
    if data["disabled"]:
        return result("disabled")
    if data["denyInbound"]:
        return result("policy")
    address = ipaddress.ip_network(ip)
    subnet = ipaddress.ip_network(f"{ip}/{data['prefix']}", strict=False)
    allowed = data["defaultAllow"]
    restricted = False
    for rule in data["rules"]:
        profiles = rule["profiles"].split(", ")
        types = rule["types"].split(", ")
        if (("Any" not in profiles and data["profile"] not in profiles)
                or ("Any" not in types and data["medium"] not in types)
                or ("Any" not in rule["aliases"] and alias not in rule["aliases"])
                or rule["protocol"] not in ("Any", "TCP", "6")
                or not _port_matches(rule["ports"], port)
                or rule["service"] not in ("Any", "")):
            continue
        if rule["action"] == "Block":
            return result("blocked")
        if (rule["action"] == "Allow" and "Any" in rule["sourcePorts"]
                and _covers(rule["local"], address) and _covers(rule["remote"], subnet)):
            allowed = True
        else:
            restricted = True
    if allowed:
        return result("allowed")
    if data["profile"] == "Public":
        return result("public")
    if data["profile"] != "Private" or data["denyLocal"]:
        return result("policy")
    if restricted or data["medium"] not in ("Wired", "Wireless"):
        return result("custom")
    return result("missing")


def _context(ip):
    return f"$ip = '{ipaddress.IPv4Address(ip)}'\n$exe = {_literal(sys.executable)}\n" + _NETWORK


def inspect(ip, port):
    return classify(json.loads(_run(_context(ip) + _QUERY)), ip, port)


def _request(ip, check):
    import os
    script = (_INIT + _context(ip) + f"$expectedIndex = {int(check.index)}\n"
              f"$expectedAlias = {_literal(check.interface)}\n$appId = {os.getpid()}\n" + _ADD)
    # Only the short-lived rule writer runs as administrator. No script files on disk.
    return _run(r"""
try {
    $p = Start-Process -FilePath "$PSHOME\powershell.exe" -Verb RunAs -WindowStyle Hidden -Wait -PassThru -ArgumentList '-NoProfile -NonInteractive -EncodedCommand """ + _encode(script) + r"""'
    if ($p.ExitCode -eq 0) { 'ok' } else { 'failed' }
} catch {
    $e = $_.Exception
    while ($e) {
        if ($e.NativeErrorCode -eq 1223) { 'cancelled'; exit }
        $e = $e.InnerException
    }
    'failed'
}
""", timeout=120)


def check(ip, port, consent=None):
    try:
        current = inspect(ip, port)
        if (current.state != "missing" or current != consent
                or not getattr(sys, "frozen", False)):
            return current
        outcome = _request(ip, current)
        verified = inspect(ip, port)
        if verified != current:
            return verified
        return Check("cancelled" if outcome == "cancelled" else "failed",
                     current.interface, current.index)
    except Exception as exc:
        log.warning("Windows 防火墙检查未完成 · %s", type(exc).__name__)
        return Check("unknown")
