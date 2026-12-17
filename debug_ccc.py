"""Mostra a estrutura real do formulario do CCC e tenta a consulta.

Salva a resposta em resposta_ccc.html para inspecao.
"""

import re
import urllib.parse
import urllib.request

import ccc as mod

UA = mod.UA
URL = mod.URL
COOKIES = {}


def abrir(url, dados=None):
    pedido = urllib.request.Request(
        url,
        data=dados,
        headers={
            "User-Agent": UA,
            "Content-Type": "application/x-www-form-urlencoded",
            "Cookie": "; ".join("%s=%s" % kv for kv in COOKIES.items()),
        },
    )
    with urllib.request.urlopen(pedido, timeout=45) as resposta:
        for bruto in resposta.headers.get_all("Set-Cookie") or []:
            par = bruto.split(";")[0]
            if "=" in par:
                nome, valor = par.split("=", 1)
                COOKIES[nome.strip()] = valor.strip()
        return resposta.geturl(), resposta.read().decode("utf-8", "replace")


def tags(html, nome):
    return re.findall(r"<%s\b[^>]*>" % nome, html, re.I)


def resumo_selects(html):
    for nome, info in mod.selects_do_form(html).items():
        print(
            "  name=%-34s id=%-26s opcoes=%-3d selecionado=%r"
            % (nome[:34], info["id"][:26], len(info["opcoes"]), info["selecionado"])
        )


def sufixo(mapa, alvo):
    alvo = alvo.lower()
    for nome in mapa:
        if nome.lower().endswith(alvo):
            return nome
    return None


def montar(html, cnpj, uf, situacao="Todas"):
    ocultos, _ = mod.campos_do_form(html)
    selects = mod.selects_do_form(html)

    dados = dict(ocultos)
    dados.pop("__EVENTTARGET", None)
    dados["__EVENTTARGET"] = ""
    dados["__EVENTARGUMENT"] = ""

    # campos de texto: descobre o nome real por sufixo
    campo_cnpj = sufixo(ocultos, "txtcnpj") or sufixo(
        {n: 1 for n in re.findall(r'name="([^"]+)"', html)}, "txtcnpj"
    )
    campo_ie = sufixo({n: 1 for n in re.findall(r'name="([^"]+)"', html)}, "txtie")
    print("\ncampo CNPJ resolvido: %r" % campo_cnpj)
    print("campo IE   resolvido: %r" % campo_ie)

    if campo_cnpj:
        dados[campo_cnpj] = re.sub(r"\D", "", cnpj)
    if campo_ie:
        dados[campo_ie] = ""

    # selects
    for alvo, valor in (("cmduf", uf), ("cmdsituacao", situacao)):
        nome = sufixo(selects, alvo)
        if nome:
            escolhido = mod.valor_opcao(selects, nome, valor)
            if escolhido is not None:
                dados[nome] = escolhido
                print("select %-24s (%s) -> %r" % (nome, alvo, escolhido))

    # radios: apenas o de CNPJ, restrito ao proprio nome (nao sobrescreve grupo alheio)
    for tag in tags(html, "input"):
        if (mod._attr(tag, "type") or "").lower() != "radio":
            continue
        nome = mod._attr(tag, "name")
        valor = mod._attr(tag, "value")
        ident = mod._attr(tag, "id")
        rotulo = (valor + " " + ident).lower()
        print("radio: name=%r value=%r id=%r" % (nome, valor, ident))
        if nome and ("cnpj" in rotulo or "cnpj" in (ident or "").lower()):
            dados[nome] = valor or "rbt_cnpj"

    # botao de envio
    for tag in tags(html, "input"):
        if (mod._attr(tag, "type") or "").lower() in ("submit", "image"):
            nome = mod._attr(tag, "name")
            valor = mod._attr(tag, "value")
            if nome:
                dados[nome] = valor
                print("botao: name=%r value=%r" % (nome, valor))

    return dados


def main():
    cnpj = "39674645000145"
    uf = "SP"

    print("GET inicial...")
    url, html = abrir(URL)
    print("url final: %s" % url)
    print("bytes: %d\n" % len(html))

    print("FORM:")
    for tag in tags(html, "form"):
        print("  %s" % tag[:260])

    print("\nINPUTS:")
    for tag in tags(html, "input"):
        print(
            "  tipo=%-8s name=%-38s id=%-30s value=%-16r checked=%s"
            % (
                (mod._attr(tag, "type") or "text")[:8],
                mod._attr(tag, "name")[:38],
                mod._attr(tag, "id")[:30],
                mod._attr(tag, "value")[:16],
                bool(re.search(r"\bchecked\b", tag, re.I)),
            )
        )

    print("\nSELECTS:")
    resumo_selects(html)

    print("\nMontando POST...")
    dados = montar(html, cnpj, uf)

    print("\nCampos enviados (%d):" % len(dados))
    for chave in sorted(dados):
        if chave.startswith("__"):
            print("  %s=%s" % (chave, str(dados[chave])[:24]))
        else:
            print("  %s=%r" % (chave, dados[chave]))

    url2, resposta = abrir(URL, urllib.parse.urlencode(dados).encode("utf-8"))
    print("\nurl final do POST: %s" % url2)
    print("bytes da resposta: %d" % len(resposta))

    open("resposta_ccc.html", "w", encoding="utf-8").write(resposta)
    print("HTML salvo em resposta_ccc.html")

    linhas = mod.ler_resultado(resposta, cnpj, uf)
    print("\ngrade encontrada: %d linha(s)" % len(linhas))
    for linha in linhas:
        print("  %s" % linha)

    texto = re.sub(r"<[^>]+>", " ", resposta)
    texto = re.sub(r"\s+", " ", texto)
    print("\nresumo do texto da resposta (700 chars):")
    print("  %s" % texto[:700])


if __name__ == "__main__":
    main()
