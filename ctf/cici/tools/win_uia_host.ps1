param([switch]$Persistent)
# Persistent Windows UIA host for Cici Computer Use.
# JSON-lines protocol on stdin/stdout; pure ASCII, PowerShell 5.1 compatible.
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
try { [Console]::InputEncoding = New-Object System.Text.UTF8Encoding($false) } catch { }
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, System.Windows.Forms, System.Drawing
Add-Type @"
using System;
using System.Runtime.InteropServices;
using System.Text;
public class W32 {
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc p, IntPtr l);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetClassName(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);
  [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
  [DllImport("user32.dll")] public static extern void mouse_event(uint f, uint dx, uint dy, uint d, int e);
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  public struct RECT { public int L, T, R, B; }
}
"@

$script:PatDefs = @(
  @('Invoke', [System.Windows.Automation.InvokePattern]::Pattern),
  @('Toggle', [System.Windows.Automation.TogglePattern]::Pattern),
  @('SelectionItem', [System.Windows.Automation.SelectionItemPattern]::Pattern),
  @('ExpandCollapse', [System.Windows.Automation.ExpandCollapsePattern]::Pattern),
  @('Value', [System.Windows.Automation.ValuePattern]::Pattern),
  @('ScrollItem', [System.Windows.Automation.ScrollItemPattern]::Pattern)
)
$script:LayoutTypes = @('Pane', 'Group', 'Custom', 'Document')
$script:DlgClasses = @('#32770', 'KFileDialog', 'Qt5QWindowIcon')

function Reply($obj) {
  $s = ''
  try {
    $s = ConvertTo-Json -InputObject $obj -Depth 32 -Compress
  } catch {
    $s = '{"ok":false,"error":"WCU_E_JSON: serialize failed"}'
  }
  if (-not $s) { $s = 'null' }
  [Console]::Out.WriteLine($s)
  [Console]::Out.Flush()
}

function Get-FgTitle {
  try {
    $h = [W32]::GetForegroundWindow()
    if ($h -eq [IntPtr]::Zero) { return '' }
    $sb = New-Object System.Text.StringBuilder 512
    [void][W32]::GetWindowText($h, $sb, 512)
    return $sb.ToString()
  } catch { return '' }
}

function Get-Windows {
  $script:winList = New-Object System.Collections.ArrayList
  $cb = [W32+EnumProc]{
    param($h, $l)
    try {
      if ($script:winList.Count -ge 40) { return $true }
      if (-not [W32]::IsWindowVisible($h)) { return $true }
      $sb = New-Object System.Text.StringBuilder 512
      [void][W32]::GetWindowText($h, $sb, 512)
      $title = $sb.ToString()
      if (-not $title) { return $true }
      $sb2 = New-Object System.Text.StringBuilder 256
      [void][W32]::GetClassName($h, $sb2, 256)
      $r = New-Object W32+RECT
      [void][W32]::GetWindowRect($h, [ref]$r)
      $procId = [uint32]0
      [void][W32]::GetWindowThreadProcessId($h, [ref]$procId)
      [void]$script:winList.Add(@{
        hwnd = $h.ToInt64(); title = $title; cls = $sb2.ToString(); pid = [int]$procId
        x = $r.L; y = $r.T; w = ($r.R - $r.L); h = ($r.B - $r.T)
      })
    } catch { }
    return $true
  }
  try { [void][W32]::EnumWindows($cb, [IntPtr]::Zero) } catch { }
  return @($script:winList.ToArray())
}

function Focus-Window([long]$h) {
  try {
    $p = [IntPtr]$h
    [void][W32]::ShowWindow($p, 9)
    $ok = [W32]::SetForegroundWindow($p)
    Start-Sleep -Milliseconds 60
    return [bool]$ok
  } catch { return $false }
}

function Get-PatternNames($el, [bool]$useCache) {
  $out = New-Object System.Collections.ArrayList
  foreach ($p in $script:PatDefs) {
    $obj = $null
    $ok = $false
    try {
      if ($useCache) { $ok = $el.TryGetCachedPattern($p[1], [ref]$obj) }
      else { $ok = $el.TryGetCurrentPattern($p[1], [ref]$obj) }
    } catch {
      try { $ok = $el.TryGetCurrentPattern($p[1], [ref]$obj) } catch { $ok = $false }
    }
    if ($ok) { [void]$out.Add($p[0]) }
  }
  return @($out.ToArray())
}

