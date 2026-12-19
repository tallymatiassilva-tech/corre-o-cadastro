"""verificar_pacote.py - checagem para levar o app a outra maquina e gerar o exe.

Escrito para a pasta do correcao_ie. Se rodar em outra pasta, ele avisa em vez
de listar 16 arquivos ausentes.

Responde tres perguntas, em ordem de gravidade:

    BLOQUEIA  o app nao roda ou o build falha na outra maquina
    AVISO     roda, mas com defeito silencioso ou dado ruim junto
    OK        conferido

Cobre o que o verificar_exe.py nao cobre:

    1. se cada arquivo em disco e a VERSAO CORRIGIDA, e nao uma copia velha -
       marcador ausente nao impede o build, faz o app se comportar como antes,
       em silencio;
    2. se o contrato entre os modulos fecha (o painel le simples.cnae, e
       campo ausente vira AttributeError so na hora de clicar);
    3. se o Python em uso aceita as versoes fixadas no requirements.txt;
    4. o que NAO deve ser copiado: .venv, __pycache__ e os caches de I.E.

Sobre os caches: sintegra_cache.json e cache_ccc.json carregam a I.E. que a
fonte devolveu sem o zero a esquerda. Varredura de 18/12/2026 achou o defeito
em MG, DF, ES, CE, PR, RS, MT e RO. Copiar esses dois arquivos leva o dado
truncado para a outra maquina, e o painel mostra valor errado com cara de
certo.

Uso:
    python verificar_pacote.py
"""
import ast
import inspect
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent

# O correcao_ie foi validado neste interpretador. pywinauto 0.6.9 e
# comtypes 1.5.0 sao de 2023 e nao tem wheel para versoes muito novas: o
# pip install falha antes de qualquer outra coisa, e o erro aparece como
# "no matching distribution" em vez de "python incompativel".
PYTHON_ESPERADO = (3, 12)

OBRIGATORIOS = (
    "painel.py",
    "leitor.py",
    "sintegra.py",
    "fonte_cache.py",
    "ccc.py",
    "simples.py",
    "tipo_atividade.py",
    "corretor.py",
    "fonte_automatica.py",
    "fonte_arquivo.py",
    "ie_digito.py",
    "formatos_ie.py",
    "diagnostico.py",
    "caminhos.py",
    "tema.py",
    "mapa.json",
)

OPCIONAIS = (
    ("build.ps1", "refazer o build igual ao daqui"),
    ("requirements.txt", "instalar as dependencias"),
    ("requirements-build.txt", "dependencias so de build"),
    ("dados/ie_oficial.json", "fonte offline do modo auto"),
    ("verificar_exe.py", "checagem pos-build"),
    ("conferir_cache.py", "auditoria das I.E. em cache"),
)

# Marcadores: provam que o arquivo em disco e a versao corrigida, e nao uma
# copia anterior. Cada linha e (arquivo, trecho, o que ele garante).
MARCADORES = (
    ("painel.py", "ThreadPoolExecutor", "CCC e Simples em paralelo"),
    ("painel.py", "SONDA_TIMEOUT", "sonda de rede com timeout curto"),
    ("painel.py", "_reparos", "I.E. suspeita fora da fila de copia"),
    ("leitor.py", "localizar_mapa", "mapa.json achado fora do cwd"),
    ("leitor.py", "_escopo", "varredura por container"),
    ("ccc.py", "LARGURA_IE", "reconstrucao do zero a esquerda"),
    ("fonte_cache.py", "os.replace", "gravacao atomica do cache"),
    ("sintegra.py", "__post_init__", "reconstrucao tambem na leitura do cache"),
    ("simples.py", "cnae", "CNAE e descricao no resultado do Simples"),
    ("tipo_atividade.py", "def escolher", "recomendacao do Tipo Atividade"),
)

# Atributos de Simples que o painel le. Campo ausente vira AttributeError
# dentro de _pos_verificar, com o painel mostrando "Falhou" generico.
USADO_DO_SIMPLES = (
    "cnae",
    "cnae_descricao",
    "situacao",
    "abertura",
    "rotulo",
    "detalhe",
    "status",
    "respondida",
)

