$ErrorActionPreference = 'Stop'
$project = $PSScriptRoot
$python = Join-Path $project '.venv\Scripts\python.exe'
$output = Join-Path $project 'build\launcher'
$icon = Join-Path $project 'assets\OneSort.ico'

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Create the project .venv and install requirements-build.txt first.'
}

$buildArgs = @(
    '--noconfirm', '--onefile', '--windowed', '--name', 'OneSort',
    '--icon', $icon, '--add-data', "$($icon):assets",
    '--distpath', (Join-Path $output 'dist'),
    '--workpath', (Join-Path $output 'work'),
    '--specpath', $output, 'launcher.py'
)
Push-Location -LiteralPath $project
try {
    & $python -m PyInstaller @buildArgs
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller failed with exit code $LASTEXITCODE."
    }

    $built = Join-Path $output 'dist\OneSort.exe'
    $launcher = Join-Path $project 'OneSort.exe'
    Copy-Item -LiteralPath $built -Destination $launcher -Force
    Get-Item -LiteralPath $launcher
}
finally {
    Pop-Location
}
