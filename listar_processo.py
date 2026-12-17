"""Lista as janelas reais do Cadastro.exe e suas filhas de primeiro nivel."""
import json
from pathlib import Path

import psutil
from pywinauto import Application, Desktop


def carregar_processo():
    mapa = json.loads(Path("mapa.json").read_text(encoding="utf-8"))
    return mapa.get("processo", "Cadastro.exe")


def pids_do(nome):
    alvo = nome.lower()
    achados = []
    for p in psutil.process_iter(["name", "pid"]):
        n = (p.info.get("name") or "").lower()
        if n and (n == alvo or alvo in n):
            achados.append(p.info["pid"])
    return achados


def main():
    processo = carregar_processo()
    pids = pids_do(processo)

    print("=== processo ===")
    print("  configurado no mapa.json: %r" % processo)
    print("  pids encontrados:         %s" % (pids or "nenhum"))

    if not pids:
        print("\nO sistema nao esta rodando. Abra e rode de novo.")
        return

    print("\n=== 1. janelas do processo (pywinauto) ===")
    for pid in pids:
        print("\n  pid %d:" % pid)
        try:
            app = Application(backend="uia").connect(process=pid, timeout=5)
        except Exception as exc:
            print("    [falha ao conectar] %s" % exc)
            continue

        janelas = []
        try:
            janelas = app.windows()
        except Exception as exc:
            print("    [falha ao listar] %s" % exc)

        if not janelas:
            print("    nenhuma janela top-level exposta")
            continue

        for i, w in enumerate(janelas):
            try:
                titulo = w.window_text()
            except Exception:
                titulo = "(sem titulo acessivel)"
            try:
                tipo = w.element_info.control_type
            except Exception:
                tipo = "?"
            try:
                visivel = w.is_visible()
            except Exception:
                visivel = "?"

            print("    [%d] %-45r tipo=%-12s visivel=%s"
                  % (i, titulo[:45], tipo, visivel))

            try:
                filhas = w.children()
            except Exception:
                filhas = []

            for j, f in enumerate(filhas[:12]):
                try:
                    ftitulo = f.window_text()
                except Exception:
                    ftitulo = "(sem titulo)"
                try:
                    ftipo = f.element_info.control_type
                except Exception:
                    ftipo = "?"
                print("         (%d.%d) %-38r %s" % (i, j, ftitulo[:38], ftipo))

    print("\n=== 2. todas as janelas visiveis do desktop ===")
    vistos = set()
    for w in Desktop(backend="uia").windows():
        try:
            titulo = (w.element_info.name or "").strip()
            pid = w.process_id()
        except Exception:
            continue
        if not titulo or titulo in vistos:
            continue
        vistos.add(titulo)

        try:
            nome = psutil.Process(pid).name()
        except Exception:
            nome = "?"

        marca = "  <<< Cadastro" if any(
            str(p) == str(pid) for p in pids) else ""
        print("  pid %-7s %-22s %r%s"
              % (pid, nome[:22], titulo[:46], marca))

    print("\n=== 3. quantos campos Edit por janela do processo ===")
    for pid in pids:
        try:
            app = Application(backend="uia").connect(process=pid, timeout=5)
        except Exception:
            continue
        for w in app.windows():
            try:
                total = sum(1 for c in w.descendants()
                            if getattr(c.element_info, "control_type", "")
                            == "Edit")
                print("  %r -> %d campos Edit" % (w.window_text()[:40], total))
            except Exception as exc:
                print("  %r -> erro: %s" % (w.window_text()[:40], exc))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("\ninterrompido: %s: %s" % (type(exc).__name__, exc))