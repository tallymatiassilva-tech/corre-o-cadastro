"""Confere o digito verificador da I.E. como filtro de sanidade.

NAO substitui consulta a SEFAZ. Ele so prova que o numero e internamente
coerente. Quem diz se a inscricao existe e o cadastro da UF.

Hoje so SP. As demais UFs devolvem None ("nao conferivel"), e None nunca
vira aviso: o modulo nao opina sobre o que nao sabe.

Motivo de existir: o CCC devolve o que ja esta na tela. Quando a I.E. da
tela esta errada, a consulta ecoa o erro e o painel mostra OK. Foi o que
aconteceu com 636595774114 do tomador neste caso.

Teste rapido:  python ie_digito.py
"""

ESPECIAIS = {"ISENTO", "NAOCONTRIBUINTE", "ISENTA"}


def normalizar(valor):
    return "".join(c for c in (valor or "") if c.isalnum()).upper()


def eh_especial(ie):
    return normalizar(ie) in ESPECIAIS


def sequencia_repetida(digitos):
    return len(digitos) > 1 and len(set(digitos)) == 1


def _dv_sp(digitos):
    """12 digitos. Pesos 1 e 3 alternados nos 11 primeiros, mod 11.
    Resto 0 ou 1 -> digito 0."""
    soma = 0
    for i, c in enumerate(digitos[:11]):
        soma += int(c) * (1 if i % 2 == 0 else 3)
    dv = 11 - (soma % 11)
    return 0 if dv >= 10 else dv


REGRAS = {"SP": (12, _dv_sp)}


def conferir(ie, uf):
    """Devolve (True | False | None, motivo).

    True  -> digito confere
    False -> nao confere
    None  -> nao da para conferir aqui (UF sem regra, campo vazio)
    """
    limpo = normalizar(ie)
    if not limpo:
        return None, "I.E. vazia"

    if eh_especial(limpo):
        return True, "excecao aceita: %s" % limpo

    if limpo.startswith("P") and limpo[1:].isdigit():
        return None, "produtor rural, fora desta regra"

    uf = (uf or "").strip().upper()
    if uf not in REGRAS:
        return None, "sem regra local para %s" % (uf or "UF vazia")

    tamanho, calcula = REGRAS[uf]
    if not limpo.isdigit():
        return False, "I.E. com caractere nao numerico"
    if len(limpo) != tamanho:
        return False, "tem %d digitos, %s usa %d" % (len(limpo), uf, tamanho)
    if sequencia_repetida(limpo):
        return False, "sequencia repetida, nao e I.E."
    if calcula(limpo) != int(limpo[-1]):
        return False, "digito verificador nao confere"

    return True, "digito confere em %s" % uf


def aviso(ie, uf):
    """Texto curto para a coluna, ou "" quando nao ha o que avisar.

    So devolve algo quando a conferencia foi conclusiva e falhou.
    """
    ok, motivo = conferir(ie, uf)
    if ok is False:
        return motivo
    return ""


if __name__ == "__main__":
    casos = [
        ("127497290110", "SP", "remetente do caso"),
        ("312210513110", "SP", "tomador do caso, CCC disse OK"),
        ("636595774114", "SP", "tomador lido na tela"),
        ("262060396", "SC", "destinatario, UF sem regra aqui"),
        ("ISENTO", "AM", "excecao aceita"),
        ("000000000000", "SP", "campo em branco do sistema"),
    ]
    print()
    for ie, uf, nota in casos:
        ok, motivo = conferir(ie, uf)
        marca = {True: "ok", False: "NAO CONFERE", None: "nao conferivel"}[ok]
        print("  %-14s %-3s %-18s %s" % (ie, uf, marca, motivo))
    print()