function Get-ElInfo($el, [bool]$useCache = $true) {
  $name = ''; $typeName = ''; $aid = ''; $enabled = $true
  $rect = $null; $pw = $false; $pats = @()
  $done = $false
  if ($useCache) {
    try {
      $c = $el.Cached
      $name = [string]$c.Name
      $ct = $c.ControlType
      if ($ct) { $typeName = ([string]$ct.ProgrammaticName) -replace '^ControlType\.', '' }
      $aid = [string]$c.AutomationId
      $enabled = [bool]$c.IsEnabled
      try {
        $r = $c.BoundingRectangle
        if (-not $r.IsEmpty -and -not [double]::IsInfinity($r.X) -and -not [double]::IsNaN($r.X)) {
          $w = [int]$r.Width; $h = [int]$r.Height
          if ($w -gt 0 -and $h -gt 0) { $rect = @([int]$r.X, [int]$r.Y, $w, $h) }
        }
      } catch { }
      try { $pw = [bool]$c.IsPassword } catch { }
      $pats = Get-PatternNames $el $true
      $done = ($typeName -ne '' -or $name -ne '' -or $aid -ne '' -or $null -ne $rect)
    } catch { $done = $false }
  }
  if (-not $done) {
    try {
      $c = $el.Current
      try { $name = [string]$c.Name } catch { }
      try {
        $ct = $c.ControlType
        if ($ct) { $typeName = ([string]$ct.ProgrammaticName) -replace '^ControlType\.', '' }
      } catch { }
      try { $aid = [string]$c.AutomationId } catch { }
      try { $enabled = [bool]$c.IsEnabled } catch { }
      try {
        $r = $c.BoundingRectangle
        if (-not $r.IsEmpty -and -not [double]::IsInfinity($r.X) -and -not [double]::IsNaN($r.X)) {
          $w = [int]$r.Width; $h = [int]$r.Height
          if ($w -gt 0 -and $h -gt 0) { $rect = @([int]$r.X, [int]$r.Y, $w, $h) }
        }
      } catch { }
      try { $pw = [bool]$c.IsPassword } catch { }
      $pats = Get-PatternNames $el $false
    } catch { }
  }
  return @{
    type = $typeName; name = $name; id = $aid; enabled = $enabled
    rect = $rect; patterns = @($pats); password = $pw
  }
}

function Test-LayoutPanel($info) {
  if (-not $info) { return $false }
  if ($info.name) { return $false }
  return ($script:LayoutTypes -contains $info.type)
}

function Test-SameInfo($a, $b) {
  if ($a.type -ne $b.type) { return $false }
  if ($a.name -ne $b.name) { return $false }
  if (($a.patterns -join ',') -ne ($b.patterns -join ',')) { return $false }
  if ($null -eq $a.rect -and $null -eq $b.rect) { return $true }
  if ($null -eq $a.rect -or $null -eq $b.rect) { return $false }
  if ([math]::Abs([int]$a.rect[2] - [int]$b.rect[2]) -gt 2) { return $false }
  if ([math]::Abs([int]$a.rect[3] - [int]$b.rect[3]) -gt 2) { return $false }
  return $true
}

function New-TreeCache {
  $cr = New-Object System.Windows.Automation.CacheRequest
  $A = [System.Windows.Automation.AutomationElement]
  $cr.Add($A::NameProperty)
  $cr.Add($A::ControlTypeProperty)
  $cr.Add($A::AutomationIdProperty)
  $cr.Add($A::IsEnabledProperty)
  $cr.Add($A::BoundingRectangleProperty)
  $cr.Add($A::IsPasswordProperty)
  $cr.Add([System.Windows.Automation.InvokePattern]::Pattern)
  $cr.Add([System.Windows.Automation.TogglePattern]::Pattern)
  $cr.Add([System.Windows.Automation.SelectionItemPattern]::Pattern)
  $cr.Add([System.Windows.Automation.ExpandCollapsePattern]::Pattern)
  $cr.Add([System.Windows.Automation.ValuePattern]::Pattern)
  $cr.Add([System.Windows.Automation.ScrollItemPattern]::Pattern)
  $cr.TreeScope = [System.Windows.Automation.TreeScope]::Element
  return $cr
}

