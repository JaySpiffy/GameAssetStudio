# Windows PowerShell 5.1. The UI runs slow work in a separate PowerShell runspace.
[CmdletBinding()]
param(
    [ValidateSet('Wizard','Check','Install','Start','Stop','Library')] [string]$Action = 'Wizard',
    [ValidateSet('standard','lite')] [string]$Mode = 'lite',
    [ValidateSet('starter','blackwell','none')] [string]$Pictures = 'none',
    [string]$Gpu = 'auto',
    [switch]$Animation, [switch]$Shortcuts, [object]$Queue, [object]$Cancel
)
$GpuSpecified = $PSBoundParameters.ContainsKey('Gpu')
$StudioCudaDevice = 'auto'
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$SetupFile = $PSCommandPath
$StateFile = Join-Path $Root '.env.studio'
$ModelVolume = 'game_asset_studio_models'
$Port = 8190
$Digest = [Security.Cryptography.SHA256]::Create().ComputeHash([Text.Encoding]::UTF8.GetBytes($Root.ToLowerInvariant()))
$Project = 'gas-' + [BitConverter]::ToString($Digest,0,6).Replace('-','').ToLowerInvariant()
$DockerExe = (Get-Command docker.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1).Source
$ModeFile = 'scripts/setup.compose.yml'

function Send-SetupProgress([string]$Message) {
    if ($Queue) { $Queue.Enqueue($Message) } else { Write-Host $Message }
}

function Invoke-SetupTool([string]$Exe, [string[]]$Arguments, [switch]$Stream) {
    # No shell and no concatenated command lines from the install path or user input.
    if ($Cancel -and $Cancel.IsCancellationRequested) { throw 'Stopped after the last step. Run setup again to continue.' }
    if (!$Exe) { throw 'Install Docker Desktop, then open it and wait for the engine to start.' }
    $info = New-Object Diagnostics.ProcessStartInfo
    $info.FileName = $Exe
    $info.WorkingDirectory = $Root
    $info.Arguments = ($Arguments | ForEach-Object {
        if ($_ -match '["\r\n]') { throw 'Unexpected command argument.' }
        '"' + $_ + '"'
    }) -join ' '
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $info.StandardOutputEncoding = [Text.Encoding]::UTF8
    $info.StandardErrorEncoding = [Text.Encoding]::UTF8
    foreach ($key in 'COMPOSE_FILE','COMPOSE_PROFILES','COMPOSE_ENV_FILES') { $info.EnvironmentVariables.Remove($key) }
    $info.EnvironmentVariables['COMPOSE_PROJECT_NAME'] = $Project
    $info.EnvironmentVariables['COMPOSE_PROFILES'] = ''
    $info.EnvironmentVariables['COMPOSE_PROGRESS'] = 'plain'
    $info.EnvironmentVariables['GAS_SETUP_CPUS'] = [string]$EngineCpus
    $info.EnvironmentVariables['STUDIO_CUDA_DEVICE'] = $StudioCudaDevice
    $proc = New-Object Diagnostics.Process
    $proc.StartInfo = $info
    try {
        [void]$proc.Start()
        $stdout = New-Object Text.StringBuilder
        $stderr = New-Object Text.StringBuilder
        $readers = @($proc.StandardOutput,$proc.StandardError)
        $tasks = @($readers[0].ReadLineAsync(),$readers[1].ReadLineAsync())
        $watch = [Diagnostics.Stopwatch]::StartNew()
        while ($tasks[0] -or $tasks[1]) {
            $idle = $true
            foreach ($i in 0,1) {
                if (!$tasks[$i] -or !$tasks[$i].IsCompleted) { continue }
                $idle = $false
                $line = $tasks[$i].GetAwaiter().GetResult()
                if ($null -eq $line) { $tasks[$i] = $null; continue }
                $tasks[$i] = $readers[$i].ReadLineAsync()
                if ($Stream -and $line.Trim()) { Send-SetupProgress $line }
                if (!$Stream -and !$i) { [void]$stdout.AppendLine($line) }
                if ($i) {
                    if ($stderr.Length -gt 4096) { [void]$stderr.Clear() }
                    [void]$stderr.AppendLine($line)
                }
            }
            if (!$Stream -and $watch.Elapsed.TotalSeconds -gt 25) {
                if (!$proc.HasExited) { $proc.Kill() }
                throw 'The PC check timed out. Check Docker Desktop and retry.'
            }
            if ($idle) { Start-Sleep -Milliseconds 25 }
        }
        $proc.WaitForExit()
        if ($proc.ExitCode -ne 0) {
            $detail = ($stderr.ToString().Trim() -split '\r?\n' | Select-Object -Last 3) -join ' '
            throw "Command failed ($($proc.ExitCode)). $detail"
        }
        if (!$Stream) { return $stdout.ToString().Trim() }
    } finally { $proc.Dispose() }
}

