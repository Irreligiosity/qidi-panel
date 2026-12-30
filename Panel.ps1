[CmdletBinding()]
param(
    [Parameter(Position=0)]
    [ValidateSet('Verify','Check','Install','Update','Rollback','Status','View','Enable','Stop','Start','Disable','Uninstall','Logs')]
    [string]$Action='Verify',
    [string]$Printer='',
    [string]$UserName='',
    [string]$KnownHosts='',
    [string]$IdentityFile='',
    [switch]$Interactive,
    [switch]$CarriageReady
)
# This tool only manages the QIDI Panel client. It cannot send G-code.
$ErrorActionPreference='Stop'
$release=Join-Path $PSScriptRoot 'dist\qidi-panel.pyz'
$manifest=$release+'.sha256'
$sum=(Get-FileHash -LiteralPath $release -Algorithm SHA256).Hash.ToLowerInvariant()
$expected=(Get-Content -LiteralPath $manifest -TotalCount 1).Split(' ')[0]
if($sum -cne $expected -or $sum -notmatch '^[0-9a-f]{64}$'){throw 'Local package checksum failed.'}
if($Action -eq 'Verify'){
    Write-Output "Verified local QIDI Panel package $sum"
    return
}
if($Action -eq 'Enable' -and !$CarriageReady){
    throw 'Controls remain locked until the printer is reassembled, calibrated and cleared for motion.'
}
if(!$Printer -or !$KnownHosts -or !$UserName){throw 'Specify -Printer, -UserName and -KnownHosts.'}
if($UserName -cnotmatch '^[a-z_][a-z0-9_-]{0,30}\z' -or $UserName -eq 'root'){throw 'Use the non-root print account.'}
if($Printer -notmatch '^[a-zA-Z0-9][a-zA-Z0-9.-]{0,100}\z'){throw 'Invalid printer host.'}
$known=(Resolve-Path -LiteralPath $KnownHosts).Path.Replace('\','/')
if(!(Test-Path -LiteralPath $known -PathType Leaf) -or $known -match '["%\x00-\x1F]'){throw 'Unsupported host file path.'}
$pin=& ssh-keygen.exe -F $Printer -f $known
if($LASTEXITCODE -ne 0 -or !$pin){throw 'No matching QIDI host pin. Check the printer identity first.'}
$options=@('-F','NUL','-o','StrictHostKeyChecking=yes','-o',('UserKnownHostsFile="'+$known+'"'),
           '-o','GlobalKnownHostsFile=NUL','-o','UpdateHostKeys=no','-o','ConnectTimeout=8',
           '-o','ConnectionAttempts=1','-o','ServerAliveInterval=15','-o','ServerAliveCountMax=3',
           '-o','ClearAllForwardings=yes','-o','ForwardAgent=no','-o','NumberOfPasswordPrompts=1')
if(!$Interactive){$options+=@('-o','BatchMode=yes')}
if($IdentityFile){$options+=@('-i',(Resolve-Path -LiteralPath $IdentityFile).Path,'-o','IdentitiesOnly=yes')}
$target=$UserName+'@'+$Printer
$operation=$Action.ToLowerInvariant()
if($Action -eq 'Enable'){$operation+=' --carriage-ready'}
if($Interactive){
    # An interactive login is entered directly into OpenSSH, never a script or log.
    $name='.qidi-panel-'+[Guid]::NewGuid().ToString('N')+'.pyz'
    & scp.exe @options -q $release ($target+':'+$name)
    if($LASTEXITCODE -ne 0){throw 'Panel transfer failed. No installation requested.'}
    $remote="set -eu; umask 077; trap 'unlink -- $name' EXIT; printf '%s  %s\n' $sum $name | sha256sum -c -; /usr/bin/python3 -I -B $name $operation"
    & ssh.exe @options -tt $target $remote
} else {
    # A single authenticated session. Only the checked base64 archive uses stdin.
    $remote='set -eu; umask 077; work=$(mktemp -d); cd "$work"; trap ''unlink panel.pyz; cd /; rmdir "$work"'' EXIT; tr -d "\r" | base64 -d > panel.pyz; printf "%s  panel.pyz\n" '+$sum+' | sha256sum -c -; /usr/bin/python3 -I -B panel.pyz '+$operation
    [Convert]::ToBase64String([System.IO.File]::ReadAllBytes($release)) | & ssh.exe @options -T $target $remote
}
if($LASTEXITCODE -ne 0){throw 'QIDI Panel operation did not complete. Check the output above.'}
