# Read-only MTP access to a Garmin watch via Windows' Shell (no third-party binaries,
# so Smart App Control doesn't object).
#   .\garmin-mtp.ps1 list [-Depth 3]                         # tree of the GARMIN folder
#   .\garmin-mtp.ps1 copy -Dest <dir> [-Paths Settings,Sports]  # copy folders/files out
#   .\garmin-mtp.ps1 push -Src <file> -To Apps               # send a NEW file (refuses to overwrite)
#   .\garmin-mtp.ps1 take -From Apps\SETTINGS\X.SET -Dest <dir>  # MOVE a file off the watch (kept in <dir>)
#   .\garmin-mtp.ps1 eject                                  # close the connection before unplugging (admin)
# -Unit <unit id>: which watch, when more than one Garmin device is plugged in. Garmin's
# USB serial number is the unit id in hex (e.g. USB\VID_091E&PID_xxxx\0000075BCD15 for unit id 123456789).
param(
    [Parameter(Mandatory)][ValidateSet('list', 'copy', 'push', 'take', 'eject')][string]$Action,
    [string]$Src,           # push: local file to send
    [string]$To,            # push: folder under GARMIN, e.g. Apps
    [string]$From,          # take: file under GARMIN, e.g. Apps\SETTINGS\X.SET
    [int]$Depth = 3,
    [string]$Unit,          # decimal unit id (optional)
    [string]$Dest,
    # WIFI\ is deliberately excluded (may hold saved network credentials).
    [string[]]$Paths = @('GarminDevice.xml', 'device.fit', 'Settings', 'Sports', 'MltSport', 'AB', 'Backup',
                         'Apps\OUT.BIN', 'Apps\SETTINGS', 'Express\OUT.BIN', 'ChngLog',
                         'Apps\IN.BIN', 'NewFiles')   # last two: pending changes (usually absent/empty)
)
$ErrorActionPreference = 'Stop'
# -File callers (Python) pass a list as one comma-joined string.
$Paths = @($Paths | ForEach-Object { $_ -split ',' } | Where-Object { $_ })

$UnitHex = if ($Unit) { '{0:X12}' -f [uint64]$Unit } else { $null }

function Get-GarminUsb {
    # Present Garmin USB devices (vendor 091E). MTP mode shows as class WPD.
    @(Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue | Where-Object { $_.InstanceId -match '^USB\\VID_091E&' })
}

if ($Action -eq 'eject') {
    # MTP has no "Safely Remove". Removing the device node (admin) makes Windows close
    # its MTP session and unload the driver before the cable is pulled. Replugging
    # re-detects it normally. Only the chosen watch is removed, never other devices.
    $all = Get-GarminUsb
    if (-not $all) { 'No Garmin device connected.'; return }
    $mtp = @($all | Where-Object Class -eq 'WPD')
    if ($UnitHex) {
        $ids = @($all | Where-Object { $_.InstanceId -match "\\$UnitHex$" } | ForEach-Object InstanceId)
        if (-not $ids) { throw "That watch isn't connected (other Garmin devices are)." }
    } elseif ($mtp.Count -gt 1) {
        throw "More than one Garmin device is connected ($($mtp.FriendlyName -join ', ')). Unplug the others first."
    } else {
        $ids = @($all | ForEach-Object InstanceId)
    }
    $cmd = ($ids | ForEach-Object { "pnputil /remove-device '$_'" }) -join '; '
    try {
        Start-Process powershell.exe -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList '-NoProfile', '-Command', $cmd
    } catch {
        throw "Couldn't eject: the Windows admin prompt was declined or isn't available on this account. Close any window showing the watch's files, wait a few seconds, then unplug."
    }
    $left = @(Get-GarminUsb | Where-Object { $_.InstanceId -in $ids })
    if ($left) { "Still present: $($left.FriendlyName -join ', ') - do not unplug yet." } else { "Ejected. Safe to unplug." }
    return
}

$sh = New-Object -ComObject Shell.Application
# Right after plugging in, the watch spends up to ~30 s in its start-up USB mode
# (VID_091E&PID_0003) before switching to MTP. Wait for it if it's on its way.
# Portable devices are matched by USB vendor id (091E) in their device path, so any
# Garmin model is found whatever it's called.
for ($w = 0; $w -lt 45; $w += 3) {
    $portable = @($sh.NameSpace(17).Items() | Where-Object { $_.Type -eq 'Portable Device' })
    $found = @($portable | Where-Object { $_.Path -match 'vid_091e' })
    if ($found -and $UnitHex) { $found = @($found | Where-Object { $_.Path -match "#$UnitHex#" }) }
    # Fallback (untested assumption about the Shell path above): match by model name.
    if (-not $found -and -not $UnitHex) {
        $found = @($portable | Where-Object { $_.Name -match 'Garmin|Descent|fenix|epix|MARQ|Forerunner|Venu|vivoactive|Instinct|Enduro|Approach|Edge|quatix|tactix|D2' })
    }
    if ($found) { break }
    if (-not (Get-GarminUsb)) { break }
    Start-Sleep -Seconds 3
}
if (-not $found) { throw 'No Garmin MTP device found under This PC.' }
if ($found.Count -gt 1) {
    throw "More than one Garmin device is connected ($($found.Name -join ', ')). Unplug the others first."
}
$dev = $found[0]
$storage = $dev.GetFolder.Items() | Select-Object -First 1
$garmin = $storage.GetFolder.Items() | Where-Object Name -eq 'GARMIN'
if (-not $garmin) { throw "No GARMIN folder on $($dev.Name)" }

