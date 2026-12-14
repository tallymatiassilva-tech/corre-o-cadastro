<#
    Publica a pasta atual no GitHub.
    Uso:
        .\publicar.ps1                  -> confere, commita e envia
        .\publicar.ps1 -SomenteVer      -> so mostra o que subiria
        .\publicar.ps1 -Mensagem "texto"
#>
param(
    [string]$Mensagem = "Atualizacao do verificador de I.E. em CT-e",
    [string]$Remoto = "https://github.com/tallymatiassilva-tech/cadastro.git",
    [switch]$SomenteVer
)

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

function Info($t)  { Write-Host "  $t" -ForegroundColor Gray }
function Ok($t)    { Write-Host "  $t" -ForegroundColor Green }
function Erro($t)  { Write-Host "  $t" -ForegroundColor Red }
function Titulo($t){ Write-Host "`n$t" -ForegroundColor Cyan }

# ------------------------------------------------------- 1. pre-requisitos

Titulo "1. Verificando o Git"
try {
    $versao = git --version
    Ok $versao
} catch {
    Erro "Git nao encontrado no PATH."
    Erro "Instale em https://git-scm.com e reabra o VS Code."
    exit 1
}

# ---------------------------------------------------------- 2. .gitignore

Titulo "2. Protegendo dados sensiveis"

$regras = @(
    "__pycache__/",
    "*.py[cod]",
    ".venv/",
    "venv/",
    "dados/",
    "mapa.json",
    "*.log",
    "captura.json"
)

if (-not (Test-Path ".gitignore")) {
    $regras -join "`n" | Out-File -Encoding utf8 .gitignore
    Ok ".gitignore criado"
} else {
    $atual = Get-Content .gitignore -Raw
    $faltando = $regras | Where-Object { $atual -notmatch [regex]::Escape($_) }
    if ($faltando) {
        Add-Content .gitignore ("`n" + ($faltando -join "`n"))
        Ok "adicionado ao .gitignore: $($faltando -join ', ')"
    } else {
        Ok ".gitignore ja completo"
    }
}

if (-not (Test-Path "requirements.txt")) {
    "pywinauto>=0.6.8`npsutil>=5.9" | Out-File -Encoding utf8 requirements.txt
    Ok "requirements.txt criado"
}

if (-not (Test-Path "README.md")) {
    Erro "README.md nao existe. Crie antes de publicar."
    exit 1
}

# ------------------------------------------------------------ 3. init ----

Titulo "3. Repositorio local"

if (-not (Test-Path ".git")) {
    git init | Out-Null
    Ok "git init executado"
} else {
    Ok "repositorio ja existe"
}

git add -A

# -------------------------------------------------- 4. trava de seguranca -

Titulo "4. Conferindo o que vai subir"

$staged = git diff --cached --name-only
if (-not $staged) {
    Ok "nada novo para commitar"
} else {
    $staged | ForEach-Object { Info $_ }
}

$proibidos = $staged | Where-Object {
    $_ -like "dados/*" -or
    $_ -eq "mapa.json" -or
    $_ -like "__pycache__/*" -or
    $_ -like "*.pyc"
}

if ($proibidos) {
    Erro ""
    Erro "ABORTADO: arquivos sensiveis na area de commit:"
    $proibidos | ForEach-Object { Erro "  $_" }
    Erro ""
    Erro "Rode: git rm --cached <arquivo>"
    Erro "E confira se o .gitignore foi salvo com este nome."
    exit 1
}

Ok "nenhum arquivo sensivel na area de commit"

if ($SomenteVer) {
    Titulo "Somente verificacao (-SomenteVer): nada foi commitado."
    exit 0
}

# ----------------------------------------------------------- 5. commit --

Titulo "5. Commit"

git commit -m $Mensagem
if ($LASTEXITCODE -ne 0) {
    Info "nada a commitar ou commit falhou - seguindo"
} else {
    Ok "commit criado"
}

git branch -M main | Out-Null
Ok "branch: main"

# ----------------------------------------------------------- 6. remote --

Titulo "6. Remote"

$existe = git remote
if ($existe -contains "origin") {
    git remote set-url origin $Remoto
    Ok "origin atualizado para $Remoto"
} else {
    git remote add origin $Remoto
    Ok "origin criado: $Remoto"
}

# ------------------------------------------------------------- 7. push --

Titulo "7. Enviando"

git push -u origin main

if ($LASTEXITCODE -ne 0) {
    Erro ""
    Erro "O push falhou. Causas comuns:"
    Erro "  - pediu senha: use Personal Access Token, nao a senha da conta"
    Erro "  - 'rejected (fetch first)': rode git pull origin main --allow-unrelated-histories"
    Erro "  - 'repository not found': confira o nome e as permissoes do repo"
    exit 1
}

Titulo "Publicado"
Ok "https://github.com/tallymatiassilva-tech/cadastro"