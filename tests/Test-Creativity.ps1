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
$expected = @('delightfully unhinged','sexuality and non-explicit adult sexual themes','sense of place','genuinely known occasion','depart sharply')
$rolls = @(0,10,18,25,32)
for ($i=0;$i -lt $rolls.Count;$i++) {
    $p = Get-CreativeDirection -BaseText $base -LocalDate $date -CreativeRoll $rolls[$i] -PresenceRoll 99 -SeasonRoll 99 -DetailRoll 99
    Assert-Creative ($p.StartsWith($base.TrimEnd()) -and $p.Contains('2026-11-27 (Friday)') -and $p.Contains('Creative nudge:') -and $p.Contains($expected[$i])) 'Base, date and creative branch'
}
$p = Get-CreativeDirection -BaseText $base -LocalDate $date -CreativeRoll 99 -PresenceRoll 99 -SeasonRoll 99 -DetailRoll 99
Assert-Creative (-not $p.Contains('Creative nudge:') -and -not $p.Contains('Composition nudge:')) 'Unrestricted branch'
$p = Get-CreativeDirection -BaseText $base -LocalDate $date -CreativeRoll 0 -PresenceRoll 0 -SeasonRoll 99 -DetailRoll 99
Assert-Creative ($p.Contains('Creative nudge:') -and $p.Contains('Composition nudge:') -and $p.Contains('discoverable part')) 'Independent composition and creative nudges'
$p = Get-CreativeDirection -BaseText $base -LocalDate $date -CreativeRoll 99 -PresenceRoll 20 -SeasonRoll 99 -DetailRoll 99
Assert-Creative ($p.Contains('Composition nudge:') -and $p.Contains('meaningful visual weight')) 'Shared focus'
Assert-Creative ($base.Contains('All visible words and captions must be in English') -and $base.Contains('concept written in English')) 'English output instructions'
Assert-Creative ($base.Contains('independently of the reference person') -and $base.Contains('entirely absent') -and $base.Contains('no requirement to include text')) 'Optional themes, independent characters and optional captions'
$p = Get-CreativeDirection -BaseText $base -LocalDate $date -CreativeRoll 10 -PresenceRoll 99 -SeasonRoll 99 -DetailRoll 99
Assert-Creative ($p.Contains('without involving the reference person') -and $p.Contains('Choose another direction freely')) 'Sexuality is optional and need not involve the reference person'
$p = Get-CreativeDirection -BaseText $base
Assert-Creative ($p.StartsWith($base.TrimEnd())) 'Default randomized invocation'
# Calendar relevance is smooth; no hard festive date gate.
$p = Get-CreativeDirection -BaseText $base -LocalDate ([datetime]::new(2026,12,25)) -CreativeRoll 10 -PresenceRoll 0 -SeasonRoll 44 -DetailRoll 24
Assert-Creative ($p.Contains('Creative nudge: sexuality') -and $p.Contains('Composition nudge:') -and $p.Contains('Seasonal nudge:') -and $p.Contains('Detail nudge:')) 'Independent overlays combine'
foreach ($case in @(@(12,25,44,$true),@(12,25,45,$false),@(12,15,35,$true),@(7,1,14,$true),@(7,1,15,$false))) {
    $p = Get-CreativeDirection -BaseText $base -LocalDate ([datetime]::new(2026,$case[0],$case[1])) -CreativeRoll 99 -PresenceRoll 99 -SeasonRoll $case[2] -DetailRoll 99
    Assert-Creative ($p.Contains('Seasonal nudge:') -eq $case[3]) 'Calendar baseline and smooth seasonal boost'
}
$r = Get-CreativeDirection -BaseText $base -LocalDate $date -CreativeRoll 10 -PresenceRoll 0 -SeasonRoll 0 -DetailRoll 0 -AsRecord
Assert-Creative ($r.CreativeMode -eq 'sexuality' -and $r.PresenceMode -eq 'discoverable' -and $r.Rotation.selected.season -eq 'seasonal' -and $r.Rotation.selected.detail -eq 'rich') 'Recorded choices match prompts'
Assert-Creative ($r.Rotation.misses.'creative.sexuality' -eq 0 -and $r.Rotation.misses.'creative.unhinged' -eq 1) 'Selected reset; missed increment'
# Initial 8% branch ends at roll 18. Repeated misses widen it.
$state = [pscustomobject]@{misses=[pscustomobject]@{'creative.sexuality'=5}}
$r = Get-CreativeDirection -BaseText $base -LocalDate $date -CreativeRoll 20 -PresenceRoll 99 -SeasonRoll 99 -DetailRoll 99 -PriorState $state -AsRecord
Assert-Creative ($r.CreativeMode -eq 'sexuality') 'Missed rare mode gets additional lottery tickets'
# Deliberately hostile RNG: all choices, including free, must eventually appear.
foreach ($roll in @(0,99)) {
    $state = $null
    $seen = @{}
    for ($i=0; $i -lt 200; $i++) {
        $r = Get-CreativeDirection -BaseText $base -LocalDate $date -CreativeRoll $roll -PresenceRoll $roll -SeasonRoll $roll -DetailRoll $roll -PriorState $state -AsRecord
        foreach ($property in $r.Rotation.selected.PSObject.Properties) {
            $key = $property.Name + '.' + $property.Value
            $seen[$key] = $true
            Assert-Creative ($r.Rotation.misses.PSObject.Properties[$key].Value -eq 0) 'Chosen mode resets'
        }
        foreach ($property in $r.Rotation.misses.PSObject.Properties) {
            Assert-Creative ($property.Value -lt 40) 'Bounded drought even with hostile RNG'
        }
        # Round-trip just the newest record, simulating restart and retention=1.
        $state = ConvertFrom-Json (ConvertTo-Json $r.Rotation -Depth 6)
    }
    Assert-Creative ($seen.Count -eq 13) 'Every choice in all four groups occurs'
}
$r = Get-CreativeDirection -BaseText $base -LocalDate $date -CreativeRoll 10 -PresenceRoll 99 -SeasonRoll 99 -DetailRoll 99 -PriorState ([pscustomobject]@{misses=[pscustomobject]@{'creative.sexuality'='bad'}}) -AsRecord
Assert-Creative ($r.CreativeMode -eq 'sexuality') 'Invalid optional counter safely defaults to zero'
Write-Output 'Creative direction tests PASS (offline)'
