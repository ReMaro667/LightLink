# PowerShell 7. Launch one temporary, authenticated loopback server, never the desktop process.
param([switch]$Chat)
$ErrorActionPreference = 'Stop'
$utf8 = [Text.Encoding]::UTF8
$seq = 0
$clients = @{}
$events = @{A=@{}; B=@{}}
$timeout = [Threading.CancellationTokenSource]::new(120000)
$ct = $timeout.Token

function Send-ProbeFrame($client, $obj) {
    $bytes = $utf8.GetBytes(($obj | ConvertTo-Json -Compress -Depth 15))
    $clients[$client].SendAsync([ArraySegment[byte]]::new($bytes),'Text',$true,$ct).GetAwaiter().GetResult() | Out-Null
}

function Receive-ProbeFrame($client) {
    $buffer = [byte[]]::new(65536)
    $data = [IO.MemoryStream]::new()
    do {
        $part = $clients[$client].ReceiveAsync([ArraySegment[byte]]::new($buffer),$ct).GetAwaiter().GetResult()
        if ($part.MessageType -eq 'Close') { throw 'Disconnected' }
        $data.Write($buffer,0,$part.Count)
    } until ($part.EndOfMessage)
    $msg = $utf8.GetString($data.ToArray()) | ConvertFrom-Json -AsHashtable -Depth 100
    $data.Dispose()
    if ($msg.method -eq 'turn/completed') {
        $events[$client][$msg.params.turn.id] = $msg.params.turn.status
    }
    if ($msg.method -and $msg.Contains('id')) {
        Send-ProbeFrame $client @{id=$msg.id;error=@{code=-32601;message='Probe declines requests'}}
    }
    return $msg
}

function Invoke-ProbeRpc($client, $method, $parameters) {
    $script:seq++
    Send-ProbeFrame $client @{id=$seq;method=$method;params=$parameters}
    do { $msg = Receive-ProbeFrame $client } until (!$msg.method -and $msg.id -eq $seq)
    if ($msg.error) { throw "$method $($msg.error.message)" }
    return $msg.result
}

function Test-ProbeTurn($sender, $prompt, $observers=@('A','B')) {
    $turnId = (Invoke-ProbeRpc $sender 'turn/start' @{
        threadId=$tid;input=@(@{type='text';text=$prompt})
    }).turn.id
    foreach ($side in $observers) {
        while (!$events[$side].ContainsKey($turnId)) { $null = Receive-ProbeFrame $side }
        if ($events[$side][$turnId] -ne 'completed') { throw "Turn failed on $side" }
    }
    "PASS $sender sent, $observers received turn/completed $turnId"
}

$endpoint = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback,0)
$endpoint.Start()
$port = $endpoint.LocalEndpoint.Port
$endpoint.Stop()
$url = "ws://127.0.0.1:$port"
$secret = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
$digest = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($utf8.GetBytes($secret))).ToLowerInvariant()
$start = [Diagnostics.ProcessStartInfo]::new((Get-Command codex.exe).Source)
$start.UseShellExecute = $false
$start.CreateNoWindow = $true
$start.Arguments = "app-server --listen $url --ws-auth capability-token --ws-token-sha256 $digest"
foreach ($key in @($start.Environment.Keys)) {
    if ($key -like 'CODEX_*' -and $key -ne 'CODEX_HOME') { $null=$start.Environment.Remove($key) }
}
$server = [Diagnostics.Process]::Start($start)
try {
    foreach ($side in 'A','B') {
        for ($i=0; $i -lt 30; $i++) {
            if ($server.HasExited) { throw 'Temporary app server exited' }
            $socket = [Net.WebSockets.ClientWebSocket]::new()
            $socket.Options.Proxy = $null
            $socket.Options.SetRequestHeader('Authorization',"Bearer $secret")
            try { $socket.ConnectAsync($url,$ct).GetAwaiter().GetResult() | Out-Null; break }
            catch {
                $socket.Dispose()
                if ($i -eq 29 -or $_.Exception.ToString() -match '401|403') { throw }
                Start-Sleep -Milliseconds 200
            }
        }
        $clients[$side]=$socket
        $null = Invoke-ProbeRpc $side 'initialize' @{clientInfo=@{name="sync_probe_$side";version='0.1'}}
        Send-ProbeFrame $side @{method='initialized'}
    }
    $tid = (Invoke-ProbeRpc A 'thread/start' @{cwd=$PWD.Path;approvalPolicy='never';sandbox='read-only'}).thread.id
    if ($tid -notin (Invoke-ProbeRpc B 'thread/loaded/list' @{}).data) { throw 'Not loaded' }
    "PASS PID $($server.Id), B sees A's loaded thread $tid"
    if (!$Chat) { return }
    $tag = "SHARED-$([guid]::NewGuid().ToString('N').Substring(0,8))"
    Test-ProbeTurn A "Do not use tools. Reply only with $tag" 'A'
    $resumed = Invoke-ProbeRpc B 'thread/resume' @{threadId=$tid}
    if ($resumed.thread.id -ne $tid) { throw 'Unexpected thread' }
    'PASS B joined without closing A'
    if ($Chat) {
        Test-ProbeTurn B 'Do not use tools. Repeat your last response followed by /B.'
        foreach ($side in 'A','B') {
            $t = (Invoke-ProbeRpc $side 'thread/read' @{threadId=$tid;includeTurns=$true}).thread
            $answers = @($t.turns.items | Where-Object type -eq 'agentMessage')
            if ($answers[-1].text.Trim() -ne "$tag/B") { throw "Unexpected answer on $side" }
        }
        "PASS shared history $tag/B"
    }
} finally {
    foreach ($socket in $clients.Values) { $socket.Dispose() }
    if (!$server.HasExited) { $server.Kill(); $server.WaitForExit() }
    $timeout.Dispose()
}
