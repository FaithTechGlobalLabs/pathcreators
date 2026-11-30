# Creator installer for Windows (PathCreators, E06.S1; INS-01, INS-09, NFR-03).
#
#   irm @@PATHCREATORS_URL@@/api/creator/install.ps1 | iex
#
# What it does, and nothing else:
#   1. downloads SHA256SUMS and SHA256SUMS.sig from PathCreators and checks, with .NET's own
#      RSA code, that PathCreators' release key (pinned below) signed it (RSA, SHA-256,
#      PKCS#1 v1.5), and that the signed version line is the version this installer was made
#      for, so an old release can't be passed off as the current one;
#   2. downloads creator.exe for this computer and checks its SHA-256 against SHA256SUMS;
#   3. installs it as %LOCALAPPDATA%\Programs\PathCreators\creator.exe
#      (or $env:CREATOR_INSTALL_DIR\creator.exe) and adds that folder to your user PATH;
#   4. saves the PathCreators address in Creator's settings (creator config server);
#   5. runs "creator login" so you can approve this computer.
# A tampered, damaged or out-of-date download fails the check and nothing is installed.
#
# Undo: "creator uninstall" (ends the sign-in, undoes what setup changed, and removes
# Creator's folders), then delete the folder above and remove it from your user PATH
# (Settings > System > About > Advanced system settings > Environment Variables).
#
# Settings: $env:CREATOR_INSTALL_DIR, $env:PATHCREATORS_NO_LOGIN = '1' (skip step 5).
# This script never calls `exit`, which would close the window `irm | iex` runs in: a failed
# check stops it with an error message instead. Works in Windows PowerShell 5.1 and PowerShell 7.
# Function names carry a "Pc" part so none can be shadowed by a built-in alias.

