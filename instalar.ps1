# Instala o que o scanner precisa. Rode uma vez, no PowerShell, dentro desta pasta:
#   powershell -ExecutionPolicy Bypass -File .\instalar.ps1

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

Write-Host '1/3 Verificando o Tesseract (motor de OCR)...'
$tess = @("$env:ProgramFiles\Tesseract-OCR\tesseract.exe", "${env:ProgramFiles(x86)}\Tesseract-OCR\tesseract.exe") |
    Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $tess -and -not (Get-Command tesseract -ErrorAction SilentlyContinue)) {
    winget install --id UB-Mannheim.TesseractOCR -e --accept-source-agreements --accept-package-agreements
} else {
    Write-Host '    ja instalado.'
}

Write-Host '2/3 Instalando bibliotecas Python...'
python -m pip install -r requirements.txt

Write-Host '3/3 Baixando o idioma portugues e o detector de orientacao...'
New-Item -ItemType Directory -Force tessdata | Out-Null
foreach ($lang in 'por', 'osd') {
    $destino = "tessdata\$lang.traineddata"
    if (-not (Test-Path $destino)) {
        Invoke-WebRequest "https://github.com/tesseract-ocr/tessdata_fast/raw/main/$lang.traineddata" -OutFile $destino
    }
}

Write-Host ''
Write-Host 'Pronto! Teste com:  python scanner.py fotos --saida digitalizados'
