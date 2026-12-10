param(
    [string]$Target = ""
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path

if ([string]::IsNullOrWhiteSpace($Target)) {
    Add-Type -AssemblyName System.Windows.Forms
    $dialog = New-Object System.Windows.Forms.FolderBrowserDialog
    $dialog.Description = "Select a folder for AI-Z Files Expert"
    if ($dialog.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) {
        $Target = $dialog.SelectedPath
    } else {
        $Target = (Get-Location).Path
    }
}

Push-Location $RepoRoot
try {
    python -m aifm ui "$Target" --app
} finally {
    Pop-Location
}
