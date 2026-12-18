"""Confere o mapa.json contra a tela real, campo por campo. Somente leitura.

Use com um CT-e aberto. Se o UIA devolver zero controles para a moldura MFC,
cai para EnumChildWindows e separa "documento aberto e UIA cego" de
"documento nao carregado".
"""
import ctypes
import json
from ctypes import wintypes
from pathlib import Path

import psutil
from pywinauto import Application

user32 = ctypes.WinDLL("user32", use_last_error=True)
CB = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumChildWindows.argtypes = [wintypes.HWND, CB, wintypes.LPARAM]
user32.GetWindowThreadProcessId.argtypes = [
    wintypes.HWND,
    ctypes.POINTER(wintypes.DWORD),
]

dados = json.loads(Path("mapa.json").read_text(encoding="utf-8"))
processo = dados.get("processo", "")
campos = dados.get("campos") or dados.get("blocos") or {}

# so os campos que o leitor.py usa de fato
CRITICOS = {"cnpj", "ie", "uf"}

esperados = {}
criticos = set()
for papel, mapa in campos.items():
    if not isinstance(mapa, dict):
        continue
    for campo, aid in mapa.items():
        if not aid:
            continue
        esperados[aid] = "%s.%s" % (papel, campo)
        if campo in CRITICOS:
            criticos.add(aid)

print("processo        : %s" % processo)
print("auto_id no mapa : %d  (criticos: %d)" % (len(esperados), len(criticos)))
if dados.get("chave_auto_id"):
    print("chave_auto_id   : %s" % dados["chave_auto_id"])
print()

app = Application(backend="uia").connect(path=processo, timeout=8)

vistos = {}
for janela in app.windows():
    try:
        controles = janela.descendants()
    except Exception:
        continue
    for c in controles:
        aid = getattr(c.element_info, "automation_id", "") or ""
        if not aid or aid in vistos:
            continue
        try:
            valor = (c.get_value() or "").strip()
        except Exception:
            try:
                valor = (c.window_text() or "").strip()
            except Exception:
                valor = ""
        vistos[aid] = valor

acertos = esperados.keys() & vistos.keys()
acertos_criticos = criticos & vistos.keys()
faltando = [a for a in esperados if a not in vistos]
faltando_criticos = [a for a in criticos if a not in vistos]

print("auto_id vistos  : %d" % len(vistos))
print("acertos do mapa : %d de %d" % (len(acertos), len(esperados)))
print("acertos criticos: %d de %d" % (len(acertos_criticos), len(criticos)))
print()

if acertos:
    print("=== encontrados ===")
    for aid in sorted(acertos):
        marca = "*" if aid in criticos else " "
        print(" %s %-22s %-26s %r"
              % (marca, aid, esperados[aid], vistos[aid][:38]))
    print()

if faltando:
    print("=== NAO encontrados (%d) ===" % len(faltando))
    for aid in faltando:
        marca = "*" if aid in criticos else " "
        print(" %s %-22s %s" % (marca, aid, esperados[aid]))
    print()

sobrando = sorted(a for a in vistos if a and a not in esperados)
if sobrando:
    print("=== na tela, fora do mapa (%d) ===" % len(sobrando))
    for aid in sobrando[:30]:
        print("   %-22s %r" % (aid, vistos[aid][:38]))
    print()

if not acertos:
    print("=== nenhum acerto: conferindo por HWND ===")

    def classe(h):
        b = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(h, b, 256)
        return b.value

    for janela in app.windows():
        try:
            h = janela.handle
        except Exception:
            continue
        filhos = []

        def cb(w, _):
            filhos.append(w)
            return True

        user32.EnumChildWindows(h, CB(cb), 0)
        edits = [f for f in filhos if "EDIT" in classe(f).upper()]
        try:
            titulo = janela.window_text()[:30]
        except Exception:
            titulo = "?"
        print("  %r [%s]: descendentes=%d  EDIT=%d"
              % (titulo, classe(h), len(filhos), len(edits)))
        for e in edits[:8]:
            b = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(e, b, 256)
            print("      %s  %r" % (classe(e)[:38], b.value[:38]))
    print()
    print("  EDIT>0 na moldura = documento aberto e UIA cego.")
    print("  EDIT=0            = nenhum documento carregado.")