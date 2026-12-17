<#
    Publica a pasta atual no GitHub.
        .\publicar.ps1                  -> confere, commita e envia
        .\publicar.ps1 -SomenteVer      -> so mostra o que subiria
#>
param(
    [string]$Mensagem = "Atualizacao do verificador de I.E. em CT-e",
    [string]$Remoto = "https://github.com/tallymatiassilva-tech/corre-o-cadastro.git",
    [switch]$SomenteVer
)

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

function Info($t)   { Write-Host "  $t" -ForegroundColor Gray }
function Ok($t)     { Write-Host "  $t" -ForegroundColor Green }
function Aviso($t)  { Write-Host "  $t" -ForegroundColor Yellow }
function Erro($t)   { Write-Host "  $t" -ForegroundColor Red }
function Titulo($t) { Write-Host "`n$t" -ForegroundColor Cyan }

function Gravar-SemBom($nome, $texto) {
    $alvo = Join-Path (Get-Location) $nome
    $utf8 = New-Object System.Text.UTF8Encoding($false)
    [IO.File]::WriteAllText($alvo, $texto, $utf8)
}

# ------------------------------------------------------- 1. pre-requisitos

Titulo "1. Verificando o Git"
try { Ok (git --version) }
catch {
    Erro "Git nao encontrado no PATH."
    exit 1
}

# ---------------------------------------------------------- 2. .gitignore

Titulo "2. Protegendo dados sensiveis"

$regras = @(
    "__pycache__/",
    "*.py[cod]",
    "*venv*/",
    "dados/",
    "*.log",
    "captura.json",
    "*.bak",
    "painel_antes_*.py",
    "_ferramentas/",
    "_investigacao/",
    "_experimental/",
    "requirements-lock*.txt",
    "build/",
    "dist/",
    "fontes.py",
    "gui.py",
    "main.py",
    "modelo.py",
    "motor.py",
    "teste_demo.py",
    "validacao.py"
)

if (-not (Test-Path ".gitignore")) {
    Gravar-SemBom ".gitignore" ($regras -join "`n")
    Ok ".gitignore criado"
} else {
    $atual = Get-Content .gitignore -Raw
    $faltando = $regras | Where-Object { $atual -notmatch [regex]::Escape($_) }
    if ($faltando) {
        Add-Content .gitignore ("`n" + ($faltando -join "`n"))
        Ok "adicionado: $($faltando -join ', ')"
    } else {
        Ok ".gitignore ja completo"
    }
}

if (-not (Test-Path "requirements.txt")) {
    Erro "requirements.txt nao existe."
    exit 1
}
if (-not (Test-Path "README.md")) {
    Erro "README.md nao existe. Crie antes de publicar."
    exit 1
}

# ------------------------------------------------------------ 3. init ----

Titulo "3. Repositorio local"
if (-not (Test-Path ".git")) { git init | Out-Null; Ok "git init executado" }
else { Ok "repositorio ja existe" }

# --- destrava o que ja estava no indice e agora esta ignorado -------------
$rastreados = git ls-files
$intrusos = $rastreados | Where-Object {
    $_ -match '(^|/)venv' -or
    $_ -like "*__pycache__*" -or
    $_ -like "*.pyc" -or
    $_ -like "dados/*" -or
    $_ -eq "mapa.json" -or
    $_ -like "_ferramentas/*" -or
    $_ -like "requirements-lock*" -or
    $_ -like "*.bak" -or
    $_ -in @("fontes.py","gui.py","main.py","modelo.py","motor.py",
             "teste_demo.py","validacao.py")
}
if ($intrusos) {
    Aviso "removendo do indice $($intrusos.Count) arquivo(s):"
    $intrusos | Select-Object -First 5 | ForEach-Object { Aviso "  $_" }
    if ($intrusos.Count -gt 5) { Aviso "  ... e mais $($intrusos.Count - 5)" }
    $intrusos | ForEach-Object { git rm --cached --quiet -- $_ }
    Ok "indice limpo (os arquivos continuam no disco)"
}

