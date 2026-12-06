# Instala o emulador de Android (oficial do Google) e cria o celular virtual que o painel usa.
# Rode pelo "1 - Instalar o emulador.bat". Só precisa ser feito uma vez. Precisa de internet (~2,5 GB).
param(
    [string]$SdkRoot = "$env:LOCALAPPDATA\Android\Sdk",  # o mesmo lugar do Android Studio (o painel procura aqui)
    [string]$AvdHome = "",                                  # vazio = %USERPROFILE%\.android\avd
    [string]$AvdNome = "Celular_Painel",
    [switch]$SemPausa
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # deixa os downloads muito mais rápidos no PowerShell 5
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Imagem = "system-images;android-36.1;google_apis_playstore;x86_64"
$Aparelho = "medium_phone"
# Mesmos ajustes que o painel usa (CONFIG_LEVE no painel_textos.py) + memória, núcleos e vídeo.
$Ajustes = [ordered]@{
    "PlayStore.enabled" = "true"; "hw.keyboard" = "yes"; "disk.dataPartition.size" = "12G"
    "hw.ramSize" = "4096"; "hw.cpu.ncore" = "2"; "vm.heapSize" = "384"
    "hw.gpu.enabled" = "yes"; "hw.gpu.mode" = "swiftshader_indirect"
    "hw.camera.back" = "none"; "hw.camera.front" = "none"; "hw.audioInput" = "no"; "hw.gps" = "no"
    "hw.gyroscope" = "no"; "hw.sensors.light" = "no"; "hw.sensors.magnetic_field" = "no"
    "hw.sensors.pressure" = "no"; "hw.sensors.proximity" = "no"; "showDeviceFrame" = "no"
    "fastboot.forceColdBoot" = "no"; "fastboot.forceFastBoot" = "yes"
}

function Passo($n, $texto) { Write-Host ""; Write-Host "[$n/6] $texto" -ForegroundColor Cyan }
function Ok($texto) { Write-Host "      $texto" -ForegroundColor Green }
function Aviso($texto) { Write-Host "      $texto" -ForegroundColor Yellow }
function Baixar($url, $destino) {
    for ($i = 1; $i -le 3; $i++) {
        try { Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $destino; return }
        catch { if ($i -eq 3) { throw "Não consegui baixar $url ($($_.Exception.Message))" }; Start-Sleep 3 }
    }
}
function Rodar-Sdk($ferramenta, [string[]]$argumentos, $entrada = $null, [switch]$NaTela) {
    # Os avisos do Java saem no stderr: com "Stop" o PowerShell 5 pararia o script por causa deles.
    $ErrorActionPreference = "Continue"
    $bat = Join-Path $SdkRoot "cmdline-tools\latest\bin\$ferramenta.bat"
    if ($NaTela) {  # mostra o progresso do download
        if ($entrada) { $entrada | & $bat @argumentos } else { & $bat @argumentos }
        return @{ codigo = $LASTEXITCODE; saida = "" }
    }
    if ($entrada) { $saida = $entrada | & $bat @argumentos 2>&1 } else { $saida = & $bat @argumentos 2>&1 }
    return @{ codigo = $LASTEXITCODE; saida = ($saida | Out-String) }
}

try {
    Write-Host "=== Instalar o emulador do painel ===" -ForegroundColor White
    Write-Host "Vai baixar do Google o emulador de Android e o sistema (cerca de 2,5 GB)."
    Write-Host "Ao continuar, você aceita os termos do Android SDK do Google:"
    Write-Host "https://developer.android.com/studio/terms"
    Write-Host "Pasta: $SdkRoot"

    # ---------------------------------------------------------------- 1. espaço
    Passo 1 "Conferindo o espaço no disco"
    New-Item -ItemType Directory -Force $SdkRoot | Out-Null
    $letra = (Get-Item $SdkRoot).PSDrive.Name
    $livreGB = [math]::Round((Get-PSDrive $letra).Free / 1GB, 1)
    if ($livreGB -lt 12) { throw "Só tem $livreGB GB livres no disco $letra`:. Libere pelo menos 12 GB e rode de novo." }
    Ok "$livreGB GB livres."

    # ---------------------------------------------------------------- 2. Java (as ferramentas do Android precisam)
    Passo 2 "Preparando o Java (só para o instalador)"
    $jre = Join-Path $SdkRoot "_java"
    $java = Get-ChildItem $jre -Recurse -Filter java.exe -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $java) {
        $zip = Join-Path $env:TEMP "painel_java.zip"
        Baixar "https://api.adoptium.net/v3/binary/latest/17/ga/windows/x64/jre/hotspot/normal/eclipse" $zip
        if (Test-Path $jre) { Remove-Item $jre -Recurse -Force }
        Expand-Archive $zip $jre -Force
        Remove-Item $zip -Force
        $java = Get-ChildItem $jre -Recurse -Filter java.exe | Select-Object -First 1
    }
    $env:JAVA_HOME = Split-Path (Split-Path $java.FullName)
    Ok "Java pronto."

    # ---------------------------------------------------------------- 3. ferramentas do Android
    Passo 3 "Baixando as ferramentas do Android"
    $sdkmanager = Join-Path $SdkRoot "cmdline-tools\latest\bin\sdkmanager.bat"
    if (-not (Test-Path $sdkmanager)) {
        $url = "https://dl.google.com/android/repository/commandlinetools-win-17093898_latest.zip"
        try {  # pega sempre a versão mais nova da lista oficial
            $repo = [xml](Invoke-WebRequest -UseBasicParsing https://dl.google.com/android/repository/repository2-3.xml).Content
            $pacote = $repo.'sdk-repository'.remotePackage | Where-Object { $_.path -eq "cmdline-tools;latest" }
            $arquivo = ($pacote.archives.archive | Where-Object { $_.'host-os' -eq "windows" }).complete.url
            if ($arquivo) { $url = "https://dl.google.com/android/repository/$arquivo" }
        } catch { Aviso "Não li a lista do Google; usando a versão conhecida." }
        $zip = Join-Path $env:TEMP "painel_cmdline.zip"
        $tmp = Join-Path $env:TEMP "painel_cmdline"
        Baixar $url $zip
        if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
        Expand-Archive $zip $tmp -Force
        New-Item -ItemType Directory -Force (Join-Path $SdkRoot "cmdline-tools") | Out-Null
        $destino = Join-Path $SdkRoot "cmdline-tools\latest"
        if (Test-Path $destino) { Remove-Item $destino -Recurse -Force }
        Move-Item (Join-Path $tmp "cmdline-tools") $destino
        Remove-Item $zip, $tmp -Recurse -Force
    }
    Ok "Ferramentas prontas."

    # ---------------------------------------------------------------- 4. emulador e sistema Android
    Passo 4 "Baixando o emulador e o Android (demora: ~2,5 GB)"
    $sim = (1..40 | ForEach-Object { "y" }) -join "`n"
    $r = Rodar-Sdk "sdkmanager" @("--sdk_root=$SdkRoot", "--licenses") $sim
    $android = Join-Path $SdkRoot "cmdline-tools\latest\bin\android.exe"  # ferramenta nova (cmdline-tools 24+)
    $pastaImagem = Join-Path $SdkRoot ($Imagem -replace ";", "\")
    $pacotes = @(
        @{ nome = "platform-tools"; pronto = Join-Path $SdkRoot "platform-tools\adb.exe" },
        @{ nome = "emulator"; pronto = Join-Path $SdkRoot "emulator\emulator.exe" },
        @{ nome = $Imagem; pronto = Join-Path $pastaImagem "system.img" }
    )
    foreach ($p in $pacotes) {
        for ($tentativa = 1; -not (Test-Path $p.pronto) -and $tentativa -le 6; $tentativa++) {
            if ($tentativa -gt 1) {
                Aviso "A internet caiu no meio. Tentando de novo ($tentativa de 6)…"
                Start-Sleep (15 * ($tentativa - 1))  # espera mais a cada vez: a conexão costuma voltar
            }
            if (Test-Path $android) {
                $ErrorActionPreference = "Continue"
                & $android --no-metrics "--sdk=$SdkRoot" sdk install $p.nome
                $ErrorActionPreference = "Stop"
            } else {  # ferramenta antiga: o .bat corta o nome no ";" se não tiver aspas
                $r = Rodar-Sdk "sdkmanager" @("--sdk_root=$SdkRoot", "`"$($p.nome)`"") $sim -NaTela
            }
        }
        if (-not (Test-Path $p.pronto)) {
            throw "O download de '$($p.nome)' não terminou. Confira a internet e rode de novo."
        }
    }
    Ok "Emulador e Android instalados."

    # ---------------------------------------------------------------- 5. aceleração (sem ela o emulador não liga)
    Passo 5 "Conferindo a aceleração do processador"
    $emulador = Join-Path $SdkRoot "emulator\emulator.exe"
    $ErrorActionPreference = "Continue"
    $acel = (& $emulador -accel-check 2>&1 | Out-String)
    $ErrorActionPreference = "Stop"
    $reiniciar = $false
    if ($acel -match "is installed and usable") {
        Ok "Aceleração ligada."
    } else {
        Aviso "A aceleração (Windows Hypervisor Platform) está desligada. Vou pedir permissão para ligar."
        Aviso "Clique em SIM na janela do Windows que vai abrir."
        $cmd = "Enable-WindowsOptionalFeature -Online -FeatureName HypervisorPlatform -All -NoRestart | Out-Null"
        try {
            Start-Process powershell -Verb RunAs -Wait -ArgumentList "-NoProfile", "-Command", $cmd
            $reiniciar = $true
            Ok "Aceleração ligada. O computador precisa REINICIAR antes de usar o emulador."
        } catch {
            Aviso "Não deu para ligar sozinho. Ligue à mão: Painel de Controle > Programas > Ativar ou desativar"
            Aviso "recursos do Windows > marque 'Plataforma do Hipervisor do Windows' > OK > reinicie."
            $reiniciar = $true
        }
        Aviso "Se continuar sem ligar: entre na BIOS do computador e ative a Virtualização (Intel VT-x / AMD-V)."
    }

    # ---------------------------------------------------------------- 6. celular virtual
    Passo 6 "Criando o celular virtual '$AvdNome'"
    if ($AvdHome) { New-Item -ItemType Directory -Force $AvdHome | Out-Null; $env:ANDROID_AVD_HOME = $AvdHome }
    $pastaAvds = if ($AvdHome) { $AvdHome } else { Join-Path $env:USERPROFILE ".android\avd" }
    $config = Join-Path $pastaAvds "$AvdNome.avd\config.ini"
    if (-not (Test-Path $config)) {
        $r = Rodar-Sdk "avdmanager" @("create", "avd", "-n", $AvdNome, "-k", "`"$Imagem`"", "-d", $Aparelho) "no"
        if (-not (Test-Path $config)) {
            Write-Host $r.saida
            throw "Não consegui criar o celular virtual."
        }
    } else {
        Ok "Já existia: só vou ajustar."
    }
    $linhas = [System.Collections.Generic.List[string]](Get-Content $config -Encoding UTF8)
    foreach ($chave in $Ajustes.Keys) {
        $i = -1
        for ($j = 0; $j -lt $linhas.Count; $j++) { if ($linhas[$j] -like "$chave=*") { $i = $j; break } }
        if ($i -ge 0) { $linhas[$i] = "$chave=$($Ajustes[$chave])" } else { $linhas.Add("$chave=$($Ajustes[$chave])") }
    }
    [IO.File]::WriteAllLines($config, $linhas, (New-Object Text.UTF8Encoding $false))
    Ok "Celular virtual pronto (4 GB de memória, 2 núcleos, leve)."

    Write-Host ""
    Write-Host "=== Tudo pronto! ===" -ForegroundColor Green
    if ($reiniciar) {
        Write-Host "1. REINICIE o computador (para a aceleração ligar)." -ForegroundColor Yellow
        Write-Host "2. Depois abra o '2 - Abrir o painel.bat'."
    } else {
        Write-Host "Agora abra o '2 - Abrir o painel.bat'. A primeira vez que o celular liga demora uns minutos."
    }
    $resultado = 0
} catch {
    Write-Host ""
    Write-Host "ERRO: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Pode rodar de novo: ele continua de onde parou."
    $resultado = 1
}
if (-not $SemPausa) { Write-Host ""; Read-Host "Aperte Enter para fechar" | Out-Null }
exit $resultado