function Show-Tree($folderItem, $indent, $level) {
    foreach ($i in $folderItem.GetFolder.Items()) {
        if ($i.IsFolder) {
            "{0}{1}\" -f $indent, $i.Name
            if ($level -lt $Depth) { Show-Tree $i ($indent + '  ') ($level + 1) }
        } else {
            "{0}{1}  ({2} B, {3})" -f $indent, $i.Name, $i.Size, $i.ModifyDate
        }
    }
}

function Find-Item($root, [string]$rel) {
    $cur = $root
    foreach ($part in $rel -split '\\') {
        $cur = $cur.GetFolder.Items() | Where-Object Name -eq $part | Select-Object -First 1
        if (-not $cur) { return $null }
    }
    $cur
}

function Copy-Out($item, [string]$target) {
    # Copies file-by-file; Shell CopyHere on MTP is async, so wait for each file.
    if ($item.IsFolder) {
        $dir = Join-Path $target $item.Name
        New-Item -ItemType Directory -Force $dir | Out-Null
        $children = @($item.GetFolder.Items())
        foreach ($c in $children) { Copy-Out $c $dir }
        # The watch can under-report a folder right after boot/update; re-list and verify.
        $want = @($item.GetFolder.Items() | Where-Object { -not $_.IsFolder } | ForEach-Object Name)
        $have = @(Get-ChildItem $dir -File | ForEach-Object Name)
        $miss = @($want | Where-Object { $_ -notin $have })
        if ($want.Count -ne @($children | Where-Object { -not $_.IsFolder }).Count) { "WARNING: $($item.Name) listing changed during copy ($($children.Count) -> $($want.Count) items)" }
        if ($miss) { "WARNING: $($item.Name) missing $($miss.Count) file(s): $($miss -join ', ')" }
    } else {
        New-Item -ItemType Directory -Force $target | Out-Null
        $out = Join-Path $target $item.Name
        # MTP copies ignore the yes-to-all flag and raise a hidden "replace?" dialog that
        # hangs the copy, so never copy over an existing file.
        if (Test-Path $out) { Remove-Item -LiteralPath $out -Force }
        $sh.NameSpace($target).CopyHere($item, 0x14)   # 0x4 no progress UI, 0x10 yes-to-all
        # MTP via Shell reports Size 0, so wait until the file exists and its length is stable.
        $t = 0; $last = -1; $stable = 0
        while ($t -lt 600 -and $stable -lt 5) {
            Start-Sleep -Milliseconds 100; $t++
            if (Test-Path $out) { $len = (Get-Item $out).Length; if ($len -eq $last -and $len -gt 0) { $stable++ } else { $stable = 0 }; $last = $len }
        }
        "copied {0} ({1} B)" -f $out, (Get-Item $out).Length
    }
}

"Device: $($dev.Name)  Storage: $($storage.Name)"
switch ($Action) {
    'list' { Show-Tree $garmin '' 1 }
    'push' {
        if (-not $Src -or -not $To) { throw 'push needs -Src and -To' }
        $file = Get-Item -LiteralPath $Src
        $dir = Find-Item $garmin $To
        if (-not $dir -or -not $dir.IsFolder) { throw "No folder GARMIN\$To on the watch" }
        if ($dir.GetFolder.Items() | Where-Object Name -eq $file.Name) {
            throw "GARMIN\$To\$($file.Name) already exists on the watch; not overwriting"
        }
        $dir.GetFolder.CopyHere($file.FullName, 0x14)
        $t = 0
        do { Start-Sleep -Milliseconds 200; $t++
             $hit = $dir.GetFolder.Items() | Where-Object Name -eq $file.Name } while (-not $hit -and $t -lt 150)
        if (-not $hit) { throw "Copy to GARMIN\$To did not appear on the watch" }
        "pushed GARMIN\$To\$($file.Name) ($($file.Length) B)"
    }
    'take' {
        # Moves one file off the watch into -Dest (an empty folder). A Shell delete on MTP
        # raises a hidden confirmation dialog, and copying over a file a hidden "replace?"
        # dialog, so replacing a file is: take the old one (kept as a backup), push the new.
        if (-not $From -or -not $Dest) { throw 'take needs -From and -Dest' }
        $it = Find-Item $garmin $From
        if (-not $it -or $it.IsFolder) { throw "No file GARMIN\$From on the watch" }
        $Dest = (New-Item -ItemType Directory -Force $Dest).FullName
        $out = Join-Path $Dest $it.Name
        if (Test-Path $out) { throw "$out already exists; not overwriting" }
        $parent = Find-Item $garmin (Split-Path $From -Parent)
        $sh.NameSpace($Dest).MoveHere($it, 0x14)
        $t = 0
        do { Start-Sleep -Milliseconds 200; $t++
             $gone = -not ($parent.GetFolder.Items() | Where-Object Name -eq $it.Name) } while (-not $gone -and $t -lt 150)
        if (-not $gone -or -not (Test-Path $out)) { throw "Moving GARMIN\$From off the watch did not finish" }
        "took GARMIN\$From -> $out ($((Get-Item $out).Length) B)"
    }
    'copy' {
        if (-not $Dest) { throw '-Dest is required for copy' }
        $Dest = (New-Item -ItemType Directory -Force $Dest).FullName
        foreach ($p in $Paths) {
            $it = Find-Item $garmin $p
            if (-not $it) { "missing: $p"; continue }
            $parent = Split-Path $p -Parent
            Copy-Out $it (Join-Path $Dest $parent)
        }
    }
}