& {
    $ErrorActionPreference = 'Stop'
    Set-StrictMode -Version 2.0
    $ProgressPreference = 'SilentlyContinue' # the progress bar makes downloads very slow on 5.1

    $PcDefaultUrl = '@@PATHCREATORS_URL@@'
    $PcVersion = '@@CREATOR_VERSION@@'
    # PathCreators' release signing key (RSA). Check it by hand at <server>/api/creator/signing-key.pem.
    $PcKeyModulus = '@@SIGNING_KEY_MODULUS@@'
    $PcKeyExponent = '@@SIGNING_KEY_EXPONENT@@'
    $PcOnWindows = ($env:OS -eq 'Windows_NT')

    function Stop-PcInstall([string]$Message) { throw "Creator installer: $Message" }

    function Get-PcArch {
        $a = $env:PROCESSOR_ARCHITEW6432
        if (-not $a) { $a = $env:PROCESSOR_ARCHITECTURE }
        if ($a -eq 'AMD64') { return 'amd64' }
        if ($a -eq 'ARM64') { return 'arm64' }
        Stop-PcInstall "Creator doesn't run on this processor ($a) yet."
    }

    function Save-PcFile([string]$Url, [string]$Path) {
        if ($Url -notmatch '^https://' -and $Url -notmatch '^http://(127\.0\.0\.1|localhost)[:/]') {
            Stop-PcInstall "refusing to download over an insecure connection: $Url"
        }
        try {
            Invoke-WebRequest -Uri $Url -OutFile $Path -UseBasicParsing
        } catch {
            Stop-PcInstall "couldn't download $Url. Check your internet connection. ($($_.Exception.Message))"
        }
        # Whatever a redirect served, the signature and checksum checks below cover it.
    }

    function Test-PcSignature([string]$File, [string]$SigFile) {
        $parameters = New-Object System.Security.Cryptography.RSAParameters
        $parameters.Modulus = [Convert]::FromBase64String($PcKeyModulus)
        $parameters.Exponent = [Convert]::FromBase64String($PcKeyExponent)
        $rsa = [System.Security.Cryptography.RSA]::Create()
        try {
            $rsa.ImportParameters($parameters)
            return $rsa.VerifyData(
                [IO.File]::ReadAllBytes($File),
                [IO.File]::ReadAllBytes($SigFile),
                [System.Security.Cryptography.HashAlgorithmName]::SHA256,
                [System.Security.Cryptography.RSASignaturePadding]::Pkcs1)
        } finally {
            $rsa.Dispose()
        }
    }

    function Add-PcUserPath([string]$Dir) {
        # Edit the registry value itself: [Environment]::SetEnvironmentVariable would rewrite a
        # REG_EXPAND_SZ Path as REG_SZ with every %VARIABLE% expanded.
        $key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Environment', $true)
        try {
            $current = $key.GetValue('Path', '', [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames)
            if ($null -eq $current) { $current = '' }
            if (($current -split ';') -contains $Dir) { return $false }
            $kind = [Microsoft.Win32.RegistryValueKind]::ExpandString
            if ($current -ne '' -and $key.GetValueKind('Path') -eq [Microsoft.Win32.RegistryValueKind]::String) {
                $kind = [Microsoft.Win32.RegistryValueKind]::String
            }
            $key.SetValue('Path', ($current.TrimEnd(';') + ';' + $Dir).TrimStart(';'), $kind)
        } finally {
            $key.Close()
        }
        $env:Path = "$env:Path;$Dir"
        return $true
    }

    # Always the server that made this installer: PATHCREATORS_URL is ignored, so a copied
    # command line can't point Creator at another server (R-03). Creator refuses one anyway.
    $Server = $PcDefaultUrl.TrimEnd('/')
    if ($PcVersion.StartsWith('@@') -or $PcKeyModulus.StartsWith('@@') -or $PcKeyExponent.StartsWith('@@')) {
        Stop-PcInstall 'this installer has no signing key. Download it again from your team page.'
    }
    if ($env:CREATOR_INSTALL_DIR) {
        $InstallDir = $env:CREATOR_INSTALL_DIR
    } else {
        $InstallDir = Join-Path $env:LOCALAPPDATA 'Programs\PathCreators'
    }
    $Arch = Get-PcArch
    $Base = "$Server/api/creator/download"
    try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 } catch { }

    Write-Host 'Creator installer (PathCreators)'
    Write-Host ''
    Write-Host 'This will:'
    Write-Host "  - download Creator $PcVersion for Windows ($Arch) from $Server"
    Write-Host "  - check PathCreators' signature on the checksum list, and the download's SHA-256 checksum"
    Write-Host "  - install it as $InstallDir\creator.exe and add that folder to your user PATH"
    Write-Host "  - save the PathCreators address in Creator's settings"
    Write-Host 'Nothing else on your computer changes.'
    Write-Host ''

    $Tmp = Join-Path ([IO.Path]::GetTempPath()) ('creator-install-' + [Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $Tmp | Out-Null
    try {
        $Sums = Join-Path $Tmp 'SHA256SUMS'
        Save-PcFile "$Base/SHA256SUMS" $Sums
        Save-PcFile "$Base/SHA256SUMS.sig" (Join-Path $Tmp 'SHA256SUMS.sig')
        if (-not (Test-PcSignature $Sums (Join-Path $Tmp 'SHA256SUMS.sig'))) {
            Stop-PcInstall "the checksum list is not signed by PathCreators' release key, so the download can't be trusted. Nothing was installed. Please tell an organiser."
        }
        $Lines = [IO.File]::ReadAllLines($Sums)
        $SignedVersion = ''
        if ($Lines.Count -gt 0 -and $Lines[0].StartsWith('version ')) { $SignedVersion = $Lines[0].Substring(8).Trim() }
        if ($SignedVersion -ne $PcVersion) {
            Stop-PcInstall "the server sent Creator $SignedVersion instead of $PcVersion (an old or replayed release). Nothing was installed. Please tell an organiser."
        }
        Write-Host "Checked: the checksum list for Creator $PcVersion is signed by PathCreators."

        $Name = "creator_windows_$Arch.exe"
        $Expected = $null
        foreach ($Line in ($Lines | Select-Object -Skip 1)) {
            $Parts = $Line.Trim() -split '\s+'
            if ($Parts.Count -eq 2 -and ($Parts[1] -eq $Name -or $Parts[1] -eq "*$Name")) { $Expected = $Parts[0].ToLowerInvariant(); break }
        }
        if (-not $Expected) { Stop-PcInstall "there is no Creator download for Windows ($Arch) yet. Please tell an organiser." }
        $Download = Join-Path $Tmp 'creator.exe'
        Save-PcFile "$Base/$Name" $Download
        $Actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $Download).Hash.ToLowerInvariant()
        if ($Actual -ne $Expected) {
            Stop-PcInstall 'the download does not match its checksum, so it was damaged or tampered with. Nothing was installed. Try again; if it happens again, tell an organiser.'
        }
        Write-Host 'Checked: the download matches its SHA-256 checksum.'

        New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
        $Exe = Join-Path $InstallDir 'creator.exe'
        try {
            Move-Item -Force -LiteralPath $Download -Destination $Exe
        } catch {
            Stop-PcInstall "couldn't replace $Exe. Close any window running creator, then try again."
        }
        if (-not $PcOnWindows) { & chmod 755 $Exe } # PowerShell on macOS/Linux (the test suite)
        & $Exe config server $Server | Out-Null
        if ($LASTEXITCODE -ne 0) { Stop-PcInstall 'creator was installed but could not save the PathCreators address.' }
        Write-Host "Installed: $Exe"
    } finally {
        Remove-Item -Recurse -Force -LiteralPath $Tmp -ErrorAction SilentlyContinue
    }

    if ($PcOnWindows) {
        if (Add-PcUserPath $InstallDir) { Write-Host "Added $InstallDir to your user PATH (new windows pick it up)." }
    }
    Write-Host ''
    if ([Environment]::UserInteractive -and -not $env:PATHCREATORS_NO_LOGIN) {
        Write-Host 'Now connect this computer to your team:'
        & $Exe login
        if ($LASTEXITCODE -ne 0) { Write-Host 'You can sign in later with: creator login' }
    } else {
        Write-Host 'Next: run "creator login" to connect this computer to your team.'
    }
}
