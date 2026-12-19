"""Confere o digito verificador da I.E. como filtro de sanidade.

FACHADA sobre formatos_ie. A regra nao mora mais aqui: existe uma unica
implementacao, em formatos_ie.CONFERIDORES, conferida contra I.E. reais do
cache. Este modulo so preserva a API de tres estados, que e melhor para quem
chama:

    True  -> o digito confere
    False -> nao confere, e o veredito e conclusivo
    None  -> nao da para conferir (UF sem regra, campo vazio, produtor rural)
             None NUNCA vira aviso: o modulo nao opina sobre o que nao sabe.

Por que nao manter a regra aqui: por tres vezes nesta sessao uma regra existiu
em dois arquivos e uma copia estava errada. A ultima foi o proprio SP, com
"11 menos o resto" em vez do ultimo algarismo do resto, e um unico verificador
em vez de dois. Regra duplicada nao fica certa duas vezes.

Diferenca de comportamento em relacao a versao anterior: o ES passou a
completar zeros antes da conta, porque a SEFAZ faz isso na validacao (regra
G188 do MOC CT-e 3.00). Sem completar, 27952 - que e 000027952, valida - era
recusada.

Teste rapido:  python ie_digito.py
"""

import formatos_ie

ESPECIAIS = {"ISENTO", "NAOCONTRIBUINTE", "ISENTA"}


def normalizar(valor):
    return "".join(c for c in (valor or "") if c.isalnum()).upper()


def eh_especial(ie):
    return normalizar(ie) in ESPECIAIS


def conferir(ie, uf):
    """Devolve (True | False | None, motivo)."""
    limpo = normalizar(ie)
    if not limpo:
        return None, "I.E. vazia"

    if eh_especial(limpo):
        return True, "excecao aceita: %s" % limpo

    if limpo.startswith("P") and limpo[1:].isdigit():
        return None, "produtor rural, fora desta regra"

    uf = (uf or "").strip().upper()[:2]
    if not formatos_ie.tem_regra_de_digito(uf):
        return None, "sem regra local para %s" % (uf or "UF vazia")

    if not limpo.isdigit():
        return False, "I.E. com caractere nao numerico"

    aviso = formatos_ie.conferir_digito(uf, limpo)
    if aviso:
        return False, aviso
    return True, "digito confere em %s" % uf


def aviso(ie, uf):
    """Texto curto para a coluna, ou "" quando nao ha o que avisar."""
    ok, motivo = conferir(ie, uf)
    if ok is False:
        return motivo
    return ""


if __name__ == "__main__":
    casos = [
        ("110042490114", "SP", "exemplo publicado pela SEFAZ-SP"),
        ("127497290110", "SP", "remetente de CT-e autorizado"),
        ("312210513110", "SP", "tomador de CT-e autorizado"),
        ("636595774114", "SP", "tomador lido na tela"),
        ("110042491114", "SP", "9o digito trocado, DEVE recusar"),
        ("110042490115", "SP", "12o digito trocado, DEVE recusar"),
        ("127497290100", "SP", "12o digito trocado, DEVE recusar"),
        ("085072524", "ES", "I.E. capixaba valida"),
        ("085072525", "ES", "9o digito trocado, DEVE recusar"),
        ("27952", "ES", "curta: 000027952, DEVE passar"),
        ("262060396", "SC", "destinatario, UF sem regra aqui"),
        ("ISENTO", "AM", "excecao aceita"),
        ("000000000000", "SP", "campo em branco do sistema"),
        ("P123456789", "MG", "produtor rural"),
    ]
    print()
    for ie, uf, nota in casos:
        ok, motivo = conferir(ie, uf)
        marca = {True: "ok", False: "NAO CONFERE", None: "nao conferivel"}[ok]
        print("  %-14s %-3s %-14s %-46s %s" % (ie, uf, marca, motivo, nota))
    print()