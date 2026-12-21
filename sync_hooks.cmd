@echo off
rem ~/.claude/hooks ішіндегі жұмыс нұсқасын репоға көшіру (build алдында)
cd /d "%~dp0"
for %%h in (session_memory notes_sync work_state lamo_board) do copy /y "%USERPROFILE%\.claude\hooks\%%h.py" hooks\ >nul