function New-Node($info) {
  $node = @{
    type = $info.type; name = $info.name; id = $info.id
    enabled = [bool]$info.enabled; rect = $info.rect
    patterns = @($info.patterns)
  }
  if ($info.password) { $node['password'] = $true }
  if ($null -eq $node.rect) { $node.Remove('rect') }
  return $node
}

function Get-RawSiblings($parent) {
  $raw = New-Object System.Collections.ArrayList
  $kids = $null
  try {
    $kids = $parent.FindAll([System.Windows.Automation.TreeScope]::Children,
                            [System.Windows.Automation.Condition]::TrueCondition)
  } catch { $kids = $null }
  if ($null -eq $kids) { return @() }
  foreach ($child in $kids) {
    $info = $null
    try { $info = Get-ElInfo $child $true } catch { $info = $null }
    if ($null -ne $info) {
      if (Test-LayoutPanel $info) {
        foreach ($g in @(Get-RawSiblings $child)) { [void]$raw.Add($g) }
      } else {
        [void]$raw.Add(@{ el = $child; info = $info })
      }
    }
  }
  return @($raw.ToArray())
}

function Walk-Children($parent, [int]$depth) {
  $res = New-Object System.Collections.ArrayList
  if ($script:treeDone) { return @() }
  if ($depth -gt $script:treeDepthMax) {
    $script:treeTrunc = $true
    if (-not $script:treeReason) { $script:treeReason = 'depth' }
    return @()
  }
  $raw = @(Get-RawSiblings $parent)
  $i = 0
  while ($i -lt $raw.Count) {
    if ($script:treeDone) { break }
    if ($script:treeStopwatch.ElapsedMilliseconds -gt $script:treeBudget) {
      $script:treeTrunc = $true
      if (-not $script:treeReason) { $script:treeReason = 'time' }
      $script:treeDone = $true
      break
    }
    if ($script:treeCount -ge $script:treeMax) {
      $script:treeTrunc = $true
      if (-not $script:treeReason) { $script:treeReason = 'nodes' }
      $script:treeDone = $true
      break
    }
    $cur = $raw[$i]
    $j = $i + 1
    while ($j -lt $raw.Count -and (Test-SameInfo $cur.info $raw[$j].info)) { $j++ }
    $n = $j - $i
    $script:treeCount = $script:treeCount + 1
    $node = New-Node $cur.info
    if ($n -ge 3) { $node['repeat'] = $n }
    if ($depth -lt $script:treeDepthMax -and -not $script:treeDone) {
      $node['children'] = @(Walk-Children $cur.el ($depth + 1))
    } else {
      $node['children'] = @()
    }
    [void]$res.Add($node)
    $i = $j
  }
  return @($res.ToArray())
}

function Test-NodeMatch($node, $lq) {
  $nm = ([string]$node.name).ToLower()
  $id = ([string]$node.id).ToLower()
  $tp = ([string]$node.type).ToLower()
  if ($nm.Contains($lq)) { return $true }
  if ($id -and $id.Contains($lq)) { return $true }
  if ($tp.Contains($lq)) { return $true }
  return $false
}

function Select-Focus($node, $lq) {
  $self = Test-NodeMatch $node $lq
  $kids = New-Object System.Collections.ArrayList
  $any = $false
  foreach ($c in @($node['children'])) {
    $r = Select-Focus $c $lq
    if ($null -ne $r) {
      [void]$kids.Add($r)
      $any = $true
    }
  }
  if ($self -or $any) {
    $node['children'] = @($kids.ToArray())
    return $node
  }
  return $null
}

function Get-NativeDialog([long]$h) {
  $sb = New-Object System.Text.StringBuilder 256
  try { [void][W32]::GetClassName([IntPtr]$h, $sb, 256) } catch { }
  $cls = $sb.ToString()
  if (-not $cls) { return $null }
  $low = $cls.ToLower()
  $hit = $false
  foreach ($d in $script:DlgClasses) {
    $dl = $d.ToLower()
    if ($low -eq $dl -or $low.StartsWith($dl)) { $hit = $true; break }
  }
  if (-not $hit) { return $null }
  $sb2 = New-Object System.Text.StringBuilder 512
  $t = ''
  try { [void][W32]::GetWindowText([IntPtr]$h, $sb2, 512); $t = $sb2.ToString() } catch { }
  if (-not $t) { $t = $cls }
  return $t
}

