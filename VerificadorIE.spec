# -*- mode: python ; coding: utf-8 -*-
"""VerificadorIE.spec - build do executavel do Verificador de I.E. em CT-e.

    pyinstaller VerificadorIE.spec --noconfirm --clean

Cinco decisoes neste arquivo, e por que cada uma:

1. ONEDIR, nao onefile.
   onefile descompacta tudo numa pasta temporaria a cada abertura: o start
   atrasa varios segundos e e o formato que mais dispara antivirus
   corporativo. Em onedir os arquivos ficam ao lado do exe.

2. datas= VAZIO. mapa.json e dados/ NAO vao para dentro do executavel.
   O PyInstaller poe o conteudo de datas= em _internal, e tanto
   leitor.localizar_mapa() quanto caminhos.pasta_base() leem pela pasta do
   executavel. mapa.json em _internal nao seria encontrado: o app abriria e
   falharia no primeiro clique com "Falhou - veja o log abaixo", sem dizer
   qual arquivo faltou. O build.ps1 copia mapa.json e dados/ie_oficial.json
   para a raiz do app DEPOIS do pyinstaller.

3. collect_submodules para pywinauto e comtypes.
   Os dois carregam backend e proxy COM por import dinamico. Listar a mao
   sempre esquece um, e o efeito e falha em RUNTIME, nao no build.

4. O DLL do pywin32 entra explicito.
   Sem pythoncom3XX.dll o pywinauto importa e o app falha ao conectar.
   O nome carrega a versao do Python (3.12 -> pythoncom312.dll), por isso
   o glob em vez de caminho fixo.

5. console=True na primeira build.
   NAO e por causa de print(): com sys.stdout=None o print() e no-op por
   construcao, nao levanta excecao. E para ver o traceback se o proxy COM
   ou o UIA falharem na partida, em vez de o app sumir sem abrir.
   Depois de validar, troque para console=False e gere outra vez.

ANTES DE BUILDAR - proxy COM do comtypes.
   O comtypes gera o UIAutomationClient em tempo de execucao. Se o build
   acontecer antes, o comtypes.gen empacotado fica vazio e o app quebra com
   "CUIAutomation ausente". Rode uma vez no MESMO Python do build:

    python -c "from comtypes.client import GetModule; GetModule('{D3E34B21-9D75-4FC9-B56C-31920C8E47C6}')"

   O build.ps1 faz isso e aborta se falhar.
"""

import glob
import os

from PyInstaller.utils.hooks import collect_submodules


def _dlls_do_pywin32():
    """pythoncom3XX.dll e pywintypes3XX.dll, onde estiverem.

    O nome carrega a versao do Python, entao nao da para fixar o caminho.
    Procura no venv ativo e, como reserva, no site-packages do interpretador.
    """
    pastas = [
        os.path.join(os.environ.get("VIRTUAL_ENV", ""), "Lib", "site-packages", "pywin32_system32"),
        os.path.join(os.path.dirname(os.__file__), "site-packages", "pywin32_system32"),
    ]
    achados = []
    for pasta in pastas:
        if pasta and os.path.isdir(pasta):
            achados.extend(glob.glob(os.path.join(pasta, "*.dll")))
    return sorted(set(achados))


hiddenimports = (
    collect_submodules("pywinauto")
    + collect_submodules("comtypes")
    + [
        # proxy COM: gerado em tempo de execucao. Sem estas duas linhas o
        # modulo empacotado fica vazio e a falha aparece em runtime.
        "comtypes.gen",
        "comtypes.gen.UIAutomationClient",
        # rede e certificados
        "truststore",
        "certifi",
        "requests",
        "urllib3",
        # leitor.processo_rodando() importa psutil dentro da funcao
        "psutil",
        # pywin32
        "win32api",
        "win32gui",
        "win32con",
        "pywintypes",
        "pythoncom",
        # modulos do projeto que so aparecem dentro de funcao:
        # painel._obter_leitor faz "from leitor import Leitor"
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
    ]
)

a = Analysis(
    ["painel.py"],
    pathex=[],
    binaries=[(caminho, ".") for caminho in _dlls_do_pywin32()],
    datas=[],  # decisao 2: mapa.json e dados/ vao ao lado do exe
    hiddenimports=hiddenimports,
    hookspath=[],
    excludes=[
        "matplotlib",
        "numpy",
        "pandas",
        "scipy",
        "pytest",
        "IPython",
        "notebook",
        "tkinter.test",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="VerificadorIE",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,  # decisao 5: primeira build com console
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="VerificadorIE",
)