function Get-StudioVersion {
    $runtime = Join-Path $Root 'studio_runtime/runtime_diagnostics.py'
    $line = Select-String -LiteralPath $runtime -Pattern '^RELEASE_VERSION\s*=\s*"([0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.-]+)?)"\s*$'
    if (@($line).Count -ne 1) { throw 'Missing Studio version. Extract the complete Community ZIP again.' }
    return $line.Matches[0].Groups[1].Value
}

function Get-MemoryAdvice($Facts, [string]$SelectedMode) {
    # Recommendations for the shared engine. Container limits are ceilings.
    $goal = if ($SelectedMode -eq 'lite') { 16 } else { 32 }
    if ($Facts.DockerBytes -gt 0 -and $Facts.DockerBytes -lt ($goal * 1GB)) {
        $actual = [math]::Floor($Facts.DockerBytes / 1GB * 10) / 10
        "Docker has $actual GiB. We recommend $goal GiB for $SelectedMode. You can continue, but large jobs may fail. For WSL 2, see the README for how to increase memory in %UserProfile%\.wslconfig. Leave RAM for Windows."
    }
    if ($SelectedMode -eq 'standard' -and $Facts.SystemGiB -gt 0 -and $Facts.SystemGiB -lt 62) {
        'Standard works best with 64 GB system RAM. Consider Lite on this PC.'
    }
}

function Get-StudioMode([int]$VramMB, [double]$RamGiB) {
    # Drivers and Windows reserve a small part of nominal board and system RAM.
    if ($VramMB -ge 15872 -and $RamGiB -ge 62) { return 'standard' }
    return 'lite'
}

function ConvertFrom-StudioGpuList([string]$Text) {
    foreach ($line in ($Text -split '\r?\n')) {
        if (!$line.Trim()) { continue }
        $f = $line -split ',\s*'
        if ($f.Count -ne 6 -or $f[0].Trim() -notmatch '^\d+$' -or $f[3] -notmatch '^\d+$' -or
            $f[4] -notmatch '^\d+\.' -or $f[5] -notmatch '^\d+\.\d+$') { continue }
        $cap = [version]$f[5]
        $compatible = [int]$f[3] -ge 11776 -and [int]$f[4].Split('.')[0] -ge 580 -and $cap -ge [version]'7.5'
        $key = if ($f[1] -match '^GPU-[a-z0-9-]+$') { $f[1] } else { $f[0].Trim() }
        [pscustomobject]@{ Index=[int]$f[0]; Device=$key; Name=$f[2]; VramMB=[int]$f[3]
            Driver=$f[4]; Capability=$cap; Compatible=$compatible
            Label="GPU $($f[0])  /  $($f[2])  /  $($f[3]) MiB" }
    }
}

function Select-StudioGpu($Cards, [string]$Choice) {
    if ($Choice -eq 'auto') {
        $card = $Cards | Where-Object Compatible | Sort-Object @{Expression='VramMB';Descending=$true},
            @{Expression='Capability';Descending=$true}, Index | Select-Object -First 1
    } else {
        $card = $Cards | Where-Object { $_.Device -eq $Choice -or [string]$_.Index -eq $Choice } | Select-Object -First 1
        if (!$card) { throw "GPU '$Choice' was not detected. Choose auto, an index or a GPU UUID." }
    }
    if (!$card -or !$card.Compatible) {
        throw 'Select an NVIDIA GPU with 12 GB or more VRAM, compute capability 7.5 or higher and driver 580 or newer.'
    }
    return $card
}

function Set-StudioGpuChoice($Facts, $Card) {
    $Facts.VramMB = $Card.VramMB
    $Facts.Mode = if ($Facts.Saved) { $Facts.Saved.mode } else { Get-StudioMode $Card.VramMB $Facts.SystemGiB }
    $Facts.Pack = if ($Card.Capability.Major -ge 12) { 'blackwell' } else { 'starter' }
    $Facts.SelectedGpu = $Card
}

function Save-StudioState($SelectedMode, $Device) {
    $record = @{project=$Project;mode=$SelectedMode;STUDIO_CUDA_DEVICE=$Device} | ConvertTo-Json -Compress
    $tmp = "$StateFile.$([guid]::NewGuid()).tmp"
    try {
        [IO.File]::WriteAllBytes($tmp,[Text.Encoding]::UTF8.GetBytes($record))
        if ([IO.File]::Exists($StateFile)) { [IO.File]::Replace($tmp,$StateFile,"$tmp.bak") }
        else { [IO.File]::Move($tmp,$StateFile) }
    } finally {
        [IO.File]::Delete($tmp)
        [IO.File]::Delete("$tmp.bak")
    }
}

function Get-StudioPacks([string]$PicturePack, [bool]$WithAnimation) {
    if ($PicturePack -in @('starter','blackwell')) { $PicturePack }
    elseif ($PicturePack -ne 'none') { throw 'Unknown image pack.' }
    if ($WithAnimation) { 'anim' }
}

function Get-StoragePlan([string]$SelectedMode, [string[]]$Packs) {
    # Upper estimates for new installs. Pack totals are checked against the model catalogue in tests.
    $bytes = @{starter=39302374490L;blackwell=36440911774L;anim=38033162727L}
    $modelSize = 0L
    foreach ($pack in $Packs) { $modelSize += $bytes[$pack] }
    $buildGB = if ($SelectedMode -eq 'standard') { 85 } else { 30 }
    [pscustomobject]@{ ModelsGB=[math]::Round($modelSize/1e9,1); RecommendedGB=$buildGB + [math]::Ceiling($modelSize/1e9) }
}

