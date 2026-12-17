"""Diagnostico rapido. Mede cada etapa e falha em segundos, sem interface."""
import json
import time
from pathlib import Path

import psutil
from pywinauto import Application

CAMPO_TESTE = ("remetente", "ie")


def cronometrar(rotulo, funcao):
    inicio = time.time()
    try:
        resultado = funcao()
        print("  [OK   ] %-38s %5.2fs" % (rotulo, time.time() - inicio))
        return resultado
    except Exception as exc:
        print("  [FALHA] %-38s %5.2fs  %s"
              % (rotulo, time.time() - inicio, type(exc).__name__))
        raise


def main():
    print("=== 1. mapa.json ===")
    caminho = Path("mapa.json")
    if not caminho.exists():
        print("  [FALHA] mapa.json nao existe nesta pasta")
        return

    mapa = json.loads(caminho.read_text(encoding="utf-8"))
    processo = mapa.get("processo", "")
    campos = mapa.get("campos") or mapa.get("blocos") or {}
    total = sum(len(v) for v in campos.values() if isinstance(v, dict))

    print("  processo: %r" % processo)
    print("  papeis:   %d" % len(campos))
    print("  campos:   %d" % total)

    if not processo:
        print("\n  [FALHA] chave 'processo' vazia")
        return

    print("\n=== 2. o processo existe nesta maquina? ===")
    alvo = processo.lower()
    rodando = []
    for p in psutil.process_iter(["name", "pid"]):
        nome = (p.info.get("name") or "").lower()
        if nome and (nome == alvo or alvo in nome):
            rodando.append(p.info)

    if not rodando:
        print("  [FALHA] %s NAO esta rodando aqui" % processo)
        print("\n  processos com janela visivel agora:")
        vistos = set()
        for p in psutil.process_iter(["name", "pid"]):
            nome = p.info.get("name") or ""
            if nome and nome not in vistos and not nome.startswith("python"):
                vistos.add(nome)
        for nome in sorted(vistos)[:25]:
            print("    %s" % nome)
        print("\n  Se o sistema esta em area de trabalho remota, rode TUDO")
        print("  dentro do servidor. Daqui o pywinauto nunca vera os campos.")
        return

    print("  encontrado: %s" % ", ".join(
        "%s(pid %s)" % (r["name"], r["pid"]) for r in rodando))

    print("\n=== 3. conectar ===")
    app = cronometrar(
        "Application.connect",
        lambda: Application(backend="uia").connect(path=processo, timeout=5))

    print("\n=== 4. localizar a janela ===")
    janela = cronometrar(
        "window(title_re='.*CT-e.*')",
        lambda: app.window(title_re=".*CT-e.*"))
    print("  titulo: %r" % janela.window_text())

    print("\n=== 5. ler um campo ===")
    papel, nome = CAMPO_TESTE
    auto_id = (campos.get(papel) or {}).get(nome)
    print("  auto_id de %s.%s: %r" % (papel, nome, auto_id))

    if not auto_id:
        print("  [FALHA] mapa.json sem esse auto_id")
        return

    def ler():
        c = janela.child_window(auto_id=auto_id, control_type="Edit")
        c.wait("exists enabled", timeout=3)
        return c.get_value()

    valor = cronometrar("%s.get_value" % auto_id, ler)
    print("  valor: %r" % valor)

    print("\n=== 6. quantos campos Edit a janela tem ===")

    def contar():
        return sum(1 for c in janela.descendants()
                   if getattr(c.element_info, "control_type", "") == "Edit")

    print("  total: %d" % cronometrar("descendants(Edit)", contar))

    print("\n=== 7. botoes Editar Dados ===")

    def botoes():
        achados = []
        for b in janela.descendants(control_type="Button"):
            try:
                if "editar" in (b.window_text() or "").lower():
                    achei = b.rectangle()
                    achados.append((b.window_text(), achei.mid_point().y))
            except Exception:
                continue
        return achados

    lista = cronometrar("varrer Buttons", botoes)
    for nome_botao, y in lista:
        print("    %-20s y=%s" % (nome_botao, y))

    print("\n=== resumo ===")
    print("  se todas as etapas deram OK, o problema e a interface travando.")
    print("  use o painel.py com thread (abaixo).")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("\ninterrompido: %s: %s" % (type(exc).__name__, exc))