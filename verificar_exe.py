"""verificar_exe.py - o que muda quando o app sai do .venv e vira executavel.

    python verificar_exe.py

Nao empacota e nao altera nada. So mede o que o dev esconde: caminho que
depende do cwd, pasta que nao existe no cliente, print() que vira
AttributeError em --windowed.

Rode com o .venv ativo. Sem ele, pywinauto e truststore faltam e a checagem
de import acusa problema que nao e do app.
"""
import ast
import importlib
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent

MODULOS = [
    "caminhos", "tema", "leitor", "corretor", "sintegra",
    "fonte_cache", "fonte_automatica", "fonte_arquivo",
    "ccc", "simples", "ie_digito", "formatos_ie", "diagnostico",
]
UFS_ESPERADAS = {"CE", "DF", "ES", "MG", "MT", "PE", "SP"}
DADOS_OBRIGATORIOS = ["ie_oficial.json"]
DADOS_OPCIONAIS = ["sintegra_cache.json", "cache_ccc.json", "simples_cache.json"]

bloqueios = []
avisos = []


def ok(texto):
    print("  ok       %s" % texto)


def bloquear(texto):
    bloqueios.append(texto)
    print("  BLOQUEIA %s" % texto)


def avisar(texto):
    avisos.append(texto)
    print("  AVISO    %s" % texto)


def secao(texto):
    print()
    print(texto)
    print("-" * len(texto))


# ------------------------------------------------------------ 1. imports --
def checar_imports():
    secao("1. modulos do projeto importam")
    for nome in MODULOS:
        if not (RAIZ / (nome + ".py")).exists():
            avisar("%s.py nao esta na pasta" % nome)
            continue
        try:
            importlib.import_module(nome)
            ok(nome)
        except Exception as exc:
            bloquear(
                "%s: %s: %s" % (nome, type(exc).__name__, str(exc)[:90])
            )

    # painel vai em subprocesso: o import dele chama ancorar(), que faz
    # os.chdir, e o verificador nao pode ter o cwd trocado no meio
    r = subprocess.run(
        [sys.executable, "-c", "import painel; print('ok')"],
        cwd=str(RAIZ), capture_output=True, text=True,
    )
    if r.returncode == 0 and "ok" in (r.stdout or ""):
        ok("painel")
    else:
        linhas = (r.stderr or "").strip().splitlines()
        bloquear("painel: %s" % (linhas[-1] if linhas else "falhou"))


# ------------------------------------------------- 2. as duas pasta_base --
def checar_pasta_base():
    secao("2. pasta base: caminhos x diagnostico")
    try:
        import caminhos
        import diagnostico
    except Exception as exc:
        bloquear("nao deu para comparar: %s" % exc)
        return
    a = caminhos.pasta_base().resolve()
    b = diagnostico.pasta_base().resolve()
    if a == b:
        ok("as duas apontam para %s" % a)
    else:
        bloquear("divergem: caminhos=%s  diagnostico=%s" % (a, b))