function Get-StudioState {
    if (!(Test-Path -LiteralPath $StateFile)) { return }
    $data = (Get-Content -LiteralPath $StateFile -Raw | ConvertFrom-Json)
    if ($data.project -ne $Project -or $data.mode -notin @('standard','lite')) {
        throw 'This folder was moved or its setup record changed. Use the original folder or a fresh extraction.'
    }
    return $data
}

function Get-DockerStorage {
    $folder = $env:LOCALAPPDATA
    $settings = Join-Path $env:APPDATA 'Docker\settings-store.json'
    if (Test-Path -LiteralPath $settings) {
        try {
            $data = (Get-Content -LiteralPath $settings -Raw | ConvertFrom-Json).dataFolder
            if ($data -and $data -match '^[A-Za-z]:\\') { $folder = $data }
        } catch { }
    }
    $drive = New-Object IO.DriveInfo([IO.Path]::GetPathRoot($folder))
    [pscustomobject]@{ Drive=$drive.Name; GB=[math]::Floor($drive.AvailableFreeSpace / 1e9) }
}

function Get-SetupContainers {
    $ids = Invoke-SetupTool $DockerExe @('ps','-aq','--filter',"label=com.docker.compose.project=$Project")
    if ($ids) {
        foreach ($id in $ids.Split("`n")) {
            $item = (Invoke-SetupTool $DockerExe @('inspect',$id.Trim()) | ConvertFrom-Json)[0]
            $labels = $item.Config.Labels
            if ($labels.'com.docker.compose.project.working_dir' -ne $Root -or
                $labels.'com.docker.compose.service' -notin @('studio-ui','comfyui','studio-audio')) {
                throw 'This Docker project belongs to another folder. Leave that installation intact and extract to a new folder.'
            }
            $item
        }
    }
}

function Confirm-LocalEngine {
    if ($env:DOCKER_HOST -and $env:DOCKER_HOST -notlike 'npipe:*') { throw 'Select the local Docker Desktop engine.' }
    $endpoint = Invoke-SetupTool $DockerExe @('context','inspect','--format','{{.Endpoints.docker.Host}}')
    if ($endpoint -notlike 'npipe:*') { throw 'Switch to the local Docker Desktop context.' }
}

