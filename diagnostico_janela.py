"""Diagnostico de leitura: o que cada janela do Cadastro expoe de fato.

Somente leitura. Nao importa leitor.py nem painel.py: o diagnostico fica
independente do codigo que esta sendo testado.
"""

import getpass
import json
from collections import Counter
from pathlib import Path

import psutil
from pywinauto import Application

mapa = json.loads(Path("mapa.json").read_text(encoding="utf-8"))
processo = mapa.get("processo", "")
campos = mapa.get("campos") or mapa.get("blocos") or {}

esperados = set()
for dados in campos.values():
    if isinstance(dados, dict):
        esperados.update(a for a in dados.values() if a)

print("processo no mapa : %r" % processo)
print("auto_id esperados: %d" % len(esperados))
print()

alvo = processo.lower()
achados = [
    (p.info.get("name"), p.info.get("pid"))
    for p in psutil.process_iter(["name", "pid"])
    if (p.info.get("name") or "").lower() == alvo
]
print("processos abertos:", achados or "NENHUM")
if not achados:
    raise SystemExit("O Cadastro nao esta rodando.")

try:
    dono = psutil.Process(achados[0][1]).username()
except Exception as exc:
    dono = "<erro: %s>" % exc
print("dono do Cadastro :", dono)
print("este terminal    :", getpass.getuser())
print()

app = Application(backend="uia").connect(path=processo, timeout=8)
janelas = app.windows()
print("janelas          : %d" % len(janelas))
print()

for indice, janela in enumerate(janelas):
    try:
        titulo = janela.window_text()
    except Exception as exc:
        titulo = "<erro: %s>" % exc
    try:
        classe = janela.class_name()
    except Exception:
        classe = "?"
    print("[%d] titulo=%r  classe=%r" % (indice, titulo, classe))

    try:
        descendentes = janela.descendants()
    except Exception as exc:
        print("     ERRO ao varrer: %s" % exc)
        print()
        continue

    tipos = Counter(
        getattr(c.element_info, "control_type", "") or "?" for c in descendentes
    )
    print(
        "     controles=%d  tipos=%s" % (len(descendentes), dict(tipos.most_common(8)))
    )

    edits = [
        c
        for c in descendentes
        if (getattr(c.element_info, "control_type", "") or "") == "Edit"
    ]
    ids = [getattr(c.element_info, "automation_id", "") or "" for c in edits]
    acertos = esperados & set(ids)
    print("     Edit=%d  acertos do mapa=%d" % (len(edits), len(acertos)))
    if ids:
        print("     ids na tela : %s" % sorted(set(i for i in ids if i))[:15])
    if acertos:
        print("     ACERTOS     : %s" % sorted(acertos)[:15])
    print()

print("papeis no mapa   :", ", ".join(campos))
