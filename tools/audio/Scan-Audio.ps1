# Scan-Audio.ps1: looks through the game's assets folder and writes a report for working out the music format.
# It writes, next to your Downloads folder:
#   mvp05-audio-scan\files.txt     every file under assets, with its size
#   mvp05-audio-scan\audio.txt     the audio files, with the first bytes of each (the format's header)
#   mvp05-audio-scan\archives.txt  what's inside each .big archive (names and sizes)
#   mvp05-audio-scan\names.txt     small data files that mention the music files by name (maybe the Jukebox list)
#   mvp05-audio-scan\samples\      a copy of a few music files, to send
#   mvp05-audio-scan.zip           all of the above, zipped
# Nothing in the game folder is changed.
param([string]$Assets = "$env:USERPROFILE\Downloads\MVP05-Plus-Beta-3.5\assets")

$ErrorActionPreference = "Stop"
if (-not (Test-Path $Assets)) {
    Write-Host "Can't find $Assets"
    Write-Host "Run it with the path: Scan-Audio.cmd ""C:\path\to\assets"""
    exit 1
}
$Assets = (Resolve-Path $Assets).Path
$Out = Join-Path $env:USERPROFILE "Downloads\mvp05-audio-scan"
if (Test-Path $Out) { Remove-Item $Out -Recurse -Force }
New-Item -ItemType Directory -Path $Out | Out-Null
New-Item -ItemType Directory -Path (Join-Path $Out "samples") | Out-Null

