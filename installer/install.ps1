# Lamo / Lamo Pro installer · орнатқыш · установщик
# Copies this folder to %LOCALAPPDATA%\Programs, asks before every change outside it, creates shortcuts, starts Lamo.
$ErrorActionPreference = 'Stop'
$src = Split-Path -Parent $MyInvocation.MyCommand.Path
$exe = Get-ChildItem $src -Filter 'Lamo*.exe' | Select-Object -First 1
if (-not $exe) { Write-Host 'Lamo.exe not found / табылмады' -ForegroundColor Red; exit 1 }
$name = $exe.BaseName                                  # Lamo | LamoPro
$title = if ($name -eq 'LamoPro') { 'Lamo Pro' } else { 'Lamo' }
$dst = Join-Path $env:LOCALAPPDATA "Programs\$name"

function Ask($q) {
    while ($true) {
        $a = Read-Host "$q [Y/n]"
        if ($a -eq '' -or $a -match '^(y|yes|i|ia|иә|ия|д|да)$') { return $true }
        if ($a -match '^(n|no|j|жоқ|н|нет)$') { return $false }
    }
}

Write-Host ""
Write-Host "  $title — install / орнату / установка" -ForegroundColor Cyan
Write-Host "  Folder: $dst"
Write-Host "  Nothing is sent over the network. Ештеңе интернетке жіберілмейді. Ничего не отправляется в сеть."
Write-Host ""
if (-not (Ask "Install $title? / Орнатайық па? / Установить?")) { exit 0 }
$c = [ordered]@{
    hooks     = Ask "1) Claude Code hooks (~/.claude/hooks, settings.json; your hooks are kept) — session notes, ws, board"
    agents_md = Ask "2) Short Lamo block in ~/.claude/CLAUDE.md and ~/.codex/AGENTS.md (so AI agents know the 'lamo'/'ws' commands)"
    commands  = Ask "3) 'lamo' and 'ws' commands in ~/.local/bin + user PATH"
}
$shortcut = Ask "4) Desktop + Start menu shortcut / Жұмыс үстелі белгішесі / Ярлык"
New-Item -ItemType Directory -Force (Join-Path $HOME '.claude') | Out-Null
[IO.File]::WriteAllText((Join-Path $HOME '.claude\lamo_consent.json'), ($c | ConvertTo-Json))

# A running Lamo holds port 7777 — close it first
Get-Process Lamo, LamoPro, LamoLite -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 800
if ((Resolve-Path $src).Path -ne $dst) {
    New-Item -ItemType Directory -Force $dst | Out-Null
    robocopy $src $dst /MIR /NFL /NDL /NJH /NJS /NP /XF install.cmd install.ps1 | Out-Null
}
$target = Join-Path $dst "$name.exe"
$folders = @([Environment]::GetFolderPath('Programs'))
if ($shortcut) { $folders += [Environment]::GetFolderPath('Desktop') }
$sh = New-Object -ComObject WScript.Shell
foreach ($dir in $folders) {
    $l = $sh.CreateShortcut((Join-Path $dir "$title.lnk"))
    $l.TargetPath = $target; $l.WorkingDirectory = $dst; $l.IconLocation = "$target,0"; $l.Save()
}
Start-Process $target
Write-Host ""
Write-Host "Done / Дайын / Готово: http://127.0.0.1:7777" -ForegroundColor Green
Write-Host "Restart Claude Code. Claude Code-ты қайта ашыңыз. Перезапустите Claude Code."
