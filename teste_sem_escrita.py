"""Falha se qualquer modulo do app puder escrever na tela do Cadastro.

Guarda estatica por AST. Le com utf-8-sig para nao confundir o BOM com
codigo. Avisa quando um arquivo nao compila, mas isso nao e violacao.
"""

import ast
from pathlib import Path

PROIBIDOS = {
    "set_edit_text",
    "type_keys",
    "send_keys",
    "click_input",
    "double_click_input",
    "send_keystrokes",
}

IGNORAR = (
    "teste_",
    "testes_",
    "diag_",
    "diagnostico",
    "tela_falsa",
    "escrita_segura",
    "_preencher_arquivado",
    "_leitor_tela_arquivado",
)

falhas = []
ilegiveis = []
varridos = 0

for caminho in sorted(Path(".").glob("*.py")):
    if caminho.name.startswith(IGNORAR):
        continue
    varridos += 1

    bruto = caminho.read_text(encoding="utf-8-sig", errors="replace")
    try:
        arvore = ast.parse(bruto, filename=caminho.name)
    except SyntaxError as exc:
        ilegiveis.append("%s: %s (linha %s)" % (caminho.name, exc.msg, exc.lineno))
        continue

    for no in ast.walk(arvore):
        if isinstance(no, ast.Attribute) and no.attr in PROIBIDOS:
            falhas.append("%s:%d  .%s" % (caminho.name, no.lineno, no.attr))
        elif isinstance(no, ast.Name) and no.id in PROIBIDOS:
            falhas.append("%s:%d  %s" % (caminho.name, no.lineno, no.id))

print("arquivos varridos: %d" % varridos)

if ilegiveis:
    print("\nnao consegui analisar (conferir manualmente):")
    for linha in ilegiveis:
        print("  " + linha)

if falhas:
    print("\nESCRITA DETECTADA - a build nao deve sair:")
    for linha in falhas:
        print("  " + linha)
else:
    print("\nnenhuma primitiva de escrita no codigo de producao")
