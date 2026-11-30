$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$env:PYTHONIOENCODING = 'utf-8'
Start-Process 'http://127.0.0.1:8765'
# cmd does the redirect: in Windows PowerShell 5.1 the server's stderr request log would otherwise raise
# NativeCommandError under 'Stop' and end the script. Ctrl+C or closing this window closes the browser cleanly.
cmd /c "python -u server.py >> data\server.log 2>&1"
