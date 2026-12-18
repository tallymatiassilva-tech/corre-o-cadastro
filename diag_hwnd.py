"""Diz se a moldura MDI do Cadastro tem documento dentro, por HWND cru.

Nao usa UIA: a classe AfxWnd40 e host MFC e o UIA costuma devolver zero
filhos mesmo com documento aberto. EnumChildWindows trabalha com HWND real.
"""
import ctypes
import json
from ctypes import wintypes
from pathlib import Path

import psutil

user32 = ctypes.WinDLL("user32", use_last_error=True)
CB = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

user32.GetWindowThreadProcessId.argtypes = [
    wintypes.HWND,
    ctypes.POINTER(wintypes.DWORD),
]
user32.IsWindowVisible.argtypes = [wintypes.HWND]

mapa = json.loads(Path("mapa.json").read_text(encoding="utf-8"))
alvo = (mapa.get("processo") or "").lower()

pids = {
    p.info["pid"]
    for p in psutil.process_iter(["name", "pid"])
    if (p.info.get("name") or "").lower() == alvo
}
if not pids:
    raise SystemExit("Cadastro nao esta rodando.")
print("pids do Cadastro: %s\n" % sorted(pids))


def classe(h):
    b = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(h, b, 256)
    return b.value


def titulo(h):
    b = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(h, b, 512)
    return b.value


def pid_de(h):
    d = wintypes.DWORD()
    user32.GetWindowThreadProcessId(h, ctypes.byref(d))
    return d.value


def descendentes(h):
    out = []

    def cb(hwnd, _):
        out.append(hwnd)
        return True

    user32.EnumChildWindows(h, CB(cb), 0)
    return out


topo = []


def cb_topo(h, _):
    if pid_de(h) in pids and user32.IsWindowVisible(h):
        topo.append(h)
    return True


user32.EnumWindows(CB(cb_topo), 0)

for h in topo:
    desc = descendentes(h)
    print("== %r  [%s]" % (titulo(h)[:40], classe(h)))
    print("   descendentes = %d" % len(desc))

    contagem = {}
    for d in desc:
        c = classe(d)
        contagem[c] = contagem.get(c, 0) + 1
    for c, n in sorted(contagem.items(), key=lambda kv: -kv[1])[:10]:
        print("   %3d  %s" % (n, c))

    edits = [d for d in desc if "EDIT" in classe(d).upper()]
    if edits:
        print("   controles EDIT: %d" % len(edits))
        for e in edits[:6]:
            print("      %r" % titulo(e)[:40])
    print()