git add -A

# -------------------------------------------------- 4. trava de seguranca -

Titulo "4. Conferindo o que vai subir"

$staged = git diff --cached --name-only
if (-not $staged) {
    Ok "nada novo para commitar"
} else {
    Ok "$($staged.Count) arquivo(s) no commit"
    $staged | Select-Object -First 40 | ForEach-Object { Info $_ }
    if ($staged.Count -gt 40) { Info "... e mais $($staged.Count - 40)" }
}

$proibidos = $staged | Where-Object {
    $_ -match '(^|/)venv' -or
    $_ -like "dados/*" -or
    $_ -eq "mapa.json" -or
    $_ -like "*__pycache__*" -or
    $_ -like "*.pyc" -or
    $_ -like "_ferramentas/*" -or
    $_ -like "_investigacao/*" -or
    $_ -like "_experimental/*" -or
    $_ -like "*.bak" -or
    $_ -like "requirements-lock*"
}

if ($proibidos) {
    Erro ""
    Erro "ABORTADO: arquivos que nao devem subir:"
    $proibidos | Select-Object -First 20 | ForEach-Object { Erro "  $_" }
    exit 1
}

Ok "nenhum arquivo proibido na area de commit"

# --- varredura de credencial (parenteses obrigatorios no -and) ------------
$suspeitos = $staged |
    Where-Object { $_ -match "\.(py|ps1|json|txt|md|spec)$" } |
    Where-Object {
        (Test-Path $_ -PathType Leaf) -and
        (Select-String -Path $_ -Quiet `
            -Pattern "api[_-]?key\s*=\s*['`"]\w|senha\s*=\s*['`"]\w|password\s*=\s*['`"]\w")
    }
if ($suspeitos) {
    Aviso "possivel credencial em texto:"
    $suspeitos | ForEach-Object { Aviso "  $_" }
}

if ($SomenteVer) {
    Titulo "Somente verificacao: nada foi commitado."
    exit 0
}

# ----------------------------------------------------------- 5. commit --

Titulo "5. Commit"
git commit -m $Mensagem
if ($LASTEXITCODE -ne 0) { Info "nada a commitar - seguindo" }
else { Ok "commit criado" }

git branch -M main | Out-Null
Ok "branch: main"

# ----------------------------------------------------------- 6. remote --

Titulo "6. Remote"
if ((git remote) -contains "origin") {
    git remote set-url origin $Remoto
    Ok "origin -> $Remoto"
} else {
    git remote add origin $Remoto
    Ok "origin criado: $Remoto"
}

# ------------------------------------------------------------- 7. push --

Titulo "7. Conferindo o destino"

$teste = git ls-remote --heads $Remoto 2>&1
if ($LASTEXITCODE -ne 0) {
    Erro "O repositorio nao respondeu: $Remoto"
    Erro ""
    Erro "Causas: repositorio inexistente, credencial sem acesso,"
    Erro "ou nome com outra grafia."
    Erro ""
    Erro "Limpar credencial:  cmdkey /delete:git:https://github.com"
    Erro "Token classico precisa do escopo 'repo'."
    Erro "Token fine-grained precisa de acesso explicito a este repositorio."
    exit 1
}
Ok "destino acessivel"

if ($teste -match "refs/heads/main") {
    Aviso "o remoto ja tem 'main' - o push pode pedir pull primeiro"
}

Titulo "8. Enviando"
git push -u origin main
if ($LASTEXITCODE -ne 0) {
    Erro "O push falhou com o destino acessivel."
    Erro "  - 'fetch first': git pull origin main --allow-unrelated-histories"
    Erro "  - 'protected branch': o repositorio exige pull request"
    exit 1
}

Titulo "Publicado"
Ok "https://github.com/tallymatiassilva-tech/corre-o-cadastro"