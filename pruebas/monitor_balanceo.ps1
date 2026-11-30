# Monitor en vivo del balanceo: muestra qué API y VM responde cada petición.
# Uso:  powershell -ExecutionPolicy Bypass -File pruebas\monitor_balanceo.ps1 [-Segundos 120] [-Intervalo 500]
# Mientras corre, apaga APIs o una VM en otra ventana y observa el cambio. Ctrl+C para cortar antes.
param(
    [int]$Segundos = 120,
    [int]$Intervalo = 500,
    [string]$Url = "https://labclinico-uta.duckdns.org/health"
)

$conteo = @{}
$fallas = 0
$total = 0
$fin = (Get-Date).AddSeconds($Segundos)
$ultimaVm = ""

Write-Host "Monitoreando $Url durante $Segundos s (Ctrl+C para salir)`n"
try {
    while ((Get-Date) -lt $fin) {
        $total++
        $hora = Get-Date -Format "HH:mm:ss.fff"
        $reloj = [Diagnostics.Stopwatch]::StartNew()
        try {
            $r = Invoke-WebRequest -Uri $Url -UseBasicParsing -DisableKeepAlive -TimeoutSec 5 -Headers @{ "Cache-Control" = "no-cache" }
            $ms = $reloj.ElapsedMilliseconds
            $datos = $r.Content | ConvertFrom-Json
            $inst = $datos.instancia
            $vm = $r.Headers["X-VM"]
            if (-not $vm) { $vm = if ($inst -in @("api1", "api2")) { "vm1" } else { "vm2" } }
            $conteo[$inst] = 1 + [int]$conteo[$inst]
            $color = if ($vm -eq "vm1") { "Cyan" } else { "Yellow" }
            Write-Host ("{0}  {1,-5} {2,-4} modo={3,-12} {4,5} ms" -f $hora, $inst, $vm, $datos.modo, $ms) -ForegroundColor $color
            $ultimaVm = $vm
        } catch {
            $fallas++
            Write-Host ("{0}  FALLA  {1}" -f $hora, $_.Exception.Message) -ForegroundColor Red
        }
        Start-Sleep -Milliseconds $Intervalo
    }
} finally {
    Write-Host "`nResumen: $total peticiones, $fallas fallidas"
    $conteo.GetEnumerator() | Sort-Object Name | ForEach-Object {
        Write-Host ("  {0}: {1} ({2:P0})" -f $_.Name, $_.Value, ($_.Value / [math]::Max(1, $total)))
    }
}
