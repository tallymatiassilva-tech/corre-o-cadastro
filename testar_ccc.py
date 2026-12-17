"""Testa variacoes do POST do CCC e mostra o texto visivel da resposta."""

import re
import urllib.parse
import urllib.request

import ccc as mod

URL = mod.URL
COOKIES = {}


def abrir(url, dados=None):
    pedido = urllib.request.Request(
        url,
        data=dados,
        headers={
            "User-Agent": mod.UA,
            "Content-Type": "application/x-www-form-urlencoded",
            "Cookie": "; ".join("%s=%s" % kv for kv in COOKIES.items()),
        },
    )
    with urllib.request.urlopen(pedido, timeout=45) as resposta:
        for bruto in resposta.headers.get_all("Set-Cookie") or []:
            par = bruto.split(";")[0]
            if "=" in par:
                n, v = par.split("=", 1)
                COOKIES[n.strip()] = v.strip()
        return resposta.read().decode("utf-8", "replace")


def texto_visivel(html):
    limpo = re.sub(r"(?is)<script.*?</script>", " ", html)
    limpo = re.sub(r"(?is)<style.*?</style>", " ", limpo)
    limpo = re.sub(r"(?s)<!--.*?-->", " ", limpo)
    limpo = re.sub(r"<[^>]+>", " ", limpo)
    return re.sub(r"\s+", " ", limpo).strip()


def tentar(rotulo, cnpj, uf, radio, formatado, todos_submits):
    html = abrir(URL)  # VIEWSTATE novo a cada tentativa
    ocultos, _ = mod.campos_do_form(html)
    selects = mod.selects_do_form(html)

    dados = dict(ocultos)
    dados["__EVENTTARGET"] = ""
    dados["__EVENTARGUMENT"] = ""
    dados["AplicarFiltro"] = "Aplicar Filtro"
    if todos_submits:
        dados["btn_GerarPlanilha"] = "Gerar Planilha"
        dados["btn_Imprimir"] = "Imprimir"

    dados["txtie"] = ""
    dados["txtCNPJ"] = ("39.674.645/0001-45") if formatado else re.sub(r"\D", "", cnpj)

    valor_uf = mod.valor_opcao(selects, "CmdUF", uf)
    if valor_uf is not None:
        dados["CmdUF"] = valor_uf

    valor_sit = mod.valor_opcao(selects, "CmdSituacao", "Todas")
    if valor_sit is not None:
        dados["CmdSituacao"] = valor_sit

    # ordenacao no valor padrao da tela
    dados["CmdOrdenacao"] = selects.get("CmdOrdenacao", {}).get("selecionado", "0")

    if radio:
        dados["cpf_cnpj"] = radio

    resposta = abrir(URL, urllib.parse.urlencode(dados).encode("utf-8"))
    texto = texto_visivel(resposta)
    linhas = mod.ler_resultado(resposta, cnpj, uf)

    sinais = [
        m
        for m in (
            "nenhum registro",
            "nao encontrad",
            "não encontrad",
            "informe",
            "obrigat",
            "inválid",
            "invalid",
            "captcha",
            "erro",
            "selecione",
            "preencha",
        )
        if m in texto.lower()
    ]

    print(
        "\n%-48s bytes=%-6d grade=%d sinais=%s"
        % (rotulo[:48], len(resposta), len(linhas), sinais or "-")
    )
    if linhas:
        for linha in linhas:
            print("    %s" % linha)
    print("    texto: %s" % texto[:260])
    return linhas, resposta, texto


def main():
    cnpj, uf = "39674645000145", "SP"

    tentativas = [
        ("A: so AplicarFiltro", dict(radio=None, formatado=False, todos_submits=False)),
        (
            "B: so AplicarFiltro + rbt_cpf",
            dict(radio="rbt_cpf", formatado=False, todos_submits=False),
        ),
        (
            "C: so AplicarFiltro + CNPJ formatado",
            dict(radio=None, formatado=True, todos_submits=False),
        ),
        ("D: tres submits", dict(radio=None, formatado=False, todos_submits=True)),
        (
            "E: rbt_cpf + formatado",
            dict(radio="rbt_cpf", formatado=True, todos_submits=False),
        ),
    ]

    ultimo_texto = ""
    for rotulo, opcoes in tentativas:
        try:
            linhas, resposta, texto = tentar(rotulo, cnpj, uf, **opcoes)
        except Exception as exc:
            print("\n%-48s ERRO: %s" % (rotulo[:48], exc))
            continue

        ultimo_texto = texto
        if linhas:
            open("funcionou.html", "w", encoding="utf-8").write(resposta)
            print("\n*** FUNCIONOU: %s" % rotulo)
            print("salvo em funcionou.html")
            print("\ntexto da resposta:")
            print("  %s" % texto[:1400])
            return

    open("ultima_resposta.html", "w", encoding="utf-8").write(resposta)
    print("\nnenhuma variacao retornou grade.")
    print("texto visivel da ultima resposta (1500 chars):")
    print("  %s" % ultimo_texto[:1500])
    print("\nsalvo em ultima_resposta.html")


if __name__ == "__main__":
    main()