CACHES = ("dados/sintegra_cache.json", "dados/cache_ccc.json")

NAO_COPIAR = (
    ".venv",
    "__pycache__",
    ".corrompido",
    ".tmp",
    ".pyc",
    "resposta_ccc_",
    "amostras_ccc",
)

bloqueia = []
avisos = []


def secao(titulo, numero):
    """Cabecalho de secao. A linha de tracos e so decorativa - nunca deve
    ser capaz de derrubar a verificacao."""
    print()
    print("%d. %s" % (numero, titulo))
    print("-" * (len(titulo) + len(str(numero)) + 2))


def texto(nome):
    try:
        return (BASE / nome).read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""


def kb(caminho):
    try:
        return caminho.stat().st_size / 1024.0
    except Exception:
        return 0.0


def campos_da_dataclass(caminho, nome_classe):
    """(campos, metodos) da dataclass, lidos pela AST.

    Pela AST e nao por import: o modulo pode depender de outro que falha ao
    importar por motivo alheio, e a checagem de contrato nao deve depender
    disso.
    """
    try:
        arvore = ast.parse(caminho.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return set(), set()
    for no in ast.walk(arvore):
        if not isinstance(no, ast.ClassDef) or no.name != nome_classe:
            continue
        campos, metodos = set(), set()
        for item in no.body:
            if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                campos.add(item.target.id)
            elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                metodos.add(item.name)
        return campos, metodos
    return set(), set()


print("verificando %s" % BASE)
print("pasta      %s" % BASE.name)
print("python     %s" % sys.version.split()[0])

# ------------------------------------------- 0. esta pasta e a certa? -----
existentes = [n for n in OBRIGATORIOS if (BASE / n).is_file()]
if len(existentes) < 4:
    print()
    print("=" * 64)
    print("ESTA PASTA NAO E O PROJETO correcao_ie")
    print("=" * 64)
    print()
    print(
        "Encontrei %d de %d arquivos obrigatorios:" % (len(existentes), len(OBRIGATORIOS))
    )
    for nome in OBRIGATORIOS:
        marca = "ok    " if (BASE / nome).is_file() else "falta "
        print("  %s %s" % (marca, nome))
    print()
    print("Este script confere a pasta onde ficam painel.py, leitor.py, ccc.py,")
    print("sintegra.py e o mapa.json. Aqui nao ha o que conferir.")
    print()
    print("Rode a partir de:")
    print("  C:\\Users\\talita.silva\\Desktop\\APPS\\correcao_ie")
    print()
    print("Para usar em outro projeto, troque OBRIGATORIOS e MARCADORES no topo")
    print("deste arquivo pelos arquivos daquele projeto.")
    raise SystemExit(2)

# ------------------------------------------------------ 1. arquivos ------
secao("arquivos que precisam existir", 1)
for nome in OBRIGATORIOS:
    if (BASE / nome).is_file():
        print("  ok       %-24s %6.1f KB" % (nome, kb(BASE / nome)))
    else:
        print("  FALTA    %s" % nome)
        bloqueia.append("%s ausente: o app nao roda sem ele" % nome)

print()
for nome, para_que in OPCIONAIS:
    if (BASE / nome).is_file():
        print("  ok       %-24s %6.1f KB" % (nome, kb(BASE / nome)))
    else:
        print("  AVISO    %-24s (sem ele, %s)" % (nome, para_que))
        avisos.append("%s ausente: %s" % (nome, para_que))

# ----------------------------------------------------- 2. interpretador --
secao("interpretador", 2)
atual = sys.version_info[:2]
rotulo = "%d.%d" % atual
esperado = "%d.%d" % PYTHON_ESPERADO
if atual == PYTHON_ESPERADO:
    print("  ok       python %s, o mesmo da validacao" % rotulo)
else:
    print("  AVISO    python %s; o projeto foi validado em %s" % (rotulo, esperado))
    print("           pywinauto 0.6.9 e comtypes 1.5.0 sao de 2023 e podem nao")
    print("           ter wheel para %s: o pip install falha antes do build." % rotulo)
    print("           Para empacotar, crie o venv com:")
    print("             py -%s -m venv .venv" % esperado)
    avisos.append(
        "python %s em vez de %s: as versoes fixadas podem nao instalar"
        % (rotulo, esperado)
    )

# ------------------------------------------------- 3. versao dos modulos --
secao("versao dos modulos", 3)
for arquivo, trecho, garante in MARCADORES:
    conteudo = texto(arquivo)
    if not conteudo:
        print("  FALTA    %-16s %s" % (arquivo, garante))
        continue
    if trecho in conteudo:
        print("  ok       %-16s %s" % (arquivo, garante))
    else:
        print("  PENDENTE %-16s %s" % (arquivo, garante))
        avisos.append("%s sem '%s': %s" % (arquivo, trecho, garante))

# ------------------------------------------------------ 4. contrato ------
secao("contrato entre os modulos", 4)

campos, metodos = campos_da_dataclass(BASE / "simples.py", "Simples")
if not campos:
    print("  AVISO    simples.Simples nao encontrada ou nao parseavel")
    avisos.append("nao consegui ler a dataclass Simples em simples.py")
else:
    faltando = [a for a in USADO_DO_SIMPLES if a not in campos | metodos]
    if faltando:
        for nome in faltando:
            print("  BLOQUEIA simples.Simples sem %r (o painel le)" % nome)
        bloqueia.append(
            "simples.Simples sem %s: AttributeError ao clicar em Ler e verificar"
            % ", ".join(faltando)
        )
    else:
        print(
            "  ok       simples.Simples tem os %d campos que o painel le"
            % len(USADO_DO_SIMPLES)
        )

sys.path.insert(0, str(BASE))
try:
    from caminhos import ancorar

    ancorar()
except Exception:
    pass

try:
    import tipo_atividade

    params = list(inspect.signature(tipo_atividade.escolher).parameters)
    if len(params) >= 3:
        print(
            "  ok       tipo_atividade.escolher aceita tem_ie (%s)" % ", ".join(params)
        )
    else:
        print(
            "  AVISO    tipo_atividade.escolher com %d parametros (%s)"
            % (len(params), ", ".join(params))
        )
        avisos.append(
            "tipo_atividade.escolher sem tem_ie: o tipo fica '?' quando o CCC nao responde"
        )
except Exception as exc:
    print("  AVISO    nao consegui importar tipo_atividade: %s" % exc)

imports = (
    "caminhos",
    "tema",
    "leitor",
    "corretor",
    "sintegra",
    "fonte_cache",
    "fonte_automatica",
    "fonte_arquivo",
    "ccc",
    "simples",
    "ie_digito",
    "formatos_ie",
    "diagnostico",
    "tipo_atividade",
)
print()
falhou = []
for nome in imports:
    try:
        __import__(nome)
        print("  ok       import %s" % nome)
    except Exception as exc:
        print("  BLOQUEIA import %s: %s" % (nome, exc))
        falhou.append(nome)
if falhou:
    bloqueia.append("import falhou em: %s" % ", ".join(falhou))

# ---------------------------------------------------------- 5. mapa ------
secao("mapa.json", 5)
try:
    dados_mapa = json.loads((BASE / "mapa.json").read_text(encoding="utf-8"))
except Exception as exc:
    print("  BLOQUEIA mapa.json ilegivel: %s" % exc)
    bloqueia.append("mapa.json ilegivel: sem ele o leitor nao sabe onde ler")
    dados_mapa = {}

if dados_mapa:
    processo = dados_mapa.get("processo", "")
    campos_mapa = dados_mapa.get("campos") or dados_mapa.get("blocos") or {}
    auto_ids = set()
    for dados_papel in campos_mapa.values():
        if isinstance(dados_papel, dict):
            auto_ids.update(a for a in dados_papel.values() if a)
    papeis = ", ".join(sorted(campos_mapa)) or "(nenhum)"
    print("  processo : %s" % (processo or "FALTA"))
    print("  papeis   : %s" % papeis)
    print("  auto_id  : %d distintos" % len(auto_ids))
    if not processo:
        bloqueia.append("mapa.json sem 'processo': o leitor nao sabe qual app abrir")
        print("  BLOQUEIA sem a chave 'processo'")
    if not campos_mapa:
        bloqueia.append("mapa.json sem 'campos'/'blocos': mapa vazio")
        print("  BLOQUEIA sem 'campos' nem 'blocos'")
    if len(auto_ids) < 20:
        print("  AVISO    so %d auto_id: o mapa parece incompleto" % len(auto_ids))
        avisos.append(
            "mapa.json com %d auto_id: confira na outra maquina se o log mostra "
            "a mesma contagem" % len(auto_ids)
        )
    print()
    print("  O mapa e o unico arquivo que NAO se reconstroi: vem da inspecao do")
    print("  ERP. Leve-o, e na outra maquina confira no log se 'X de N auto_id'")
    print("  bate com o N daqui.")

# --------------------------------------------------------- 6. dados ------
secao("dados/", 6)
pasta_dados = BASE / "dados"
nomeados = [Path(c).name for c in CACHES]
if not pasta_dados.is_dir():
    print("  AVISO    dados/ nao existe; o app cria na primeira gravacao")
    avisos.append("pasta dados/ ausente: sera criada no primeiro uso")
else:
    try:
        teste = pasta_dados / ".escrita"
        teste.write_text("x", encoding="utf-8")
        teste.unlink()
        print("  ok       dados/ gravavel")
    except Exception as exc:
        print("  BLOQUEIA dados/ sem permissao de escrita: %s" % exc)
        bloqueia.append("dados/ sem permissao de escrita")

    for item in sorted(pasta_dados.iterdir()):
        marca = ""
        if item.name in nomeados:
            marca = "   NAO LEVAR (pode conter I.E. truncada)"
        print("  %-34s %7.1f KB%s" % (item.name, kb(item), marca))

    if not (pasta_dados / "ie_oficial.json").is_file():
        print("  AVISO    ie_oficial.json ausente: o modo auto fica so com o CCC")
        avisos.append(
            "dados/ie_oficial.json ausente: sem fonte offline no modo auto"
        )

# ----------------------------------------------------- 7. nao copiar -----
secao("o que NAO deve ser copiado", 7)
achados = set()
for item in BASE.rglob("*"):
    relativo = str(item.relative_to(BASE))
    if any(p in item.name for p in NAO_COPIAR) or ".venv" in relativo or "__pycache__" in relativo:
        achados.add(item)
if achados:
    for item in sorted(achados)[:14]:
        print("  excluir  %s" % item.relative_to(BASE))
    if len(achados) > 14:
        print("  ... e %d outro(s)" % (len(achados) - 14))
    avisos.append(
        "ha %d item(ns) de .venv/__pycache__/cache: copiar quebra o venv e leva "
        "I.E. truncada" % len(achados)
    )
else:
    print("  ok       nada de .venv, __pycache__, cache ou sobra")

copiaveis = [n for n in OBRIGATORIOS if (BASE / n).is_file()]
copiaveis += [n for n, _ in OPCIONAIS if (BASE / n).is_file()]
total = sum(kb(BASE / n) for n in copiaveis)
print()
print("  payload a transportar: %d arquivo(s), %.0f KB" % (len(copiaveis), total))

# ------------------------------------------------------- veredito ------
print()
print("=" * 64)
if bloqueia:
    print("BLOQUEIA O USO EM OUTRA MAQUINA: %d" % len(bloqueia))
    for item in bloqueia:
        print("  - %s" % item)
elif avisos:
    print("PODE LEVAR, COM RESSALVA: %d aviso(s)" % len(avisos))
    for item in avisos:
        print("  - %s" % item)
else:
    print("NADA BLOQUEIA: pode levar e empacotar.")
if avisos and bloqueia:
    print()
    print("AVISOS: %d" % len(avisos))
    for item in avisos:
        print("  - %s" % item)
print("=" * 64)