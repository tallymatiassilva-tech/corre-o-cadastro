"""Diagnostico de rede ate o CCC. Nao altera nada, so informa."""
import os
import socket
import urllib.request

HOST = "hnfe.sefaz.ba.gov.br"
CAMINHO = "/servicos/nfenc/Modulos/Geral/NFENC_consulta_cadastro_ccc.aspx"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")


def proxy_do_windows():
    try:
        import winreg
    except ImportError:
        return "nao disponivel"
    chave = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, chave) as k:
            ativo, _ = winreg.QueryValueEx(k, "ProxyEnable")
            if not ativo:
                return "desativado"
            servidor, _ = winreg.QueryValueEx(k, "ProxyServer")
            return servidor or "ativo sem endereco"
    except Exception as exc:
        return "erro: %s" % exc


def marcar(ok, titulo, detalhe=""):
    print("[%s] %-28s %s" % ("OK   " if ok else "FALHA", titulo, detalhe))
    return ok


def testar_porta(porta):
    try:
        conexao = socket.create_connection((HOST, porta), timeout=10)
        conexao.close()
        return marcar(True, "porta %d" % porta, "aceita conexao")
    except Exception as exc:
        return marcar(False, "porta %d" % porta, str(exc))


def testar_get(esquema, usar_proxy):
    url = "%s://%s%s" % (esquema, HOST, CAMINHO)
    rotulo = "GET %s (%s)" % (esquema, "proxy do sistema" if usar_proxy else "sem proxy")
    try:
        if usar_proxy:
            caixa = urllib.request.build_opener()
        else:
            caixa = urllib.request.build_opener(
                urllib.request.ProxyHandler({}))
        pedido = urllib.request.Request(url, headers={"User-Agent": UA})
        with caixa.open(pedido, timeout=30) as resposta:
            corpo = resposta.read()
        return marcar(True, rotulo, "%d bytes" % len(corpo))
    except Exception as exc:
        return marcar(False, rotulo, "%s: %s" % (type(exc).__name__, exc))


def main():
    print("Host: %s\n" % HOST)

    try:
        marcar(True, "DNS", socket.gethostbyname(HOST))
    except Exception as exc:
        marcar(False, "DNS", str(exc))

    marcar(True, "proxy do Windows", proxy_do_windows())

    ambiente = {k: v for k, v in os.environ.items()
                if "PROXY" in k.upper() and v}
    marcar(True, "proxy no ambiente", ambiente or "nenhum")

    print()
    testar_porta(443)
    testar_porta(80)

    print()
    testar_get("https", False)
    testar_get("http", False)
    testar_get("https", True)

    print("\nSe https sem proxy funcionar e o ccc.py ainda falhar,")
    print("o problema esta na URL do ccc.py, nao na rede.")


if __name__ == "__main__":
    main()