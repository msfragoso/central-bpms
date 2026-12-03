# Reinicia o servico da Central BP-MS (03/12/2026).
# Encerra TODAS as copias do servidor.py E quem estiver segurando a porta 8766
# (uma copia travada segurava a porta: o navegador dava ERR_CONNECTION_TIMED_OUT
# e as copias novas nao conseguiam abrir a porta). Depois sobe uma so e testa.
$porta = 8766
$pasta = Split-Path -Parent $MyInvocation.MyCommand.Path
$falhou = $false

Write-Host "Encerrando o servico da Central..."
$alvos = @{}
Get-CimInstance Win32_Process -Filter "Name like 'python%'" | Where-Object { $_.CommandLine -like '*servidor.py*' } | ForEach-Object { $alvos[[int]$_.ProcessId] = "copia do servico" }
Get-NetTCPConnection -LocalPort $porta -State Listen -ErrorAction SilentlyContinue | ForEach-Object {
    $id = [int]$_.OwningProcess
    if ($id -gt 4 -and -not $alvos.ContainsKey($id)) { $alvos[$id] = "segurava a porta $porta" }
}
if ($alvos.Count -eq 0) { Write-Host "  nenhuma copia rodando." }
foreach ($id in @($alvos.Keys)) {
    $p = Get-Process -Id $id -ErrorAction SilentlyContinue
    $nome = if ($p) { $p.ProcessName } else { "?" }
    if ($nome -notlike "python*") {
        Write-Host "  ATENCAO: a porta $porta esta com outro programa ($nome, PID $id). Nao encerrei." -ForegroundColor Yellow
        $falhou = $true; continue
    }
    try {
        Stop-Process -Id $id -Force -ErrorAction Stop
        Write-Host "  encerrado PID $id ($nome) - $($alvos[$id])"
    } catch {
        Write-Host "  NAO consegui encerrar PID $id ($nome): $($_.Exception.Message)" -ForegroundColor Red
        $falhou = $true
    }
}
Start-Sleep -Seconds 2

$ainda = Get-NetTCPConnection -LocalPort $porta -State Listen -ErrorAction SilentlyContinue
if ($ainda) {
    Write-Host ""
    Write-Host "A porta $porta continua presa pelo PID $($ainda[0].OwningProcess)." -ForegroundColor Red
    Write-Host "Feche esta janela, clique com o botao direito em Reiniciar_Servico.bat > Executar como administrador." -ForegroundColor Red
    Write-Host "Se ainda assim nao liberar, reinicie o Windows."
    Read-Host "Enter para fechar"
    exit 1
}

Write-Host "Iniciando o servico..."
Start-Process -FilePath "wscript.exe" -ArgumentList "`"$pasta\Iniciar_Servico.vbs`"" -WorkingDirectory $pasta

$ok = $false
for ($i = 0; $i -lt 30 -and -not $ok; $i++) {
    Start-Sleep -Seconds 1
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:$porta/index.html" -UseBasicParsing -TimeoutSec 3
        if ($r.StatusCode -eq 200) { $ok = $true }
    } catch { }
}
Write-Host ""
if ($ok) {
    $dono = (Get-NetTCPConnection -LocalPort $porta -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1).OwningProcess
    Write-Host "OK: a Central respondeu em http://127.0.0.1:$porta (PID $dono). Recarregue o navegador (Ctrl+F5)." -ForegroundColor Green
    Start-Sleep -Seconds 4
    exit 0
}
Write-Host "O servico NAO respondeu em 30 segundos." -ForegroundColor Red
Write-Host "--- porta $porta ---"
netstat -ano | Select-String ":$porta "
Write-Host "--- fim do dados\servico.log ---"
Get-Content (Join-Path $pasta "dados\servico.log") -Tail 25 -Encoding UTF8
Write-Host ""
Write-Host "Tire um print desta janela e mande no chat."
Read-Host "Enter para fechar"
exit 1
