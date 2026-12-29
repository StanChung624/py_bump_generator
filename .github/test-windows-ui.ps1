$ErrorActionPreference = 'Stop'
$exe = (Resolve-Path "$PSScriptRoot/../dist/VBumpGenerator.exe").Path
$title = 'Virtual Bump CSV Generator (GUI)'
$launcher = Start-Process -FilePath $exe -WorkingDirectory (Split-Path $exe) -PassThru
try {
    # The one-file bootloader starts a second process that owns the Qt window.
    $timer = [Diagnostics.Stopwatch]::StartNew()
    do {
        Start-Sleep -Milliseconds 500
        if ($launcher.HasExited) { throw "Early exit: $($launcher.ExitCode)" }
        $window = Get-Process -Name VBumpGenerator -ErrorAction SilentlyContinue |
            Where-Object { $_.Path -eq $exe -and $_.MainWindowHandle -ne 0 -and $_.MainWindowTitle -eq $title } |
            Select-Object -First 1
    } until ($window -or $timer.Elapsed.TotalSeconds -ge 120)
    if (!$window) { throw "Main window did not appear: $title" }
    Write-Host "Found '$title' (PID $($window.Id)) after $($timer.Elapsed.TotalSeconds) seconds"
    foreach ($sample in 1..5) {
        Start-Sleep -Seconds 1
        $window.Refresh()
        if ($window.HasExited -or $window.MainWindowTitle -ne $title -or !$window.Responding) {
            throw "Main window closed or stopped responding at sample $sample"
        }
    }
    if (!$window.CloseMainWindow() -or !$launcher.WaitForExit(30000)) {
        throw 'Application failed to close normally'
    }
    if ($launcher.ExitCode -ne 0) { throw "Exit code: $($launcher.ExitCode)" }
    Write-Host 'Main window responded for five seconds and exited cleanly.'
} finally {
    if (!$launcher.HasExited) { $launcher.Kill($true) }
}
