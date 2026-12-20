$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
function Run-Checked { param([scriptblock]$Command) & $Command; if ($LASTEXITCODE -ne 0) { throw "Command failed ($LASTEXITCODE)" } }
if (!(Test-Path .env)) { Copy-Item .env.example .env; Write-Host 'Edit .env with your LocalStack token, then run again.'; exit 1 }
if (Select-String -Path .env -Pattern 'replace_with_your_token' -Quiet) { throw 'Replace the token placeholder in .env first.' }
Run-Checked { docker compose up -d }
if (!(Test-Path venv/Scripts/python.exe)) { Run-Checked { python -m venv venv } }
Run-Checked { .\venv\Scripts\python.exe -m pip install -r requirements.txt }
$ready=$false
for ($i=0;$i -lt 60;$i++) { try { $h=Invoke-RestMethod http://localhost:4566/_localstack/health -TimeoutSec 3; if ($h.services.dynamodb -in @('available','running')) {$ready=$true;break} } catch {} ; Start-Sleep -Seconds 2 }
if (!$ready) { throw 'LocalStack not ready. Check docker compose logs.' }
Run-Checked { .\venv\Scripts\python.exe setup_db.py }
Run-Checked { .\venv\Scripts\python.exe app.py }
