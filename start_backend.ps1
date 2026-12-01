# Start the FastAPI backend in a visible console window.
# Usage: double-click, or run:  powershell -ExecutionPolicy Bypass -File F:\AItool\aivideo\start_backend.ps1
$Host.UI.RawUI.WindowTitle = 'AI Video Backend  :8010'
Set-Location 'F:\AItool\aivideo\app'
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
Write-Host ''
Write-Host '  Backend  : http://127.0.0.1:8010/' -ForegroundColor Green
Write-Host '  Health   : http://127.0.0.1:8010/api/health  (needs Basic auth)' -ForegroundColor DarkGray
Write-Host '  Login    : any username + ADMIN_PASSWORD from app\.env' -ForegroundColor DarkGray
Write-Host '  Stop     : Ctrl+C in this window' -ForegroundColor DarkGray
Write-Host ''
& .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8010 --reload