function Get-Tree([long]$h, $a) {
  $max = 120
  $dep = 8
  $q = $null
  if ($null -ne $a) {
    if ($null -ne $a.max) { $max = [int]$a.max }
    if ($null -ne $a.depth) { $dep = [int]$a.depth }
    if ($null -ne $a.q) { $q = [string]$a.q }
  }
  if ($max -lt 1) { $max = 1 }
  if ($dep -lt 0) { $dep = 0 }
  $script:treeMax = $max
  $script:treeDepthMax = $dep
  $script:treeCount = 0
  $script:treeTrunc = $false
  $script:treeReason = ''
  $script:treeDone = $false
  $script:treeBudget = 2500
  $script:treeStopwatch = [System.Diagnostics.Stopwatch]::StartNew()
  $root = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]$h)
  if ($null -eq $root) { throw "WCU_E_NOWIN: invalid hwnd $h" }
  $walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
  $info = Get-ElInfo $root $false
  $script:treeCount = 1
  $rootNode = New-Node $info
  $rootNode['children'] = @()
  $cr = New-TreeCache
  $cr.Push()
  try {
    if ($dep -ge 1 -and -not ($max -le 1)) {
      $rootNode['children'] = @(Walk-Children $root 1)
    } elseif ($max -le 1 -and $dep -ge 1) {
      $script:treeTrunc = $true
      $script:treeReason = 'nodes'
    }
  } finally {
    try { $cr.Pop() } catch { }
  }
  if ($q) {
    $lq = $q.ToLower()
    $kept = Select-Focus $rootNode $lq
    if ($null -eq $kept) {
      $rootNode['children'] = @()
      $kept = $rootNode
    }
    $rootNode = $kept
  }
  $res = @{
    nodes = @($rootNode)
    truncated = [bool]$script:treeTrunc
    reason = [string]$script:treeReason
    max = $max
    elapsedMs = [int]$script:treeStopwatch.ElapsedMilliseconds
  }
  $dlg = Get-NativeDialog $h
  if ($dlg) { $res['nativeDialog'] = $dlg }
  return $res
}

function Describe-Target($a) {
  if ($null -eq $a) { return '(empty)' }
  $parts = @()
  if ($null -ne $a.name) { $parts += ('name="' + [string]$a.name + '"') }
  if ($null -ne $a.contains) { $parts += ('contains="' + [string]$a.contains + '"') }
  if ($null -ne $a.type) { $parts += ('type=' + [string]$a.type) }
  if ($null -ne $a.nth) { $parts += ('nth=' + [string]$a.nth) }
  if ($parts.Count -eq 0) { return '(no name/contains/type)' }
  return ($parts -join ' ')
}

function Find-El([long]$h, $a) {
  $root = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]$h)
  if ($null -eq $root) { return @{ ok = $false; error = "WCU_E_NOWIN: invalid hwnd $h" } }
  $wantName = $null; $wantContains = $null; $wantType = $null; $nth = 0
  if ($null -ne $a) {
    if ($null -ne $a.name) { $wantName = [string]$a.name }
    if ($null -ne $a.contains) { $wantContains = [string]$a.contains }
    if ($null -ne $a.type) { $wantType = [string]$a.type }
    if ($null -ne $a.nth) { $nth = [int]$a.nth }
  }
  if ($wantType) { $wantType = ($wantType -replace '^ControlType\.', '') }
  $hasFilter = ($null -ne $wantName -or $null -ne $wantContains -or ($null -ne $wantType -and $wantType -ne ''))
  $matches = New-Object System.Collections.ArrayList
  $cand = New-Object System.Collections.ArrayList
  $stack = New-Object System.Collections.Stack
  $walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
  $stack.Push($root)
  $visited = 0
  while ($stack.Count -gt 0 -and $visited -lt 3000 -and $matches.Count -lt 200) {
    $el = $stack.Pop()
    $visited = $visited + 1
    $info = $null
    try { $info = Get-ElInfo $el $false } catch { $info = $null }
    if ($null -ne $info) {
      if ($hasFilter) {
        $ok = $true
        if ($null -ne $wantName -and $info.name -ne $wantName) { $ok = $false }
        if ($ok -and $null -ne $wantContains) {
          if (-not (([string]$info.name).ToLower().Contains($wantContains.ToLower()))) { $ok = $false }
        }
        if ($ok -and $wantType -and $info.type.ToLower() -ne $wantType.ToLower()) { $ok = $false }
        if ($ok) { [void]$matches.Add(@{ el = $el; info = $info }) }
      }
      $nt = [string]$info.type
      if ($info.name -and $cand.Count -lt 20 -and (@('Button','Edit','MenuItem','CheckBox','ComboBox','ListItem','TabItem','Hyperlink') -contains $nt)) {
        [void]$cand.Add($nt + ' "' + [string]$info.name + '"')
      }
    }
    try {
      $kids = $el.FindAll([System.Windows.Automation.TreeScope]::Children,
                          [System.Windows.Automation.Condition]::TrueCondition)
      for ($i = $kids.Count - 1; $i -ge 0; $i--) { $stack.Push($kids[$i]) }
    } catch { }
  }
  if ($matches.Count -eq 0 -or -not $hasFilter) {
    $hint = ''
    if ($cand.Count -gt 0) { $hint = '; candidates: ' + (($cand.ToArray()) -join ', ') }
    return @{ ok = $false; error = ('WCU_E_NOTFOUND: element not found: ' + (Describe-Target $a) + $hint) }
  }
  if ($nth -lt 0) { $nth = 0 }
  if ($nth -ge $matches.Count) { $nth = $matches.Count - 1 }
  return @{ ok = $true; el = $matches[$nth].el; info = $matches[$nth].info; count = $matches.Count }
}

