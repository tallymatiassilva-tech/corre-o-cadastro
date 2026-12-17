"""Mapeia os campos reais da janela do Cadastro.exe e confere o mapa.json."""
import json
from pathlib import Path

import psutil
from pywinauto import Application


def pids_do(nome):
    alvo = (nome or "").lower()
    return [p.info["pid"] for p in psutil.process_iter(["name", "pid"])
            if (p.info.get("name") or "").lower() == alvo]


def edts_da(janela):
    achados = []
    for c in janela.descendants():
        info = c.element_info
        if getattr(info, "control_type", "") != "Edit":
            continue
        try:
            r = c.rectangle()
            y, x = r.mid_point().y, r.mid_point().x
        except Exception:
            y = x = 0
        valor = ""
        for leitura in ("get_value", "window_text"):
            try:
                v = getattr(c, leitura)()
                if v:
                    valor = v
                    break
            except Exception:
                continue
        achados.append({
            "auto_id": getattr(info, "automation_id", "") or "",
            "y": y, "x": x,
            "valor": (valor or "").replace("\n", " ")[:38],
        })
    achados.sort(key=lambda d: (d["y"], d["x"]))
    return achados


def main():
    mapa = json.loads(Path("mapa.json").read_text(encoding="utf-8"))
    processo = mapa.get("processo", "Cadastro.exe")
    campos = mapa.get("campos") or mapa.get("blocos") or {}

    pids = pids_do(processo)
    if not pids:
        print("%s nao esta rodando." % processo)
        return

    pid = pids[0]
    app = Application(backend="uia").connect(process=pid, timeout=5)

    print("=== 1. escolhendo a janela com mais campos ===")
    melhor, mais = None, -1
    for i, w in enumerate(app.windows()):
        try:
            n = sum(1 for c in w.descendants()
                    if getattr(c.element_info, "control_type", "") == "Edit")
            titulo = (w.window_text() or "").strip()
        except Exception:
            n, titulo = 0, "?"
        print("  [%d] %-24r %d campos" % (i, titulo[:24], n))
        if n > mais:
            melhor, mais = w, n

    if melhor is None or mais == 0:
        print("\nnenhuma janela com campos. O CT-e esta aberto?")
        return

    print("\nusando a janela com %d campos" % mais)

    print("\n=== 2. janelas internas com 'CT-e' no titulo ===")
    achou = False
    try:
        for w in melhor.descendants(control_type="Window"):
            try:
                t = w.window_text() or ""
            except Exception:
                continue
            if "ct-e" in t.lower() or "cte" in t.lower():
                print("  %r" % t)
                achou = True
    except Exception:
        pass
    if not achou:
        print("  nenhuma janela interna com esse titulo (o painel pode ser "
              "UserControl, nao janela)")

    print("\n=== 3. campos Edit na ordem da tela ===")
    edts = edts_da(melhor)
    print("  %-4s %-30s %-6s %-6s %s"
          % ("#", "AUTO_ID", "Y", "X", "VALOR"))
    print("  " + "-" * 88)
    for i, e in enumerate(edts):
        print("  %-4d %-30s %-6d %-6d %s"
              % (i, e["auto_id"][:30] or "(vazio)", e["y"], e["x"],
                 e["valor"] or "(vazio)"))

    print("\n=== 4. conferencia do mapa.json (%d auto_ids) ==="
          % sum(len(v) for v in campos.values() if isinstance(v, dict)))
    presentes = {e["auto_id"] for e in edts if e["auto_id"]}
    por_id = {e["auto_id"]: e for e in edts if e["auto_id"]}
    faltando = []

    for papel, dados in campos.items():
        if not isinstance(dados, dict):
            continue
        print("  -- %s" % papel)
        for campo, auto_id in dados.items():
            if not isinstance(auto_id, str) or not auto_id:
                continue
            if auto_id in presentes:
                e = por_id[auto_id]
                print("     [OK     ] %-12s %-22s y=%-5d %r"
                      % (campo, auto_id, e["y"], e["valor"] or ""))
            else:
                faltando.append((papel, campo, auto_id))
                print("     [AUSENTE] %-12s %-22s" % (campo, auto_id))

    print("\n=== 5. botoes ===")
    try:
        for b in melhor.descendants(control_type="Button"):
            try:
                texto = (b.window_text() or "").strip()
                if not texto:
                    continue
                r = b.rectangle()
                print("  %-32r y=%-6d x=%d"
                      % (texto[:32], r.mid_point().y, r.mid_point().x))
            except Exception:
                continue
    except Exception as exc:
        print("  erro: %s" % exc)

    print("\n=== resumo ===")
    print("  campos Edit na janela: %d" % len(edts))
    print("  auto_ids distintos:    %d" % len(presentes))
    if faltando:
        print("  AUSENTES no mapa:      %d" % len(faltando))
        for papel, campo, auto_id in faltando:
            print("    %s.%s -> %s" % (papel, campo, auto_id))
    else:
        print("  mapa.json CONFERE com a tela")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("\ninterrompido: %s: %s" % (type(exc).__name__, exc))