# ------------------------------------------------------- 3. ancorar() ----
def checar_ancorar():
    secao("3. ancorar() em subprocesso")
    codigo = (
        "import os\n"
        "from pathlib import Path\n"
        "from caminhos import ancorar\n"
        "base = ancorar()\n"
        "print(os.getcwd())\n"
        "print(str(Path(base).resolve()))\n"
        "print('dados' if (Path(base) / 'dados').is_dir() else 'sem-dados')\n"
        "print('gravavel' if _g(Path(base) / 'dados') else 'sem-escrita')\n"
    )
    codigo = codigo.replace(
        "_g(Path(base) / 'dados')",
        "((Path(base) / 'dados' / '.t').write_text('x', encoding='utf-8') "
        "and (Path(base) / 'dados' / '.t').unlink() is None)",
    )
    r = subprocess.run(
        [sys.executable, "-c", codigo], cwd=str(RAIZ),
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        linhas = (r.stderr or "").strip().splitlines()
        bloquear("ancorar() falhou: %s" % (linhas[-1] if linhas else "sem erro"))
        return
    linhas = (r.stdout or "").strip().splitlines()
    if len(linhas) < 4:
        avisar("saida inesperada do subprocesso: %r" % linhas)
        return
    cwd, base, dados, escrita = linhas[0], linhas[1], linhas[2], linhas[3]
    if Path(cwd).resolve() == Path(base):
        ok("cwd ancorado em %s" % base)
    else:
        bloquear("cwd %s difere da base %s" % (cwd, base))
    ok("dados/ criado") if dados == "dados" else bloquear("ancorar() nao criou dados/")
    if escrita == "gravavel":
        ok("dados/ e gravavel")
    else:
        bloquear(
            "dados/ NAO e gravavel em %s - em Program Files o app nao abre"
            % base
        )


# --------------------------------------------- 4. caminhos no import ----
def checar_paths():
    secao("4. caminhos guardados no import")
    for nome, atributo in (("sintegra", "CACHE"), ("fonte_cache", "CACHE")):
        try:
            mod = importlib.import_module(nome)
        except Exception:
            avisar("%s nao importou, caminho nao conferido" % nome)
            continue
        valor = getattr(mod, atributo, None)
        if valor is None:
            avisar("%s nao tem %s" % (nome, atributo))
            continue
        caminho = Path(valor)
        if caminho.is_absolute():
            ok("%s.%s absoluto" % (nome, atributo))
        else:
            avisar(
                "%s.%s relativo (%s): so resolve porque ancorar() fez chdir"
                % (nome, atributo, caminho.as_posix())
            )


# ------------------------------------------------ 5. regras de digito ----
def checar_formatos():
    secao("5. regras de digito")
    try:
        import formatos_ie
    except Exception as exc:
        bloquear("formatos_ie nao importou: %s" % exc)
        return

    ufs = set(formatos_ie.CONFERIDORES)
    faltando = UFS_ESPERADAS - ufs
    if faltando:
        bloquear("sem regra para: %s" % ", ".join(sorted(faltando)))
    else:
        ok("regra para as 7 UF: %s" % ", ".join(sorted(ufs)))

    referencia = getattr(formatos_ie, "CONHECIDAS", None)
    if referencia is None:
        avisar("formatos_ie sem CONHECIDAS; regras nao testadas")
        return
    falhas = []
    for ie, uf, esperado, nota in referencia:
        aviso = formatos_ie.conferir_digito(uf, ie)
        obtido = None if not formatos_ie.tem_regra_de_digito(uf) else not aviso
        if obtido != esperado:
            falhas.append("%s %s (%s)" % (ie, uf, nota))
    if falhas:
        bloquear = falhas  # noqa: F841
        bloquear(
            "%d de %d casos de referencia falharam: %s"
            % (len(falhas), len(referencia), "; ".join(falhas[:3]))
        )
    else:
        ok("%d casos de referencia passam" % len(referencia))

    sem_valor = getattr(formatos_ie, "SEM_VALOR_REAL", ())
    if sem_valor:
        avisar(
            "regra sem valor real de conferencia: %s - rode --testar"
            % ", ".join(sem_valor)
        )


# ------------------------------------------------------ 6. dados/ --------
def checar_dados():
    secao("6. dados/ ao lado do executavel")
    try:
        import caminhos
    except Exception as exc:
        bloquear("caminhos nao importou: %s" % exc)
        return
    pasta = caminhos.pasta_dados()
    ok("pasta: %s" % pasta)
    for nome in DADOS_OBRIGATORIOS:
        alvo = pasta / nome
        if alvo.exists():
            ok("%s (%d byte(s))" % (nome, alvo.stat().st_size))
        else:
            avisar(
                "%s ausente: a fonte offline cai no CCC e o app fica "
                "dependente da VPN" % nome
            )
    for nome in DADOS_OPCIONAIS:
        if (pasta / nome).exists():
            ok("%s presente" % nome)


# ------------------------------------------- 7. print e input ----
def _eh_print(no):
    if not isinstance(no, ast.Call):
        return None
    f = no.func
    if isinstance(f, ast.Name) and f.id in ("print", "input"):
        return f.id
    return None


def _eh_main(teste):
    return isinstance(teste, ast.Compare) and "__main__" in ast.dump(teste)


def _sondar(caminho):
    """[(linha, funcao, onde)] - onde = 'no import' ou 'em funcao'."""
    try:
        arvore = ast.parse(caminho.read_text(encoding="utf-8"))
    except Exception:
        return []
    achados = []
    for no in arvore.body:
        if _eh_main(getattr(no, "test", no)):
            continue
        if isinstance(no, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            for sub in ast.walk(no):
                nome = _eh_print(sub)
                if nome:
                    achados.append((sub.lineno, nome, "em funcao"))
            continue
        for sub in ast.walk(no):
            nome = _eh_print(sub)
            if nome:
                achados.append((sub.lineno, nome, "no import"))
    return achados


def checar_prints():
    secao("7. print() e input() fora do __main__")
    achou = False
    for nome in MODULOS + ["painel"]:
        caminho = RAIZ / (nome + ".py")
        if not caminho.exists():
            continue
        for linha, funcao, onde in _sondar(caminho):
            achou = True
            texto = "%s.py:%d %s() %s" % (nome, linha, funcao, onde)
            if onde == "no import":
                bloquear(texto + " - executa ao abrir, quebra em --windowed")
            else:
                avisar(texto)
    if not achou:
        ok("nenhum print() ou input() fora do __main__")


# ------------------------------------------------------- resumo ----------
def resumo():
    print()
    print("=" * 64)
    if bloqueios:
        print("BLOQUEIA O EMPACOTAMENTO: %d" % len(bloqueios))
        for item in bloqueios:
            print("  - " + item)
    else:
        print("Nada bloqueia o empacotamento.")
    if avisos:
        print()
        print("AVISOS: %d (nao impedem o build, impedem a confianca)" % len(avisos))
        for item in avisos:
            print("  - " + item)
    print("=" * 64)
    return 1 if bloqueios else 0


def main():
    print("verificando %s" % RAIZ)
    print("python %s" % sys.version.split()[0])
    checar_imports()
    checar_pasta_base()
    checar_ancorar()
    checar_paths()
    checar_formatos()
    checar_dados()
    checar_prints()
    return resumo()


if __name__ == "__main__":
    raise SystemExit(main())