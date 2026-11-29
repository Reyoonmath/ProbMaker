param([Parameter(Mandatory=$true)][string]$Request, [switch]$ConvertLegacy)
$ErrorActionPreference = 'Stop'
$jobs = @(Get-Content -LiteralPath $Request -Raw -Encoding UTF8 | ConvertFrom-Json)
$utf8 = New-Object System.Text.UTF8Encoding($false)

function Save-Document([string]$ActionName, [string]$Format, [string]$Destination) {
    if ([IO.File]::Exists($Destination)) { throw "Output file already exists: $Destination" }
    $action = $app.CreateAction($ActionName)
    $params = $action.CreateSet()
    $action.GetDefault($params) | Out-Null
    $params.SetItem('FileName', $Destination) | Out-Null
    $params.SetItem('Format', $Format) | Out-Null
    if (-not $action.Execute($params) -or -not [IO.File]::Exists($Destination)) {
        throw "Hancom could not save $Format"
    }
}

function Open-Document([string]$Name, [string]$Format) {
    $full = (Resolve-Path -LiteralPath $Name).Path
    if (-not $app.Open($full, $Format, 'versionwarning:false')) { throw "Hancom could not open $Format" }
    if (-not [string]::Equals([IO.Path]::GetFullPath($app.Path), $full, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Hancom opened a different document.'
    }
}

Add-Type -Namespace ProbMaker -Name Window -MemberDefinition @'
[System.Runtime.InteropServices.DllImport("user32.dll")]
public static extern uint GetWindowThreadProcessId(IntPtr handle, out uint processId);
'@
$before = @(Get-Process -Name Hwp -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Id)
$app = $null
$window = $null
$owned = $false
try {
    $app = New-Object -ComObject HWPFrame.HwpObject
    $window = $app.XHwpWindows.Item(0)
    [uint32]$workerPid = 0
    [ProbMaker.Window]::GetWindowThreadProcessId([IntPtr]$window.WindowHandle, [ref]$workerPid) | Out-Null
    if ($workerPid -eq 0 -or $before -contains [int]$workerPid) { throw 'A separate Hancom process is required.' }
    $owned = $true
    $window.Visible = $false
    $module = if ($env:PROBMAKER_HWP_MODULE) { $env:PROBMAKER_HWP_MODULE } else { 'FilePathCheckerModuleExample' }
    if (-not $app.RegisterModule('FilePathCheckDLL', $module)) {
        throw 'Register a Hancom Automation file-access module and set PROBMAKER_HWP_MODULE to its registered name.'
    }
    foreach ($job in $jobs) {
        try {
            if ($ConvertLegacy) {
                Open-Document $job.input 'HWP'
                Save-Document 'FileSaveAs' 'HWPX' $job.output
                $app.Clear(1) | Out-Null
                Open-Document $job.output 'HWPX'
                [IO.File]::WriteAllText($job.status, 'ok', $utf8)
            } else {
                Open-Document $job.input 'HWPX'
                Save-Document 'FileSaveAs' 'HWPX' $job.normalized
                $app.Clear(1) | Out-Null
                Open-Document $job.normalized 'HWPX'
                $pages = [int]$app.PageCount
                Save-Document 'FileSaveAsPdf' 'PDF' $job.pdf
                $record = @{status='exported'; pages=$pages; version=[string]$app.Version}
                [IO.File]::WriteAllText($job.record, ($record | ConvertTo-Json), $utf8)
            }
        } catch {
            if (-not $ConvertLegacy) { throw }
            [IO.File]::WriteAllText($job.status, $_.Exception.Message, $utf8)
        } finally { $app.Clear(1) | Out-Null }
    }
} finally {
    if ($owned) { $app.Quit() | Out-Null }
    foreach ($obj in @($window, $app)) {
        if ($obj -and [Runtime.InteropServices.Marshal]::IsComObject($obj)) {
            [Runtime.InteropServices.Marshal]::FinalReleaseComObject($obj) | Out-Null
        }
    }
}
