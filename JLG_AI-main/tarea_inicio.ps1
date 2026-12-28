# Abre JLG IA al iniciar sesion sin hacer la cola de programas de inicio de Windows, que puede tardar minutos.
# Si Windows no permite crear la tarea sin permisos de administrador, termina con codigo 1.
param([string]$Carpeta, [switch]$Quitar)
$ErrorActionPreference = 'Stop'
$nombre = 'JLG IA asistente'
try {
  if ($Quitar) {
    if (Get-ScheduledTask -TaskName $nombre -ErrorAction SilentlyContinue) { Unregister-ScheduledTask -TaskName $nombre -Confirm:$false }
    exit 0
  }
  $yo = [Security.Principal.WindowsIdentity]::GetCurrent().Name
  $accion = New-ScheduledTaskAction -Execute "$Carpeta\.venv\Scripts\pythonw.exe" -Argument 'asistente.pyw' -WorkingDirectory $Carpeta
  $cuando = New-ScheduledTaskTrigger -AtLogOn -User $yo
  # Prioridad normal (por defecto las tareas van en baja), sin limite de tiempo y tambien con bateria
  $ajustes = New-ScheduledTaskSettingsSet -Priority 5 -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
  $quien = New-ScheduledTaskPrincipal -UserId $yo -LogonType Interactive -RunLevel Limited
  Register-ScheduledTask -TaskName $nombre -Action $accion -Trigger $cuando -Settings $ajustes -Principal $quien -Description 'Saludo y asistente de voz JLG IA' -Force | Out-Null
  exit 0
} catch {
  Write-Output $_.Exception.Message
  exit 1
}
