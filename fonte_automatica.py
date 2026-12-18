# -*- coding: utf-8 -*-
"""fonte_automatica.py - escolhe a fonte de consulta de I.E.

Existe porque o CCC da SEFAZ-BA cai de vez em quando, e nesse dia o
operador nao pode ficar sem o app.

Tres modos, todos devolvendo o que fonte_cache() devolve: uma funcao
consultar(uf, cnpj). Use o helper consultar() abaixo para chamar a
fonte sem se preocupar com a forma do retorno.

forcar=True tem precedencia sobre o modo: vai ao CCC sem cache, mesmo em
'auto'. E o que a caixa "ignorar cache" do painel precisa ligar - sem
isso o cache de baixo responde e o dado volta carimbado como novo.
"""

from caminhos import pasta_dados

MODOS = ("auto", "ccc", "arquivo")


def _dizer(avisar, texto):
    if avisar:
        avisar(texto)


def tem_arquivo():
    return (pasta_dados() / "ie_oficial.json").exists()


def consultar(fonte, uf, cnpj):
    """Chama a fonte aceitando funcao ou objeto com .consultar()."""
    metodo = getattr(fonte, "consultar", None)
    if callable(metodo):
        return metodo(uf, cnpj)
    return fonte(uf, cnpj)


def _abrir_arquivo(avisar=None):
    """Abre a fonte offline. Devolve None se o snapshot nao existir."""
    try:
        from fonte_arquivo import fonte_arquivo
    except Exception as exc:
        _dizer(
            avisar,
            "fonte_arquivo nao importou: %s: %s" % (type(exc).__name__, exc),
        )
        return None

    try:
        return fonte_arquivo()
    except Exception as exc:
        # carregar() levanta RuntimeError quando o json nao existe
        _dizer(avisar, "fonte_arquivo indisponivel: %s" % exc)
        return None


def abrir_fonte(modo="auto", avisar=None, forcar=False):
    """Devolve uma fonte consultavel: funcao consultar(uf, cnpj).

    modo: 'auto' | 'ccc' | 'arquivo'. Qualquer outro valor vira 'auto'.
    forcar=True ignora o cache e vai ao CCC ao vivo, em qualquer modo
    exceto 'arquivo', que ja e um retrato congelado.
    """
    from fonte_cache import (
        STATUS_DEGRADADO,
        STATUS_DISPONIVEL,
        alcancavel_detalhado,
        fonte_cache,
    )

    modo = (modo or "auto").strip().lower()
    if modo not in MODOS:
        modo = "auto"

    if modo == "arquivo":
        fonte = _abrir_arquivo(avisar)
        if fonte is not None:
            _dizer(avisar, "fonte: arquivo local (dados/ie_oficial.json)")
            return fonte
        _dizer(avisar, "fonte: arquivo indisponivel, caindo para o CCC")
        modo = "ccc"

    if forcar and modo != "arquivo":
        estado, motivo = alcancavel_detalhado()
        if estado != STATUS_DISPONIVEL:
            _dizer(
                avisar,
                "atencao: CCC %s - forcar a consulta pode demorar ou falhar" % motivo,
            )
        _dizer(avisar, "fonte: CCC sem cache (forcado)")
        return fonte_cache(avisar=avisar, forcar=True)

    if modo == "auto":
        estado, motivo = alcancavel_detalhado()

        if estado == STATUS_DISPONIVEL:
            _dizer(avisar, "fonte: CCC ao vivo")
            return fonte_cache(avisar=avisar)

        if estado == STATUS_DEGRADADO:
            _dizer(avisar, "CCC respondeu, mas esta indisponivel: %s" % motivo)
        else:
            _dizer(avisar, "CCC inacessivel: %s" % motivo)

        if tem_arquivo():
            fonte = _abrir_arquivo(avisar)
            if fonte is not None:
                _dizer(avisar, "fonte: arquivo local (dados/ie_oficial.json)")
                return fonte
        else:
            _dizer(avisar, "sem dados/ie_oficial.json: usando o cache local")
            _dizer(avisar, "para gerar o arquivo, numa maquina com acesso:")
            _dizer(avisar, "  python coletar_ie.py")

        _dizer(avisar, "fonte: cache local (fonte_cache)")
        return fonte_cache(avisar=avisar)

    _dizer(avisar, "fonte: CCC (fonte_cache)")
    return fonte_cache(avisar=avisar, forcar=forcar)


if __name__ == "__main__":
    import sys

    modo = sys.argv[1] if len(sys.argv) > 1 else "auto"
    uf = sys.argv[2] if len(sys.argv) > 2 else "SP"
    cnpj = sys.argv[3] if len(sys.argv) > 3 else "15511823000159"

    fonte = abrir_fonte(modo=modo, avisar=print)
    print("resultado:", consultar(fonte, uf, cnpj))
