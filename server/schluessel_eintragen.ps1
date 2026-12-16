# Trägt den öffentlichen SSH-Schlüssel (autivo_server.pub) auf dem Server ein.
# Fragt EINMAL nach dem root-Passwort – das tippst nur du ein.
param([string]$Server = "root@<server-ip>")
$pub = Get-Content "$env:USERPROFILE\.ssh\autivo_server.pub" -Raw
Write-Host ""
Write-Host "Verbinde mit $Server ..." -ForegroundColor Cyan
Write-Host "Bei 'Are you sure you want to continue connecting' -> yes eingeben, danach das root-Passwort (bleibt unsichtbar)." -ForegroundColor Yellow
Write-Host ""
$pub | ssh -o StrictHostKeyChecking=ask $Server "mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys && echo SCHLUESSEL-OK"
if ($LASTEXITCODE -eq 0) { Write-Host "`nFertig - der Schluessel ist eingetragen. Du kannst diesen Tab schliessen." -ForegroundColor Green }
else { Write-Host "`nHat nicht geklappt (Passwort falsch?). Einfach nochmal starten." -ForegroundColor Red }