function Rel($p) { $p.Substring($Assets.Length).TrimStart('\') }
function Hex($bytes) { ($bytes | ForEach-Object { $_.ToString("X2") }) -join " " }
function Ascii($bytes) { -join ($bytes | ForEach-Object { if ($_ -ge 32 -and $_ -lt 127) { [char]$_ } else { "." } }) }
function Head($path, $n) {
    $fs = [System.IO.File]::OpenRead($path)
    try { $buf = New-Object byte[] ([Math]::Min($n, $fs.Length)); [void]$fs.Read($buf, 0, $buf.Length); , $buf }
    finally { $fs.Close() }
}
function BE32($b, $i) { ([uint32]$b[$i] -shl 24) -bor ([uint32]$b[$i+1] -shl 16) -bor ([uint32]$b[$i+2] -shl 8) -bor [uint32]$b[$i+3] }

Write-Host "Scanning $Assets ..."
$files = Get-ChildItem -Path $Assets -Recurse -File | Sort-Object FullName

# 1. every file
$files | ForEach-Object { "{0,12}  {1}" -f $_.Length, (Rel $_.FullName) } | Set-Content (Join-Path $Out "files.txt")
"`r`n{0} files, {1:N0} bytes" -f $files.Count, ($files | Measure-Object Length -Sum).Sum | Add-Content (Join-Path $Out "files.txt")

# 2. audio files: by extension or an AUDIO / MUSIC / SOUND folder
$audioExt = @(".asf", ".mus", ".snu", ".sph", ".abk", ".exa", ".wav", ".xwb", ".xsb", ".xwav", ".wma", ".mp3", ".ogg", ".str", ".sbr", ".sbs", ".bnk", ".sch", ".mpf", ".ast", ".xa", ".vp6")
$audio = $files | Where-Object { $audioExt -contains $_.Extension.ToLower() -or (Rel $_.FullName) -match '(?i)(audio|music|sound|speech|trax)' }
$lines = @()
$byFolder = $audio | Group-Object DirectoryName
foreach ($g in $byFolder) {
    $lines += ""
    $lines += "== " + (Rel $g.Name) + "  (" + $g.Count + " files)"
    $i = 0
    foreach ($f in ($g.Group | Sort-Object Name)) {
        $lines += "{0,12}  {1}" -f $f.Length, $f.Name
        if ($i -lt 6) {  # (the header of the first few in each folder)
            $h = Head $f.FullName 256
            for ($o = 0; $o -lt $h.Length; $o += 32) {
                $row = $h[$o..([Math]::Min($o + 31, $h.Length - 1))]
                $lines += "              {0:X4}: {1,-95} {2}" -f $o, (Hex $row), (Ascii $row)
            }
        }
        $i++
    }
}
if (-not $audio) { $lines += "No audio files found by extension or folder name." }
$lines | Set-Content (Join-Path $Out "audio.txt")

# 3. what's inside each .big (EA's archive: "BIGF"/"BIG4", then big-endian count, header size and entries)
$alines = @()
foreach ($f in ($files | Where-Object { $_.Extension -match '(?i)^\.(big|viv)$' })) {
    $alines += ""
    $alines += "== " + (Rel $f.FullName) + "  (" + $f.Length + " bytes)"
    try {
        $b = Head $f.FullName 16
        $magic = [System.Text.Encoding]::ASCII.GetString($b, 0, 4)
        if ($magic -notin @("BIGF", "BIG4", "BIGH", "BIG ")) {
            $alines += "   not a BIG archive: " + (Hex $b) + "  " + (Ascii $b)
            continue
        }
        $count = BE32 $b 8
        $hsize = BE32 $b 12
        $alines += "   $magic, $count files"
        $hb = Head $f.FullName ([Math]::Min([int64]$hsize, 4MB))
        $p = 16
        for ($n = 0; $n -lt $count -and $p -lt $hb.Length - 8; $n++) {
            $off = BE32 $hb $p; $size = BE32 $hb ($p + 4); $p += 8
            $s = $p
            while ($p -lt $hb.Length -and $hb[$p] -ne 0) { $p++ }
            $name = [System.Text.Encoding]::ASCII.GetString($hb, $s, $p - $s)
            $p++
            $alines += "{0,12}  {1}" -f $size, $name
        }
    } catch { $alines += "   couldn't read: $($_.Exception.Message)" }
}
if (-not $alines) { $alines = @("No .big archives found.") }
$alines | Set-Content (Join-Path $Out "archives.txt")

# 4. small data files that mention a music file by name (where the Jukebox list may be)
$musicNames = $audio | Where-Object { $_.Extension -match '(?i)^\.(asf|mus|snu|sch|mpf)$' } |
    ForEach-Object { [System.IO.Path]::GetFileNameWithoutExtension($_.Name) } | Sort-Object -Unique
$nlines = @()
if ($musicNames) {
    $pattern = ($musicNames | Where-Object { $_.Length -ge 4 } | ForEach-Object { [regex]::Escape($_) }) -join "|"
    if ($pattern) { foreach ($f in ($files | Where-Object { $_.Length -lt 2MB -and $audio -notcontains $_ })) {
        try {
            $text = [System.Text.Encoding]::ASCII.GetString([System.IO.File]::ReadAllBytes($f.FullName))
            $hits = [regex]::Matches($text, "(?i)($pattern)")
            if ($hits.Count -gt 0) {
                $nlines += "{0,6} mentions  {1,10} bytes  {2}" -f $hits.Count, $f.Length, (Rel $f.FullName)
            }
        } catch { }
    } }
}
if (-not $nlines) { $nlines = @("No small data file mentions the music files by name.") }
$nlines | Set-Content (Join-Path $Out "names.txt")

# 5. a few music files to send: the smallest MENU track and the two smallest other songs
$music = $audio | Where-Object { $_.Extension -match '(?i)^\.(asf|mus|snu|sch|mpf|wav|xwb)$' -and $_.Length -gt 0 }
$pick = @()
$pick += $music | Where-Object { $_.Name -match '(?i)^menu' } | Sort-Object Length | Select-Object -First 1
$pick += $music | Where-Object { $_.Name -notmatch '(?i)^menu' } | Sort-Object Length | Select-Object -First 2
foreach ($f in ($pick | Where-Object { $_ })) {
    $dest = Join-Path $Out ("samples\" + ((Rel $f.FullName) -replace '[\\/]', '_'))
    Copy-Item $f.FullName $dest
}

# zip it up
$zip = Join-Path $env:USERPROFILE "Downloads\mvp05-audio-scan.zip"
if (Test-Path $zip) { Remove-Item $zip -Force }
Compress-Archive -Path (Join-Path $Out "*") -DestinationPath $zip
Write-Host ""
Write-Host ("{0} files, {1} audio files, {2} samples copied." -f $files.Count, $audio.Count, ($pick | Where-Object { $_ }).Count)
Write-Host "Done: $zip"
Write-Host "Send that zip (or just the .txt files in $Out if it's too big)."