function Invoke-El([long]$h, $a) {
  $f = Find-El $h $a
  if (-not $f.ok) { return @{ ok = $false; error = $f.error } }
  $el = $f.el
  $how = $null
  $pat = $null
  $p = $null
  try {
    if ($el.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$p)) { $how = 'Invoke'; $pat = $p }
    elseif ($el.TryGetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern, [ref]$p)) { $how = 'Toggle'; $pat = $p }
    elseif ($el.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$p)) { $how = 'SelectionItem'; $pat = $p }
    elseif ($el.TryGetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern, [ref]$p)) { $how = 'ExpandCollapse'; $pat = $p }
  } catch { $how = $null }
  if ($null -eq $how) {
    return @{ ok = $false; error = ('WCU_E_NOPATTERN: element does not support Invoke/Toggle/SelectionItem/ExpandCollapse: ' + (Describe-Target $a)) }
  }
  try {
    if ($how -eq 'Invoke') { $pat.Invoke() }
    elseif ($how -eq 'Toggle') { $pat.Toggle() }
    elseif ($how -eq 'SelectionItem') { $pat.Select() }
    else {
      $st = [string]$pat.Current.ExpandCollapseState
      if ($st -eq 'Expanded') { $pat.Collapse() } else { $pat.Expand() }
    }
  } catch {
    return @{ ok = $false; error = ('WCU_E_ACTION: ' + $_.Exception.Message) }
  }
  return @{ ok = $true; how = $how; name = $f.info.name; type = $f.info.type }
}

function Set-Val([long]$h, $a) {
  $f = Find-El $h $a
  if (-not $f.ok) { return @{ ok = $false; error = $f.error } }
  $el = $f.el
  $text = ''
  if ($null -ne $a -and $null -ne $a.text) { $text = [string]$a.text }
  $p = $null
  try {
    if (-not $el.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$p)) {
      return @{ ok = $false; error = ('WCU_E_NOPATTERN: element does not support ValuePattern: ' + (Describe-Target $a)) }
    }
  } catch {
    return @{ ok = $false; error = ('WCU_E_NOPATTERN: ' + $_.Exception.Message) }
  }
  try { $p.SetValue($text) } catch {
    return @{ ok = $false; error = ('WCU_E_SETVAL: ' + $_.Exception.Message) }
  }
  if ([bool]$f.info.password) {
    return @{ ok = $true; verified = $false; preview = '(password)'; name = $f.info.name; type = $f.info.type }
  }
  $cur = ''
  try { $cur = [string]$p.Current.Value } catch { }
  $preview = $cur
  if ($preview.Length -gt 200) { $preview = $preview.Substring(0, 200) }
  return @{ ok = $true; verified = ($cur -eq $text); preview = $preview; name = $f.info.name; type = $f.info.type }
}