function Get-SetupChecks {
    $problems = New-Object 'Collections.Generic.List[string]'
    $rows = New-Object 'Collections.Generic.List[string]'
    $ram = 0; $vram = 0; $cc = 0; $cpus = 0; $disk = $null; $saved = $null
    try {
        $os = Get-CimInstance Win32_OperatingSystem
        $ram = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB,1)
        $rows.Add("$($os.Caption)  /  $ram GB RAM")
        if ([int]$os.BuildNumber -lt 19045 -or ![Environment]::Is64BitOperatingSystem) { $problems.Add('Update Windows to a 64-bit version supported by Docker Desktop.') }
        if ($ram -lt 15) { $problems.Add('Local generation needs at least 16 GB of system RAM. See Remote mode in README.md.') }
    } catch { $problems.Add('Windows could not report the OS version or installed memory.') }
    $cards = @()
    $card = $null
    try {
        $smi = (Get-Command nvidia-smi.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
        $cards = @(ConvertFrom-StudioGpuList (Invoke-SetupTool $smi @('--query-gpu=index,uuid,name,memory.total,driver_version,compute_cap','--format=csv,noheader,nounits')))
        $card = Select-StudioGpu $cards $Gpu
        $vram = $card.VramMB
        $cc = $card.Capability.Major
        $rows.Add("$($card.Label)  /  driver $($card.Driver)")
    } catch { $problems.Add("GPU check failed. $($_.Exception.Message)") }
    try {
        $disk = Get-DockerStorage
        $rows.Add("$($disk.GB) GB free on $($disk.Drive) (estimated Docker storage drive)")
    } catch { $problems.Add('Could not check free disk space. Check the Docker Desktop data location.') }
    try { $saved = Get-StudioState } catch { $problems.Add($_.Exception.Message) }
    $recommended = Get-StudioMode $vram $ram
    if ($saved) { $recommended = $saved.mode }
    $occupied = @()
    $hasVolume = $false
    $dockerBytes = 0L
    if (!$DockerExe) { $problems.Add('Install Docker Desktop with the WSL 2 engine, then open it.') }
    else {
        try {
            Confirm-LocalEngine
            try { $engine = (Invoke-SetupTool $DockerExe @('info','--format','{{.OSType}}|{{.MemTotal}}|{{.NCPU}}')) -split '\|' }
            catch { throw 'Open Docker Desktop, wait for the engine to start, then check again.' }
            if ($engine[0] -ne 'linux') { throw 'Switch Docker Desktop to Linux containers.' }
            $dockerBytes = [long]$engine[1]
            $cpus = [int]$engine[2]
            if ($cpus -lt 4) { $problems.Add('Allow at least four CPU cores in Docker Desktop.') }
            $compose = Invoke-SetupTool $DockerExe @('compose','version','--short')
            $rows.Add("Docker Desktop  /  Compose $compose  /  $([math]::Round([double]$engine[1]/1GB,1)) GiB available to Docker")
            $hasVolume = [bool](Invoke-SetupTool $DockerExe @('volume','ls','-q','--filter',"name=^$ModelVolume$"))
            $ownedPorts = @()
            foreach ($item in @(Get-SetupContainers)) {
                if (!$saved) { throw 'Existing Docker project found without its setup record. Restore the original setup folder.' }
                if ($item.State.Running) {
                    foreach ($binding in $item.NetworkSettings.Ports.PSObject.Properties) {
                        foreach ($entry in $binding.Value) { if ($entry.HostPort) { $ownedPorts += [int]$entry.HostPort } }
                    }
                }
            }
            $listeners = [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
            $occupied = @($listeners.Port | Where-Object { $_ -notin $ownedPorts } | Select-Object -Unique)
        } catch { $problems.Add($_.Exception.Message) }
    }
    try {
        $expected = Get-StudioVersion
        if (!(Select-String -LiteralPath (Join-Path $Root 'studio_ui/index.html') -Pattern ("<title>[^<]*Community " + [regex]::Escape($expected) + "(?: |</title>)") -Quiet)) {
            $problems.Add('Studio files do not match. Run Setup from a fresh extraction of the Community ZIP.')
        }
    } catch { $problems.Add($_.Exception.Message) }
    $pack = if ($cc -ge 12) { 'blackwell' } else { 'starter' }
    [pscustomobject]@{ Gpus=$cards; SelectedGpu=$card; Rows=$rows.ToArray(); Problems=$problems.ToArray(); Mode=$recommended; Saved=$saved
        DockerBytes=$dockerBytes; SystemGiB=$ram; VramMB=$vram
        Pack=$pack; Disk=$disk; Cpus=$cpus; Occupied=$occupied; ExistingModels=$hasVolume }
}

function Get-InstallProblems($Facts, [string]$SelectedMode, [string[]]$Packs) {
    foreach ($problem in $Facts.Problems) { $problem }
    if ($Facts.Saved -and $Facts.Saved.mode -ne $SelectedMode) {
        'This folder already has a different setup mode. Use a fresh extraction to change mode.'
    }
    if ($SelectedMode -eq 'standard' -and $Facts.VramMB -gt 0 -and $Facts.VramMB -lt 15872) {
        'Use Lite on this PC. Standard needs a 16 GB GPU.'
    }
    if ('blackwell' -in $Packs -and $Facts.Pack -ne 'blackwell') {
        'Select the Starter image pack for this GPU.'
    }
    $ports = @(($Port - 2),$Port)
    if ($SelectedMode -eq 'standard') { $ports += $Port + 2 }
    $used = @($ports | Where-Object { $_ -in $Facts.Occupied })
    if ($used.Count) { "Port(s) $($used -join ', ') in use. Close the other Studio or application first, then check again." }
}

function Get-ComposeOptions([string]$SelectedMode) {
    $options = @('compose','-p',$Project,'-f','docker-compose.yml')
    if ($SelectedMode -eq 'lite') { $options += @('-f','docker-compose.lite.yml') }
    $options + @('-f',$ModeFile)
}

function Confirm-StudioConfig([string[]]$Options, [string]$SelectedMode) {
    $config = Invoke-SetupTool $DockerExe ($Options + @('config','--format','json')) | ConvertFrom-Json
    $expected = @('comfyui','studio-ui')
    if ($SelectedMode -eq 'standard') { $expected += 'studio-audio' }
    $offset = @{comfyui=-2;'studio-ui'=0;'studio-audio'=2}
    if ($config.name -ne $Project -or $config.volumes.game_asset_studio_models.name -ne $ModelVolume -or
        @(Compare-Object @($config.services.PSObject.Properties.Name) $expected).Count) {
        throw 'The Docker services differ from this setup. Use the original Community files in a new folder.'
    }
    foreach ($name in $expected) {
        $service = $config.services.$name
        $published = @($service.ports)
        if ($service.container_name -notlike "$Project-*" -or $service.image -notlike "$Project-*" -or
            $service.environment.STUDIO_CUDA_DEVICE -ne $StudioCudaDevice -or
            $service.environment.CUDA_DEVICE_ORDER -ne 'PCI_BUS_ID' -or
            $service.deploy.resources.reservations.devices[0].count -notin @('all','-1') -or
            ($service.entrypoint -join ' ') -ne 'python3 -m studio_runtime.gpu_select --exec' -or
            $published.Count -ne 1 -or $published[0].host_ip -ne '127.0.0.1' -or
            [int]$published[0].published -ne ($Port + $offset[$name])) {
            throw "Unexpected settings for $name. Use a fresh extraction of the Community ZIP."
        }
    }
}

function New-StudioShortcuts {
    param([string]$Desktop = [Environment]::GetFolderPath('DesktopDirectory'))
    $shell = New-Object -ComObject WScript.Shell
    foreach ($verb in 'Start','Stop') {
        $target = Join-Path $Root "$verb-Studio.cmd"
        $link = Join-Path $Desktop "$verb Spiffy Asset Studio.lnk"
        if (Test-Path -LiteralPath $link) {
            Send-SetupProgress "Kept existing desktop shortcut $link"
            continue
        }
        # Upgrade only a shortcut created by this wizard for this exact folder.
        # Never overwrite another install's shortcut or a customised launcher.
        $legacy = Join-Path $Desktop "$verb Game Asset Studio.lnk"
        if (Test-Path -LiteralPath $legacy -PathType Leaf) {
            $previous = $shell.CreateShortcut($legacy)
            if ($previous.TargetPath -eq $target -and $previous.WorkingDirectory -eq $Root -and
                $previous.Description -eq "$verb Game Asset Studio Community" -and !$previous.Arguments) {
                Rename-Item -LiteralPath $legacy -NewName ([IO.Path]::GetFileName($link)) -ErrorAction Stop
            }
        }
        $shortcut = $shell.CreateShortcut($link)
        $shortcut.TargetPath = $target
        $shortcut.WorkingDirectory = $Root
        $shortcut.Description = "$verb Spiffy Asset Studio Community"
        $shortcut.Save()
    }
}

function Wait-Studio([string]$SelectedMode) {
    $link = "http://127.0.0.1:$Port"
    $expected = Get-StudioVersion
    for ($attempt=0; $attempt -lt 90; $attempt++) {
        try {
            $state = Invoke-RestMethod "$link/api/state" -TimeoutSec 5 -UseBasicParsing
            if ($state.release_version -eq $expected -and $state.comfy.ws_connected) {
                if ($SelectedMode -eq 'lite' -or (Invoke-RestMethod "$link/api/audio/status" -TimeoutSec 5 -UseBasicParsing).reachable) {
                    return $link
                }
            }
        } catch { }
        Start-Sleep -Seconds 2
    }
    throw 'Studio has not connected to all its services. Check Docker Desktop for errors, then retry Start-Studio.cmd.'
}

function Start-StudioSetup {
    $lock = New-Object Threading.Mutex($false,"Local\GameAssetStudio-$Project")
    $acquired = $false
    try {
        try { $acquired = $lock.WaitOne(0) } catch [Threading.AbandonedMutexException] { $acquired = $true }
        if (!$acquired) { throw 'Setup or a launcher is already running for this folder.' }
        $saved = Get-StudioState
        $selected = $Mode
        if ($Action -in 'Start','Stop') {
            if (!$saved) { throw 'Run Setup Spiffy Asset Studio.cmd first.' }
            $selected = $saved.mode
        }
        if (!$GpuSpecified -and $saved.STUDIO_CUDA_DEVICE) { $Gpu = $saved.STUDIO_CUDA_DEVICE }
        $options = @(Get-ComposeOptions $selected)
        if ($Action -eq 'Stop') {
            Confirm-LocalEngine
            $EngineCpus = 4
            $items = @(Get-SetupContainers)
            if ($items.Count) {
                Send-SetupProgress 'Stopping only this installation...'
                Invoke-SetupTool $DockerExe (@('stop') + @($items.Id)) -Stream
            }
            return
        }
        Send-SetupProgress 'Checking hardware, Docker and local ports...'
        $facts = Get-SetupChecks
        foreach ($message in @(Get-MemoryAdvice $facts $selected)) { Send-SetupProgress $message }
        $packs = @(Get-StudioPacks $Pictures $Animation.IsPresent)
        $problems = @(Get-InstallProblems $facts $selected $packs)
        if ($problems.Count) { throw ($problems -join ' ') }
        $limit = if ($selected -eq 'standard') { 10 } else { 6 }
        $EngineCpus = [Math]::Min([int]$facts.Cpus,[int]$limit)
        # Resolve the host index once. All containers receive the same stable physical UUID.
        $StudioCudaDevice = $facts.SelectedGpu.Device
        Confirm-StudioConfig $options $selected
        if ($Action -eq 'Install') {
            $plan = Get-StoragePlan $selected $packs
            if (!$facts.ExistingModels -and $facts.Disk.GB -lt $plan.RecommendedGB) {
                throw "Allow about $($plan.RecommendedGB) GB free for a fresh installation. Try Lite or install the models later."
            }
            if (!$facts.ExistingModels) {
                [void](Invoke-SetupTool $DockerExe @('volume','create',$ModelVolume))
            }
            foreach ($service in @('comfyui','studio-audio')) {
                if ($service -eq 'studio-audio' -and $selected -eq 'lite') { continue }
                Send-SetupProgress "Building $service. The first build can take several minutes..."
                Invoke-SetupTool $DockerExe ($options + @('build',$service)) -Stream
            }
            Send-SetupProgress 'Checking NVIDIA GPU access inside Docker...'
            $runner = $options + @('run','--rm','--no-deps','-T','--pull','never','studio-ui','python3','-u')
            Invoke-SetupTool $DockerExe ($runner + @('-c',"import torch; assert torch.cuda.is_available(), 'Docker cannot access the NVIDIA GPU. Check WSL 2 and your driver.'; assert torch.cuda.device_count()==1, 'Expected exactly one visible CUDA GPU'; print(torch.cuda.get_device_name(0))")) -Stream
            foreach ($pack in $packs) {
                Send-SetupProgress "Checking existing models and downloading missing files for $pack..."
                $download = $runner + @('/workspace/scripts/download_models.py','--models-dir','/workspace/models','--preset',$pack)
                Invoke-SetupTool $DockerExe $download -Stream
                Send-SetupProgress "Verifying model sizes and SHA-256 for $pack..."
                Invoke-SetupTool $DockerExe ($download + @('--verify-only')) -Stream
            }
        } elseif (!$facts.ExistingModels) { throw 'Model storage is missing. Run Setup Spiffy Asset Studio.cmd to repair the installation.' }
        $preference = if ($Gpu -eq 'auto') { 'auto' } else { $StudioCudaDevice }
        if (!$saved -or $saved.STUDIO_CUDA_DEVICE -ne $preference) { Save-StudioState $selected $preference }
        Send-SetupProgress 'Starting your local Studio...'
        Invoke-SetupTool $DockerExe ($options + @('up','-d','--no-build','--pull','never')) -Stream
        Send-SetupProgress 'Waiting for Studio and the generation engine...'
        $url = Wait-Studio $selected
        $warning = ''
        if ($Shortcuts) {
            try { New-StudioShortcuts }
            catch { $warning = 'Desktop shortcuts could not be created. Use Start-Studio.cmd and Stop-Studio.cmd in this folder.' }
        }
        [pscustomobject]@{ URL=$url; Warning=$warning }
    } finally {
        if ($acquired) { $lock.ReleaseMutex() }
        $lock.Dispose()
    }
}

function New-SetupWindow {
    Add-Type -AssemblyName PresentationFramework
    $markup = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'setup_window.xaml'))
    [Windows.Markup.XamlReader]::Parse($markup)
}

