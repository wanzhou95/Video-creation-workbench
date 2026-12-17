@echo off
rem 测试环境一键启动：dev 分支，8001 端口，数据与线上隔离
cd /d %~dp0
set PORT=8001
set SENSEVOICE_MODEL_DIR=F:\AItool\aivideo\app\models\sense-voice
set SILERO_VAD_PATH=F:\AItool\aivideo\app\models\silero_vad.onnx
"F:\AItool\aivideo\app\.venv\Scripts\python.exe" start.py
pause