function Type-Text($a) {
  $text = ''
  if ($null -ne $a -and $null -ne $a.text) { $text = [string]$a.text }
  $old = $null
  $hadOld = $false
  try { $old = Get-Clipboard -Raw; $hadOld = $true } catch { $hadOld = $false }
  try {
    Set-Clipboard -Value $text
    Start-Sleep -Milliseconds 40
    [System.Windows.Forms.SendKeys]::SendWait('^v')
    Start-Sleep -Milliseconds 120
  } finally {
    try {
      if ($hadOld -and $null -ne $old) { Set-Clipboard -Value $old }
    } catch { }
  }
  return @{ ok = $true; how = 'paste'; length = $text.Length }
}

function Convert-Chord([string]$chord) {
  $parts = $chord.Split('+')
  $prefix = ''
  $key = $null
  foreach ($rawPart in $parts) {
    $p = $rawPart.Trim()
    if (-not $p) { continue }
    $low = $p.ToLower()
    if ($low -eq 'ctrl' -or $low -eq 'control') { $prefix += '^' }
    elseif ($low -eq 'alt') { $prefix += '%' }
    elseif ($low -eq 'shift') { $prefix += '+' }
    elseif ($low -eq 'enter' -or $low -eq 'return') { $key = '{ENTER}' }
    elseif ($low -eq 'tab') { $key = '{TAB}' }
    elseif ($low -eq 'esc' -or $low -eq 'escape') { $key = '{ESC}' }
    elseif ($low -eq 'space') { $key = ' ' }
    elseif ($low -eq 'backspace' -or $low -eq 'bs') { $key = '{BACKSPACE}' }
    elseif ($low -eq 'delete' -or $low -eq 'del') { $key = '{DELETE}' }
    elseif ($low -eq 'up') { $key = '{UP}' }
    elseif ($low -eq 'down') { $key = '{DOWN}' }
    elseif ($low -eq 'left') { $key = '{LEFT}' }
    elseif ($low -eq 'right') { $key = '{RIGHT}' }
    elseif ($low -eq 'home') { $key = '{HOME}' }
    elseif ($low -eq 'end') { $key = '{END}' }
    elseif ($low -eq 'pgup' -or $low -eq 'pageup') { $key = '{PGUP}' }
    elseif ($low -eq 'pgdn' -or $low -eq 'pagedown') { $key = '{PGDN}' }
    elseif ($low -match '^f([1-9]|1[0-2])$') { $key = '{' + $low.ToUpper() + '}' }
    else {
      if ($p.Length -eq 1) {
        $ch = $p
        if (@('^','%','+','~','(',')','{','}','[',']') -contains $ch) { $ch = '{' + $ch + '}' }
        $key = $ch
      } else {
        $key = $p
      }
    }
  }
  if ($null -eq $key) { $key = '' }
  return $prefix + $key
}

function Send-Keys([string]$keys) {
  if (-not $keys -or -not $keys.Trim()) {
    return @{ ok = $false; error = 'WCU_E_ARG: keys is empty' }
  }
  $chunks = $keys.Trim() -split '\s+'
  $out = @()
  foreach ($c in $chunks) { $out += (Convert-Chord $c) }
  $s = $out -join ''
  try { [System.Windows.Forms.SendKeys]::SendWait($s) } catch {
    return @{ ok = $false; error = ('WCU_E_KEYS: ' + $_.Exception.Message) }
  }
  return @{ ok = $true; keys = $keys; sent = $s }
}

function Clip($a) {
  $hasText = $false
  if ($null -ne $a) {
    $hasText = ($a.PSObject.Properties.Name -contains 'text') -and ($null -ne $a.text)
  }
  if ($hasText) {
    $t = [string]$a.text
    Set-Clipboard -Value $t
    return @{ ok = $true; set = $true; length = $t.Length }
  }
  $t = Get-Clipboard -Raw
  if ($null -eq $t) { $t = '' }
  $s = [string]$t
  return @{ ok = $true; text = $s; length = $s.Length }
}

function Click-At([int]$x, [int]$y, [string]$button) {
  [void][W32]::SetCursorPos($x, $y)
  Start-Sleep -Milliseconds 30
  $down = 2; $up = 4
  $btn = 'left'
  if ($button -and $button.ToLower() -eq 'right') { $down = 8; $up = 16; $btn = 'right' }
  [W32]::mouse_event([uint32]$down, 0, 0, 0, 0)
  Start-Sleep -Milliseconds 30
  [W32]::mouse_event([uint32]$up, 0, 0, 0, 0)
  return @{ ok = $true; x = $x; y = $y; button = $btn }
}