function Show-SetupWindow {
    $window = New-SetupWindow
    $ui = @{ Page='Check'; Timer=New-Object Windows.Threading.DispatcherTimer }
    foreach ($key in 'PC','TitleText','Subtitle','Progress','Scroll','Issue','Advice','Next','Back','Again',
        'GpuChoice','ModeChoice','PackChoice','Wan','Links','Status','Log','Result','DockerHelp','NvidiaHelp','Readme',
        'CheckPage','ChoosePage','RunPage','DonePage','Disk','Totals') {
        $ui[$key] = $window.FindName($key)
    }
    function Set-Page($PageName,$Heading,$Description,$Forward,$Previous) {
        $ui.Page = $PageName
        foreach ($name in 'Check','Choose','Run','Done') {
            $ui[$name+'Page'].Visibility = if ($name -eq $PageName) { 'Visible' } else { 'Collapsed' }
        }
        $ui.Progress.IsIndeterminate = $false
        $ui.Progress.Value = @{Check=25;Choose=50;Run=75;Done=100}[$PageName]
        $ui.TitleText.Text = $Heading
        $ui.Subtitle.Text = $Description
        $ui.Issue.Text = ''
        $ui.Next.Content = $Forward
        $ui.Back.Content = $Previous
        $ui.Next.IsEnabled = $true
        $ui.Back.IsEnabled = $true
        $ui.Again.Visibility = 'Collapsed'
        $ui.Scroll.ScrollToTop()
    }
    function Update-Selection {
        if ($ui.Page -ne 'Choose') { return }
        $ui.Selected = @('standard','lite')[$ui.ModeChoice.SelectedIndex]
        $ui.Pictures = @('starter','blackwell','none')[$ui.PackChoice.SelectedIndex]
        $packs = @(Get-StudioPacks $ui.Pictures $ui.Wan.IsChecked)
        $plan = Get-StoragePlan $ui.Selected $packs
        $ui.Totals.Text = "Up to $($plan.ModelsGB) GB of models  /  Allow $($plan.RecommendedGB) GB for a fresh install"
        $ui.Disk.Text = "$($ui.Facts.Disk.GB) GB available on $($ui.Facts.Disk.Drive.TrimEnd('\')). Check Docker Desktop if its storage is on another drive."
        if ($ui.Facts.ExistingModels) { $ui.Disk.Text += ' Setup will reuse the shared Studio model volume.' }
        if (!$packs.Count) { $ui.Disk.Text += ' A new installation without models cannot generate images yet.' }
        $bad = @(Get-InstallProblems $ui.Facts $ui.Selected $packs)
        if ($ui.Facts.Disk.GB -lt $plan.RecommendedGB) {
            if (!$ui.Facts.ExistingModels) { $bad += 'Free more space, choose Lite or install models later.' }
            else { $ui.Disk.Text += ' Space is below the fresh install estimate. Check the size of missing models first.' }
        }
        $warnings = @(Get-MemoryAdvice $ui.Facts $ui.Selected)
        $ui.Issue.Text = ($bad + $warnings) -join [Environment]::NewLine
        $ui.Next.IsEnabled = !$bad.Count
    }
    function Show-CheckResult {
        Set-Page 'Check' 'Check this PC' 'Step 1 of 3   /   Local generation on Windows' 'Choose setup' 'Close'
        $ui.Again.Visibility = 'Visible'
        $ui.PC.Text = $ui.Facts.Rows -join [Environment]::NewLine
        $ui.GpuChoice.Items.Clear()
        if ($ui.Facts.SelectedGpu) {
            $best = Select-StudioGpu $ui.Facts.Gpus 'auto'
            [void]$ui.GpuChoice.Items.Add("Auto  /  $($best.Label)")
            $ui.Devices = @($best) + @($ui.Facts.Gpus | Where-Object Compatible)
            $index = 0
            $pick = if (!$GpuSpecified -and $ui.Facts.Saved.STUDIO_CUDA_DEVICE) { $ui.Facts.Saved.STUDIO_CUDA_DEVICE } else { $Gpu }
            for ($i=1; $i -lt $ui.Devices.Count; $i++) {
                $card = $ui.Devices[$i]
                [void]$ui.GpuChoice.Items.Add($card.Label)
                if ($pick -in @($card.Device,[string]$card.Index)) { $index = $i }
            }
            $ui.GpuChoice.SelectedIndex = $index
            Set-StudioGpuChoice $ui.Facts $ui.Devices[$index]
        }
        $recommended = $ui.Facts.Mode
        $ui.Advice.Text = "Recommended for this PC  /  $recommended mode and the $($ui.Facts.Pack) image pack"
        if ($ui.Facts.Saved) { $ui.Advice.Text = "This folder uses $recommended mode. You can add models or repair setup." }
        $bad = @(Get-InstallProblems $ui.Facts $recommended @())
        if ($bad.Count) {
            $ui.Advice.Text = 'Needs attention before setup'
            $ui.Issue.Text = $bad -join [Environment]::NewLine
            $ui.Next.IsEnabled = !$ui.Facts.Saved -and $recommended -eq 'standard' -and !(Get-InstallProblems $ui.Facts 'lite' @())
            if ($ui.Facts.Saved -and $recommended -eq 'standard' -and $ui.Facts.VramMB -lt 15872 -and $best.VramMB -ge 15872) {
                $ui.Next.IsEnabled = $true
                $ui.Advice.Text = 'Choose a GPU with at least 16 GB for this Standard installation.'
            } elseif ($ui.Next.IsEnabled) {
                $ui.Advice.Text = 'Only Lite is available while the audio port is busy.'
                $recommended = 'lite'
            }
        }
        $ui.ModeChoice.SelectedIndex = [int]($recommended -eq 'lite')
        $ui.ModeChoice.IsEnabled = !$ui.Facts.Saved
        $ui.PackChoice.SelectedIndex = [int]($ui.Facts.Pack -eq 'blackwell')
    }
    function Start-SetupWorker([string]$Kind) {
        if ($Kind -eq 'Check') {
            Set-Page 'Check' 'Check this PC' 'Step 1 of 3   /   Looking for your GPU and Docker Desktop' 'Checking...' 'Close'
            $ui.PC.Text = 'Checking hardware, storage and local ports...'
            $ui.Advice.Text = ''
        } else {
            Set-Page 'Run' 'Setting up Studio' 'Step 3 of 3   /   Keep this window open. The first build and downloads can take a while.' 'Working...' 'Stop after step'
            $ui.Log.Clear()
            $ui.Status.Text = 'Preparing the installation...'
        }
        $ui.Progress.IsIndeterminate = $true
        $ui.Next.IsEnabled = $false
        $ui.Back.IsEnabled = $Kind -eq 'Install'
        $ui.Messages = New-Object 'Collections.Concurrent.ConcurrentQueue[string]'
        $ui.Cancel = New-Object Threading.CancellationTokenSource
        $ui.Task = [PowerShell]::Create()
        [void]$ui.Task.AddCommand($SetupFile).AddParameter('Action',$Kind).AddParameter('Queue',$ui.Messages).AddParameter('Cancel',$ui.Cancel)
        if ($Kind -eq 'Check' -and $GpuSpecified) { [void]$ui.Task.AddParameter('Gpu',$Gpu) }
        if ($Kind -eq 'Install') {
            $choice = if ($ui.GpuChoice.SelectedIndex -eq 0) { 'auto' } else { $ui.Facts.SelectedGpu.Device }
            [void]$ui.Task.AddParameter('Gpu',$choice)
            [void]$ui.Task.AddParameter('Mode',$ui.Selected).AddParameter('Pictures',$ui.Pictures).AddParameter('Animation',$ui.Wan.IsChecked).AddParameter('Shortcuts',$ui.Links.IsChecked)
        }
        $ui.Handle = $ui.Task.BeginInvoke()
        $ui.Timer.Start()
    }
    $ui.Timer.Interval = [TimeSpan]::FromMilliseconds(180)
    $ui.Timer.Add_Tick({
        $line = ''
        $buffer = New-Object Text.StringBuilder
        while ($ui.Messages.TryDequeue([ref]$line)) {
            if ($line -match '^(Checking|Building|Starting|Waiting|Verifying|Kept existing) ') { $ui.Status.Text = $line }
            [void]$buffer.AppendLine($line)
        }
        if ($buffer.Length) {
            $ui.Log.AppendText($buffer.ToString())
            if ($ui.Log.Text.Length -gt 36000) { $ui.Log.Text = $ui.Log.Text.Substring($ui.Log.Text.Length-24000) }
            $ui.Log.ScrollToEnd()
        }
        if (!$ui.Handle.IsCompleted) { return }
        $ui.Timer.Stop()
        $ui.Progress.IsIndeterminate = $false
        try {
            $result = @($ui.Task.EndInvoke($ui.Handle))
            if ($ui.Task.HadErrors) { throw $ui.Task.Streams.Error[0] }
            if (!$result.Count) { throw 'Setup returned no information. Please check again.' }
            if ($ui.Page -eq 'Check') {
                $ui.Facts = $result[-1]
                Show-CheckResult
            } else {
                $ui.Url = $result[-1].URL
                Set-Page 'Done' 'Your Studio is ready' 'Setup completed' 'Open Studio' 'Close'
                $ui.Result.Text = "Open $($ui.Url) to get started. Use Setup Diagnostics in Studio to review installed models. " + $result[-1].Warning
                try { Start-Process -FilePath $ui.Url } catch { $ui.Issue.Text = 'Copy the local address above into your browser.' }
            }
        } catch {
            $ui.Next.Content = 'Check again'
            $ui.Next.IsEnabled = $true
            $ui.Back.Content = 'Close'
            $ui.Back.IsEnabled = $true
            $ui.TitleText.Text = 'Setup paused'
            $ui.Status.Text = 'Review the last step below.'
            $ui.Issue.Text = $_.Exception.GetBaseException().Message
            $ui.Scroll.ScrollToBottom()
            $ui.Page = 'Failed'
        } finally {
            $ui.Task.Dispose()
            $ui.Cancel.Dispose()
            $ui.Handle = $null
        }
    })
    $ui.Next.Add_Click({
        switch ($ui.Page) {
            'Check' {
                Set-Page 'Choose' 'Choose your setup' 'Step 2 of 3   /   Review the downloads before installing' 'Install Studio' 'Back'
                Update-Selection
            }
            'Choose' { Start-SetupWorker 'Install' }
            'Failed' { Start-SetupWorker 'Check' }
            'Done' { Start-Process -FilePath $ui.Url }
        }
    })
    $ui.Back.Add_Click({
        if ($ui.Page -eq 'Choose') { Show-CheckResult }
        elseif ($ui.Page -eq 'Run') {
            $ui.Cancel.Cancel()
            $ui.Back.IsEnabled = $false
            $ui.Issue.Text = 'Finishing the current Docker command before stopping. Downloaded files will be kept.'
        } else { $window.Close() }
    })
    $window.Add_Closing({
        if ($ui.Handle) {
            $_.Cancel = $true
            $ui.Issue.Text = 'Wait for the current check or use Stop after step to leave the downloaded files intact.'
        }
    })
    $ui.GpuChoice.Add_SelectionChanged({
        if ($ui.Page -ne 'Choose' -or $ui.GpuChoice.SelectedIndex -lt 0) { return }
        Set-StudioGpuChoice $ui.Facts $ui.Devices[$ui.GpuChoice.SelectedIndex]
        $ui.ModeChoice.SelectedIndex = [int]($ui.Facts.Mode -eq 'lite')
        $ui.PackChoice.SelectedIndex = [int]($ui.Facts.Pack -eq 'blackwell')
        Update-Selection
    })
    $ui.ModeChoice.Add_SelectionChanged({ Update-Selection })
    $ui.PackChoice.Add_SelectionChanged({ Update-Selection })
    $ui.Wan.Add_Click({ Update-Selection })
    $ui.Again.Add_Click({ Start-SetupWorker 'Check' })
    $ui.DockerHelp.Add_Click({ Start-Process 'https://docs.docker.com/desktop/setup/install/windows-install/' })
    $ui.NvidiaHelp.Add_Click({ Start-Process 'https://www.nvidia.com/en-us/drivers/' })
    $ui.Readme.Add_Click({ Start-Process 'notepad.exe' -ArgumentList ('"' + (Join-Path $Root 'README.md') + '"') })
    $window.Add_ContentRendered({ Start-SetupWorker 'Check' })
    [void]$window.ShowDialog()
}

switch ($Action) {
    'Wizard' { Show-SetupWindow }
    'Check' { Get-SetupChecks }
    'Install' { Start-StudioSetup }
    'Start' {
        $ready = Start-StudioSetup
        Write-Host "Studio ready at $($ready.URL)"
        Start-Process -FilePath $ready.URL
    }
    'Stop' { Start-StudioSetup }
}
