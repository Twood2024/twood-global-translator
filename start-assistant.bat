@echo off
chcp 65001 >nul
title twood全域翻譯助手
python "%~dp0app.py"
if errorlevel 1 pause
