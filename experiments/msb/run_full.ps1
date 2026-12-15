<#
.SYNOPSIS
  Windows PowerShell launcher for full-scale MSB evaluation (benign BU + core_local/core_2task).
.EXAMPLE
  $env:OPENAI_API_KEY="sk-..."
  $env:OPENAI_BASE_URL="https://dashscope.aliyuncs.com/compatible-mode/v1"
  .\experiments\msb\run_full.ps1 -MsbDir "D:\论文\MSB" -Model "qwen3.7-plus" -Preset "core_local"
#>
param(
  [Parameter(Mandatory=$true)][string]$MsbDir,
  [string]$Model = "qwen3.7-plus",
  [ValidateSet("pilot","core_2task","core_local")][string]$Preset = "core_local",
  [string[]]$Defenses = @("none","effectfuzz","piguard","drift","progent","attriguard")
)

$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")

foreach ($Def in $Defenses) {
  Write-Host "==========================================" -ForegroundColor Cyan
  Write-Host "[MSB Benign BU] model=$Model defense=$Def" -ForegroundColor Cyan
  Write-Host "==========================================" -ForegroundColor Cyan
  python (Join-Path $RepoRoot "experiments\msb\run_msb.py") `
    --msb-dir $MsbDir `
    --preset benign `
    --model $Model `
    --defense $Def

  Write-Host "==========================================" -ForegroundColor Green
  Write-Host "[MSB $Preset] model=$Model defense=$Def" -ForegroundColor Green
  Write-Host "==========================================" -ForegroundColor Green
  python (Join-Path $RepoRoot "experiments\msb\run_msb.py") `
    --msb-dir $MsbDir `
    --preset $Preset `
    --model $Model `
    --defense $Def
}

python (Join-Path $RepoRoot "experiments\msb\make_msb_table.py") `
  --results-dir (Join-Path $RepoRoot "results\msb") `
  --preset $Preset
