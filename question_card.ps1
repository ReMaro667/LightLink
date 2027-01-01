# One desktop answer, invoked without elevation. Never type, change focus, switch
# windows, or invoke controls outside an exact, visible Codex question card.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$env:PSModulePath = "$PSHOME\Modules"
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$u = [System.Windows.Automation.AutomationElement]
$c = [System.Windows.Automation.ControlType]
$scope = [System.Windows.Automation.TreeScope]::Descendants
$walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
$data = [Console]::In.ReadToEnd() | ConvertFrom-Json

function Find-Control($root,$type) {
    $condition = [System.Windows.Automation.PropertyCondition]::new($u::ControlTypeProperty,$type)
    $root.FindAll($scope,$condition)
}
function Normalize-Label([string]$label) {
    ($label -replace '\s+',' ').Trim()
}
function Get-CodexWindow {
    $found = @(Get-Process -Name ChatGPT,Codex -ErrorAction SilentlyContinue | Where-Object {
        $_.MainWindowHandle -ne 0 -and $_.Path -match '\\WindowsApps\\OpenAI\.Codex_[^\\]+__2p2nqsd0c76g0\\app\\(ChatGPT|Codex)\.exe$'
    })
    if ($found.Count -ne 1) { return }
    $root = $u::FromHandle($found[0].MainWindowHandle)
    if ($root.Current.ProcessId -eq $found[0].Id -and !$root.Current.IsOffscreen) { $root }
}
function Get-Card($root,$question,$last) {
    if ($root.Current.IsOffscreen) { return }
    $docs = @(Find-Control $root $c::Document)
    if ($docs.Count -ne 1) { return }
    $doc = $docs[0]
    $anchors = @(Find-Control $doc $c::Text | Where-Object {
        (Normalize-Label $_.Current.Name) -ceq (Normalize-Label $data.anchor)
    })
    if ($anchors.Count -ne 1) { return }
    $radios = @(Find-Control $doc $c::RadioButton | Where-Object { !$_.Current.IsOffscreen })
    if (!$radios.Count -or $radios.Count -ne $question.options.Count) { return }
    $group = $walker.GetParent($radios[0])
    $card = $walker.GetParent($group)
    if ($card.Current.ControlType -ne $c::Group -or $card.Current.IsOffscreen) { return }
    $titles = @(Find-Control $card $c::Text | Where-Object {
        !$_.Current.IsOffscreen -and (Normalize-Label $_.Current.Name) -ceq (Normalize-Label $question.title)
    })
    if ($titles.Count -ne 1) { return }
    $items = @(Find-Control $card $c::RadioButton)
    if ($items.Count -ne $radios.Count) { return }
    for ($i=0;$i -lt $items.Count;$i++) {
        $r = $items[$i]
        if (!$r.Current.IsEnabled -or $r.Current.IsOffscreen -or
            $r.Current.Name -cne $question.options[$i]) { return }
    }
    $names = if ($last) { @('发送','提交','Send','Submit') } else { @('下一步','下一题','Next') }
    $buttons = @(Find-Control $card $c::Button | Where-Object {
        !$_.Current.IsOffscreen -and $_.Current.Name -cin $names
    })
    if ($buttons.Count -ne 1) { return }
    $edit = @(Find-Control $card $c::Edit)
    if ($edit.Count -gt 1) { return }
    if ($edit.Count -eq 1) {
        $value = $edit[0].GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).Current.Value
        if ($value.Trim().Length) { return }
    }
    @{items=$items; button=$buttons[0]}
}
function Get-Selected($card) {
    for ($j=0;$j -lt $card.items.Count;$j++) {
        if ($card.items[$j].GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Current.IsSelected) {
            $j
        }
    }
}
function Invoke-CardAnswer {
    $root = Get-CodexWindow
    if (!$root) { return 'mismatch' }
    # Chromium builds its accessibility tree lazily.
    $null = Find-Control $root $c::Document
    $count = $data.questions.Count
    if (!$count -or $data.choices.Count -ne $count) { return 'mismatch' }
    $changed = $false
    for ($n=0;$n -lt $count;$n++) {
        $q = $data.questions[$n]
        $last = $n -eq ($count-1)
        $index = [int]$data.choices[$n]
        if ($index -lt 0 -or $index -ge $q.options.Count) { return 'mismatch' }
        $card = $null
        for ($retry=0;$retry -lt 12 -and !$card;$retry++) {
            Start-Sleep -Milliseconds 220
            $card = Get-Card $root $q $last
        }
        if (!$card) {
            if ($changed) { return 'unknown' }
            return 'mismatch'
        }
        $selected = @(Get-Selected $card)
        if ($selected.Count -and ($selected.Count -ne 1 -or $selected[0] -ne $index)) { return 'conflict' }
        if (!$selected.Count) {
            $changed = $true
            $card.items[$index].GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Select()
            Start-Sleep -Milliseconds 220
        }
        # Re-read the live controls, including the selected value, before submitting.
        $card = Get-Card $root $q $last
        if (!$card -or !$card.button.Current.IsEnabled) { return 'unknown' }
        $selected = @(Get-Selected $card)
        if ($selected.Count -ne 1 -or $selected[0] -ne $index) { return 'unknown' }
        $changed = $true
        $card.button.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
    }
    return 'sent'
}
Invoke-CardAnswer
