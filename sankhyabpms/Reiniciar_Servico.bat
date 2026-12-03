@echo off
rem Reinicia o servico da Central BP-MS. A logica fica em Reiniciar_Servico.ps1 (03/12/2026).
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Reiniciar_Servico.ps1"
