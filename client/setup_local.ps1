# Teammate one-time setup. ASCII only on purpose: Windows PowerShell 5.1 garbles
# non-ASCII text in scripts that have no BOM.
param(
  [Parameter(Mandatory)][string]$Hub,
  [Parameter(Mandatory)][string]$Token,
  [Parameter(Mandatory)][string]$RelayKey,
  [Parameter(Mandatory)][string]$RelayUrl,
  [string]$Dir = "$PWD\work"
)
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$bin = Join-Path $env:USERPROFILE ".teamhub\bin"
New-Item -ItemType Directory -Force $bin, $Dir | Out-Null

if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
  throw "python not found. Install Python 3.10+ and tick 'Add python.exe to PATH'."
}

$assets = @("teamagent.ico", "forge_engine.py", "forge_runtime.py", "teamctl.py", "teamagent.py", "agent_design.py", "frontend-design.skill.zip", "agent_knowledge.py", "design-library.zip", "agent_local.py", "agent_memory.py", "agent_skills.py", "agent_browser.py", "agent_studio.py", "agent-studio.ui.zip", "THIRD_PARTY_NOTICES.md", "README.md")
foreach ($asset in $assets) { Copy-Item (Join-Path $here $asset) $bin -Force }
if (Test-Path (Join-Path $here "teamagent_pkg")) { Copy-Item (Join-Path $here "teamagent_pkg") $bin -Recurse -Force }
Set-Content -Path (Join-Path $bin "teamctl.cmd") -Encoding ASCII -Value "@echo off`r`npython `"%~dp0teamctl.py`" %*"
Set-Content -Path (Join-Path $bin "teamagent.cmd") -Encoding ASCII -Value "@echo off`r`npython `"%~dp0teamagent.py`" %*"

# user-level PATH, no admin needed
$p = [Environment]::GetEnvironmentVariable("Path", "User")
if ($p -notlike "*$bin*") { [Environment]::SetEnvironmentVariable("Path", "$p;$bin", "User") }

# model relay: picked up by OpenAI-compatible tools
$RelayBase = ($RelayUrl.TrimEnd('/') -replace '/v1$', '') + "/v1"
[Environment]::SetEnvironmentVariable("OPENAI_BASE_URL", $RelayBase, "User")
[Environment]::SetEnvironmentVariable("OPENAI_API_KEY", $RelayKey, "User")
$env:Path += ";$bin"

& python (Join-Path $bin "teamctl.py") login --hub $Hub --token $Token --dir $Dir
if ($LASTEXITCODE -ne 0) { throw "login failed, check hub URL and token" }
& python (Join-Path $bin "teamctl.py") design-setup

try {
  Invoke-WebRequest -UseBasicParsing "$Hub/manual" -OutFile (Join-Path $Dir "AGENTS.md")
  Copy-Item (Join-Path $Dir "AGENTS.md") (Join-Path $Dir "CLAUDE.md") -Force
} catch { Write-Warning "Could not download AGENTS.md, open $Hub/manual in a browser instead." }

Write-Host ""
Write-Host "Done. Open a NEW terminal, cd into: $Dir"
Write-Host "Start your AI there and tell it: follow AGENTS.md and keep working until all my tasks are done."