function Shot([string]$path, $hwnd) {
  if (-not $path) { return @{ ok = $false; error = 'WCU_E_ARG: path is empty' } }
  $sx = 0; $sy = 0; $sw = 0; $sh = 0
  $got = $false
  if ($null -ne $hwnd) {
    try {
      $r = New-Object W32+RECT
      if ([W32]::GetWindowRect([IntPtr]([long]$hwnd), [ref]$r)) {
        $sx = $r.L; $sy = $r.T; $sw = $r.R - $r.L; $sh = $r.B - $r.T
        if ($sw -gt 0 -and $sh -gt 0) { $got = $true }
      }
    } catch { }
  }
  if (-not $got) {
    $b = [System.Windows.Forms.SystemInformation]::VirtualScreen
    $sx = $b.Left; $sy = $b.Top; $sw = $b.Width; $sh = $b.Height
  }
  $dir = Split-Path -Parent $path
  if ($dir -and -not (Test-Path $dir)) {
    New-Item -ItemType Directory -Path $dir -Force | Out-Null
  }
  $bmp = New-Object System.Drawing.Bitmap $sw, $sh
  $g = [System.Drawing.Graphics]::FromImage($bmp)
  try {
    $g.CopyFromScreen($sx, $sy, 0, 0, (New-Object System.Drawing.Size $sw, $sh))
  } finally {
    $g.Dispose()
  }
  try {
    $bmp.Save($path, [System.Drawing.Imaging.ImageFormat]::Png)
  } finally {
    $bmp.Dispose()
  }
  return @{ ok = $true; path = $path; w = $sw; h = $sh; occludedPossible = $true }
}

function Handle($req) {
  $op = [string]$req.op
  $a = $req.args
  try {
    switch ($op) {
      'list'   { Reply @{ id = $req.id; ok = $true; result = @{ windows = @(Get-Windows) } } }
      'focus'  { Reply @{ id = $req.id; ok = $true; result = @{ ok = [bool](Focus-Window ([long]$a.hwnd)); fg = (Get-FgTitle) } } }
      'tree'   { Reply @{ id = $req.id; ok = $true; result = (Get-Tree ([long]$a.hwnd) $a) } }
      'invoke' { Reply @{ id = $req.id; ok = $true; result = (Invoke-El ([long]$a.hwnd) $a) } }
      'setval' { Reply @{ id = $req.id; ok = $true; result = (Set-Val ([long]$a.hwnd) $a) } }
      'type'   { Reply @{ id = $req.id; ok = $true; result = (Type-Text $a) } }
      'keys'   { Reply @{ id = $req.id; ok = $true; result = (Send-Keys ([string]$a.keys)) } }
      'clip'   { Reply @{ id = $req.id; ok = $true; result = (Clip $a) } }
      'click'  { Reply @{ id = $req.id; ok = $true; result = (Click-At ([int]$a.x) ([int]$a.y) ([string]$a.button)) } }
      'shot'   { Reply @{ id = $req.id; ok = $true; result = (Shot ([string]$a.path) $a.hwnd) } }
      default  { Reply @{ id = $req.id; ok = $false; error = "WCU_E_OP: unknown op $op" } }
    }
  } catch {
    Reply @{ id = $req.id; ok = $false; error = ('WCU_E_EX: ' + $_.Exception.Message) }
  }
}

[Console]::Out.WriteLine('{"type":"ready","protocol":1,"pid":' + $PID + '}')
[Console]::Out.Flush()
$first = [Console]::In.ReadLine()
if ($null -eq $first) { exit 0 }
if ($first.Trim()) {
  try { Handle ($first | ConvertFrom-Json) } catch {
    Reply @{ id = $null; ok = $false; error = ('WCU_E_JSON: ' + $_.Exception.Message) }
  }
}
while ($true) {
  $line = [Console]::In.ReadLine()
  if ($null -eq $line) { break }
  if (-not $line.Trim()) { continue }
  try { Handle ($line | ConvertFrom-Json) } catch {
    Reply @{ id = $null; ok = $false; error = ('WCU_E_JSON: ' + $_.Exception.Message) }
  }
}
