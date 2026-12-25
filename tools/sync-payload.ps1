<#
.SYNOPSIS
  Copy the tested Python capability (swcae + host CAE runners) from the source tree into payload/sw-exam and write payload-manifest.json.
.DESCRIPTION
  The plugin ships a self-contained copy so it can be installed on a machine that has no sw-exam checkout.
  Source of truth for development is -Source (default D:\my-study-system\sw-exam). Run this after changing swcae or host\cae_*.py.
.NOTES
  Only runtime files are copied: no __pycache__, no caches, no models/exports, no exam outputs.
#>
param(
  [string]$Source = 'D:\my-study-system\sw-exam'
)
$ErrorActionPreference = 'Stop'
$plugin = Split-Path -Parent $PSScriptRoot
$payload = Join-Path $plugin 'payload\sw-exam'
if (Test-Path $payload) { Remove-Item $payload -Recurse -Force }
New-Item -ItemType Directory -Force -Path (Join-Path $payload 'host') | Out-Null

function Copy-Tree([string]$from, [string]$to) {
  $root = (Resolve-Path $from).Path
  Get-ChildItem $from -Recurse -File | Where-Object {
    $_.FullName -notmatch '\\__pycache__\\' -and $_.Extension -in '.py', '.json', '.md'
  } | ForEach-Object {
    $rel = $_.FullName.Substring($root.Length + 1)
    $dst = Join-Path $to $rel
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $dst) | Out-Null
    Copy-Item $_.FullName $dst -Force
  }
}
Copy-Tree (Join-Path $Source 'swcae') (Join-Path $payload 'swcae')
$hostFiles = @('cae_host.py', 'cae_doctor.py', 'swexam.py', 'run_cae_probe.py', 'run_cae_interference.py',
  'run_cae_motion.py', 'run_cae_fea.py', 'run_cae_strength.py', 'run_cae_whatif.py')
foreach ($f in $hostFiles) { Copy-Item (Join-Path $Source "host\$f") (Join-Path $payload "host\$f") -Force }

$files = Get-ChildItem $payload -Recurse -File | Sort-Object FullName | ForEach-Object {
  $rel = $_.FullName.Substring($payload.Length + 1).Replace('\', '/')
  $hash = (Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
  [ordered]@{ path = $rel; sha256 = $hash; bytes = $_.Length }
}
$manifest = [ordered]@{
  schema = 'dsh-sw-cae.payload-manifest.v1'
  generatedAt = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
  source = $Source
  fileCount = @($files).Count
  files = @($files)
}
$manifest | ConvertTo-Json -Depth 5 | Set-Content (Join-Path $plugin 'payload-manifest.json') -Encoding utf8
Write-Output ("payload synced: {0} files" -f @($files).Count)
