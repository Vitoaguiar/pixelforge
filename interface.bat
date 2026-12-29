@echo off
rem dois cliques aqui abrem a interface no navegador
cd /d "%~dp0"
python sprite.py ui
if errorlevel 1 pause
