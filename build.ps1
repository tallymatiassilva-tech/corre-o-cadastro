# build.ps1 - gera o executavel do Verificador de I.E.
#
# Usa --onedir, e NAO --onefile. Motivo: o app le mapa.json e grava em dados/.
# Em --onefile o PyInstaller extrai para uma pasta temporaria e apaga ao
# fechar; em --onedir a pasta e estavel, e e nela que localizar_mapa() procura.
#
# O mapa.json e COPIADO para o lado do .exe depois do build, em vez de entrar
# por --add-data. --add-data coloca o arquivo dentro de _internal, e o leitor
# procura na pasta do app: o resultado seria "mapa.json nao encontrado" no
# primeiro clique.
#
# Uso:
#   .\build.ps1              confere, limpa e gera
#   .\build.ps1 -Rapido      pula o verificar_pacote.py
#   .\build.ps1 -Console     mantem a janela de console (para ver traceback)

param(
    [switch]$Rapido,
    [switch]$Console
)

$ErrorActionPreference = "Stop"
$raiz = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $raiz

function Falhar($texto) {
    Write-Host ""
    Write-Host "FALHOU: $texto" -ForegroundColor Red
    exit 1
}

Write-Host "pasta: $raiz"
$py = Join-Path $raiz ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Falhar "o venv nao existe. Crie com:  py -3.12 -m venv .venv"
}

$versao = & $py -c "import sys; print('%d.%d' % sys.version_info[:2])"
if ($versao -ne "3.12") {
    Write-Host "AVISO: python $versao. O projeto foi validado em 3.12." -ForegroundColor Yellow
}
Write-Host "python: $versao"

# --- conferencias ------------------------------------------------------
if (-not $Rapido) {
    Write-Host ""
    Write-Host "conferindo o projeto..." -ForegroundColor Cyan
    & $py "verificar_pacote.py"
    if ($LASTEXITCODE -ne 0) {
        Falhar "verificar_pacote.py nao passou. Corrija antes de empacotar."
    }
}

foreach ($obrigatorio in @("mapa.json", "painel.py", "dados\ie_oficial.json")) {
    if (-not (Test-Path $obrigatorio)) {
        Falhar "$obrigatorio nao existe. Sem ele o .exe nao funciona."
    }
}

# --- limpeza -----------------------------------------------------------
Write-Host ""
Write-Host "limpando build e dist..." -ForegroundColor Cyan
foreach ($pasta in @("build", "dist", "VerificadorIE.spec")) {
    if (Test-Path $pasta) { Remove-Item $pasta -Recurse -Force }
}

# --- build -------------------------------------------------------------
Write-Host ""
Write-Host "gerando o executavel..." -ForegroundColor Cyan

$argumentos = @(
    "-m", "PyInstaller",
    "--noconfirm",
    "--clean",
    "--onedir",
    "--name", "VerificadorIE",
    "--hidden-import", "truststore",
    "--collect-all", "comtypes",
    "--exclude-module", "tkinter.test",
    "--exclude-module", "pytest"
)

# --windowed esconde o console; sem ele, uma janela preta fica aberta atras
if (-not $Console) {
    $argumentos += "--windowed"
}
$argumentos += "painel.py"

& $py @argumentos
if ($LASTEXITCODE -ne 0) {
    Falhar "o PyInstaller retornou erro. Veja a mensagem acima."
}

# --- pos-build: o que precisa ficar AO LADO do .exe --------------------
$destino = Join-Path $raiz "dist\VerificadorIE"
$exe = Join-Path $destino "VerificadorIE.exe"
if (-not (Test-Path $exe)) {
    Falhar "o .exe nao foi gerado em $destino"
}

Write-Host ""
Write-Host "copiando os arquivos que ficam ao lado do .exe..." -ForegroundColor Cyan

Copy-Item (Join-Path $raiz "mapa.json") $destino -Force
New-Item -ItemType Directory -Force -Path (Join-Path $destino "dados") | Out-Null
Copy-Item (Join-Path $raiz "dados\ie_oficial.json") (Join-Path $destino "dados") -Force

# --- conferencia final -------------------------------------------------
Write-Host ""
Write-Host "resultado" -ForegroundColor Green
Write-Host ("-" * 60)
Write-Host "executavel : $exe"
$tamanho = (Get-ChildItem $destino -Recurse | Measure-Object -Property Length -Sum).Sum / 1MB
Write-Host ("tamanho    : {0:N1} MB" -f $tamanho)
$temMapa = Test-Path (Join-Path $destino "mapa.json")
$temDados = Test-Path (Join-Path $destino "dados\ie_oficial.json")
Write-Host "mapa.json  : $(if ($temMapa) {'ok, ao lado do .exe'} else {'FALTA'})"
Write-Host "dados/     : $(if ($temDados) {'ok, com ie_oficial.json'} else {'FALTA'})"
Write-Host ""
Write-Host "Para levar: copie a pasta inteira" -ForegroundColor Cyan
Write-Host "  $destino"
Write-Host ""
Write-Host "NAO copie dados/sintegra_cache.json nem dados/cache_ccc.json:"
Write-Host "eles carregam I.E. sem o zero a esquerda em oito UFs."
Write-Host ""
Write-Host "Ao abrir na outra maquina, confira no log:"
Write-Host "  janela: '...' | 40 de 40 auto_id na tela"
Write-Host "Se o numero da direita for menor, o ERP de la tem versao diferente"
Write-Host "e o mapa.json precisa ser refeito naquela maquina."