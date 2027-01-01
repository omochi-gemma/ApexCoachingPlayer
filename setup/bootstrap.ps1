param([ValidateSet('Install','Check')]$Mode)
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
$root=(Get-Location).Path
$runtime=Join-Path $root '.runtime'
$install=$Mode -eq 'Install'
$log=Join-Path $root ("logs\{0}-{1}-{2}.log" -f $Mode,(Get-Date -Format yyyyMMdd-HHmmss),$PID)
function Report([string]$message) {
    $line="$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $message"
    Write-Host $line
    [IO.File]::AppendAllText($log,$line+[Environment]::NewLine,[Text.Encoding]::UTF8)
}
function Restore-Archive($name,$url,$expected,$prefix) {
    $path=Join-Path $runtime "cache\$name.zip"
    Report "確認中 $name"
    if (!(Test-Path -LiteralPath $path) -or (Get-FileHash -LiteralPath $path).Hash -ne $expected) {
        Report "ダウンロード中 $name"
        $part="$path.part"
        $client=New-Object Net.WebClient
        $client.Headers['User-Agent']='ApexCoachingPlayer-Setup/1.1'
        try { $client.DownloadFile($url,$part) }
        catch { throw "取得失敗 $name。接続・空き容量・書き込み権限を確認してください。" }
        finally { $client.Dispose() }
        if ((Get-FileHash -LiteralPath $part).Hash -ne $expected) { throw "$name のSHA256が一致しません。" }
        Move-Item -LiteralPath $part -Destination $path -Force
    }
    $zip=[IO.Compression.ZipFile]::OpenRead($path)
    $sha=[Security.Cryptography.SHA256]::Create()
    try {
        foreach($entry in $zip.Entries) {
            if (!$entry.Name -or !$entry.FullName.StartsWith($prefix)) {continue}
            $file=Join-Path $runtime $entry.FullName
            if ([IO.File]::Exists($file)) {
                $source=$entry.Open()
                try { $hash=[BitConverter]::ToString($sha.ComputeHash($source)) }
                finally { $source.Dispose() }
                $dest=[IO.File]::OpenRead($file)
                try { if ($hash -eq [BitConverter]::ToString($sha.ComputeHash($dest))) {continue} }
                finally { $dest.Dispose() }
            }
            [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($file)) | Out-Null
            [IO.Compression.ZipFileExtensions]::ExtractToFile($entry,$file,$true)
        }
    } finally { $zip.Dispose(); $sha.Dispose() }
    Report "[OK] $name SHA256 検証済み"
}
try {
    [IO.Directory]::CreateDirectory((Join-Path $root logs)) | Out-Null
    Report "$Mode / $([Environment]::OSVersion) / $env:PROCESSOR_ARCHITECTURE"
    if ($env:PROCESSOR_ARCHITECTURE -ne 'AMD64' -or [Environment]::OSVersion.Version.Major -lt 10) {
        throw 'Windows 10/11 x64 の環境が必要です。'
    }
    Report '[OK] Windows x64'
    if ($install) {
        $drive=New-Object IO.DriveInfo([IO.Path]::GetPathRoot($root))
        if (!(Test-Path -LiteralPath $runtime) -and $drive.AvailableFreeSpace -lt 2500MB) {
            throw '空き容量が不足しています。3GB以上を確保してください。'
        }
        [IO.Directory]::CreateDirectory((Join-Path $runtime cache)) | Out-Null
        $lock=[IO.File]::Open((Join-Path $runtime setup.lock),'OpenOrCreate','ReadWrite','None')
        if (Test-Path -LiteralPath '.runtime\ready') { [IO.File]::Delete((Join-Path $runtime ready)) }
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12
        Restore-Archive 'python' 'https://api.nuget.org/v3-flatcontainer/python/3.12.10/python.3.12.10.nupkg' '0EB85C2DFCCCCF1B17352DE4C397F69194035B7D37149EACC16F1147D93DE3B8' 'tools/'
        Restore-Archive 'ffmpeg' 'https://github.com/GyanD/codexffmpeg/releases/download/8.0.1/ffmpeg-8.0.1-essentials_build.zip' 'E2AAEAA0FDBC397D4794828086424D4AAA2102CEF1FB6874F6FFD29C0B88B673' 'ffmpeg-8.0.1-essentials_build/'
    }
    if (!(Test-Path -LiteralPath '.runtime\tools\python.exe')) { throw '専用Pythonがありません。' }
    & '.\.runtime\tools\python.exe' -B -I -X utf8 setup\environment.py $Mode $log
    if ($LASTEXITCODE -ne 0) { throw '診断に失敗しました。ログの ERROR を確認してください。' }
    if ($install) {
        $drive=New-Object IO.DriveInfo([IO.Path]::GetPathRoot($root))
        if (!(Test-Path -LiteralPath $runtime) -and $drive.AvailableFreeSpace -lt 2500MB) {
            throw '空き容量が不足しています。3GB以上を確保してください。'
        }
        [IO.File]::WriteAllText((Join-Path $runtime ready),'1.1')
        Report 'セットアップ完了。Start-ApexCoachingPlayer.bat または Start-Downloader.bat を実行できます。'
    } else { Report '診断完了' }
    Report "ログ $log"
    exit 0
} catch {
    $msg="[ERROR] $($_.Exception.Message) アプリを閉じ、空き容量・権限・通信を確認して Setup.bat を再実行してください。"
    try { Report $msg } catch { Write-Host $msg }
    exit 1
} finally { if ($lock) {$lock.Dispose()} }
