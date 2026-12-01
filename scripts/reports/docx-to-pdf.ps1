<#
.SYNOPSIS
    Export a .docx to PDF using Word, for visual checking.

.DESCRIPTION
    LibreOffice is not installed on this machine, so the conversion goes
    through Word via COM. The Word instance is always quit, even when the
    export fails, so no process is left behind.

.EXAMPLE
    .\scripts\reports\docx-to-pdf.ps1 -DocxPath docs\iceberg-design.docx
#>

[CmdletBinding()]
param(
    # The name is not "Input": $Input is an automatic PowerShell variable and
    # cannot be bound as a parameter.
    [Parameter(Mandatory = $true)]
    [string]$DocxPath,
    [string]$PdfPath
)

$ErrorActionPreference = 'Stop'

$sourcePath = (Resolve-Path $DocxPath).Path
if (-not $PdfPath) {
    $PdfPath = [System.IO.Path]::ChangeExtension($sourcePath, '.pdf')
}
$targetPath = [System.IO.Path]::GetFullPath($PdfPath)

$word = $null
$document = $null
try {
    $word = New-Object -ComObject Word.Application
    $word.Visible = $false
    $word.DisplayAlerts = 0
    $document = $word.Documents.Open($sourcePath, $false, $true)
    $document.ExportAsFixedFormat($targetPath, 17)   # 17 = wdExportFormatPDF
    Write-Host "Exported $targetPath"
}
finally {
    if ($document) { $document.Close($false) | Out-Null }
    if ($word) { $word.Quit() | Out-Null }
    if ($word) { [System.Runtime.InteropServices.Marshal]::ReleaseComObject($word) | Out-Null }
}
