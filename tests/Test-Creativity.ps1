# Offline test of the exact worker function, without launching a generation.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$tokens = $null; $errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile((Join-Path $root 'Generate.ps1'),[ref]$tokens,[ref]$errors)
if ($errors.Count) { throw ($errors | Out-String) }
$fn = $ast.Find({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Get-CreativeDirection' },$false)
if (-not $fn) { throw 'Missing creative direction function.' }
. ([scriptblock]::Create($fn.Extent.Text))
$base = [IO.File]::ReadAllText((Join-Path $root 'Director.md'))
$date = [datetime]::new(2026,11,27)
function Assert-Creative($Condition,[string]$Message) { if (-not $Condition) { throw "FAIL: $Message" } }
$expected = @('delightfully unhinged','adult glamour','sense of place','genuinely known occasion','depart sharply')
$rolls = @(0,10,18,25,32)
for ($i=0;$i -lt $rolls.Count;$i++) {
    $p = Get-CreativeDirection -BaseText $base -LocalDate $date -CreativeRoll $rolls[$i] -PresenceRoll 99
    Assert-Creative ($p.StartsWith($base.TrimEnd()) -and $p.Contains('2026-11-27 (Friday)') -and $p.Contains('Creative nudge:') -and $p.Contains($expected[$i])) 'Base, date and creative branch'
}
$p = Get-CreativeDirection -BaseText $base -LocalDate $date -CreativeRoll 99 -PresenceRoll 99
Assert-Creative (-not $p.Contains('Creative nudge:') -and -not $p.Contains('Composition nudge:')) 'Unrestricted branch'
$p = Get-CreativeDirection -BaseText $base -LocalDate $date -CreativeRoll 0 -PresenceRoll 0
Assert-Creative ($p.Contains('Creative nudge:') -and $p.Contains('Composition nudge:') -and $p.Contains('discoverable part')) 'Independent composition and creative nudges'
$p = Get-CreativeDirection -BaseText $base -LocalDate $date -CreativeRoll 99 -PresenceRoll 20
Assert-Creative ($p.Contains('Composition nudge:') -and $p.Contains('meaningful visual weight')) 'Shared focus'
Assert-Creative ($base.Contains('All visible words and captions must be in English') -and $base.Contains('concept written in English')) 'English output instructions'
$p = Get-CreativeDirection -BaseText $base
Assert-Creative ($p.StartsWith($base.TrimEnd())) 'Default randomized invocation'
Write-Output 'Creative direction tests PASS (offline)'
