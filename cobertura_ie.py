"""cobertura_ie.py - quais UFs o ie_digito realmente confere.

Metodo: pega as IEs reais do cache, estraga o ultimo digito e ve se aviso()
reclama. Uma UF so tem rede de seguranca no painel se o modulo ACEITAR a
original em silencio e RECUSAR a alterada.

Por que importa: aviso() devolve '' tanto para "esta correto" quanto para
"nao sei". Uma UF fora da tabela do ie_digito parece perfeita em qualquer
documento, e o painel mostra OK porque o CCC respondeu - nao porque a I.E.
foi conferida. Medido em 18/12/2026: so SP recusou a alteracao, das 17 UFs
com I.E. no cache.

A I.E. passa antes por formatos_ie.normalizar: o CCC descarta zeros a
esquerda, e testar com o valor curto mediria o comprimento em vez do digito
verificador. Sem formatos_ie, roda com o valor cru e diz isso na saida.

Rode: python cobertura_ie.py
"""

import json
from collections import Counter
from pathlib import Path

import ie_digito

try:
    import formatos_ie
except Exception:
    formatos_ie = None


def caminho_do_cache():
    try:
        from caminhos import pasta_dados as _pasta

        return Path(_pasta()) / "sintegra_cache.json"
    except Exception:
        return Path("dados") / "sintegra_cache.json"


def ies_do_cache(caminho=None):
    """{uf: [ie, ...]} com as IEs validas do cache, sem repetir."""
    caminho = Path(caminho) if caminho else caminho_do_cache()
    if not caminho.exists():
        print("cache nao encontrado: %s" % caminho)
        print("rode o painel uma vez para popular o cache.")
        return {}
    try:
        bruto = json.loads(caminho.read_text(encoding="utf-8"))
    except Exception as exc:
        print("cache ilegivel: %s" % exc)
        return {}
    if not isinstance(bruto, dict):
        print("cache com formato inesperado")
        return {}

    vistas = {}
    for chave, item in bruto.items():
        if not isinstance(item, dict):
            continue
        if item.get("status") != "ok":
            continue
        uf = (item.get("uf") or str(chave).split(":")[0] or "").upper()[:2]
        ie = (item.get("ie") or "").strip()
        if not uf or not ie:
            continue
        if ie not in vistas.setdefault(uf, []):
            vistas[uf].append(ie)
    return vistas


def normalizada(uf, ie):
    """A I.E. no comprimento do cadastro estadual, quando ha regra."""
    if formatos_ie is None:
        return ie
    try:
        return formatos_ie.normalizar(uf, ie)[0]
    except Exception:
        return ie


def estragar(ie):
    """Troca o ultimo digito por outro, mantendo comprimento e prefixo.

    O digito verificador tem um valor so, entao qualquer outro digito no
    lugar dele torna a I.E. invalida - e um modulo que confere DV precisa
    reclamar.
    """
    if not ie or not ie.isdigit():
        return ""
    for novo in "9876543210":
        if novo != ie[-1]:
            return ie[:-1] + novo
    return ""


def testar_uf(uf, valores):
    """(cobertas, silenciosas, suspeitas, exemplo)."""
    cobertas = silenciosas = suspeitas = 0
    exemplo = ""

    for bruto in valores:
        valor = normalizada(uf, bruto)
        na_original = ie_digito.aviso(valor, uf) or ""
        alterada = estragar(valor)
        if not alterada:
            continue
        na_alterada = ie_digito.aviso(alterada, uf) or ""

        if na_original:
            # o modulo recusa uma I.E. que veio do CCC: ou a regra esta
            # errada, ou o valor esta curto e nao foi normalizado.
            suspeitas += 1
            exemplo = exemplo or "%s -> %s" % (valor, na_original[:34])
        elif na_alterada:
            cobertas += 1
            exemplo = exemplo or "%s -> %s" % (alterada, na_alterada[:34])
        else:
            silenciosas += 1
            exemplo = exemplo or "%s aceita em silencio" % alterada

    return cobertas, silenciosas, suspeitas, exemplo


def main():
    ies = ies_do_cache()
    if not ies:
        return

    if formatos_ie is None:
        print("formatos_ie nao encontrado: testando com a I.E. crua do cache.")
        print("O CCC descarta zeros a esquerda, entao o resultado pode medir")
        print("comprimento em vez de digito verificador.\n")

    print(
        "%-4s %4s %8s %10s %8s  %s"
        % ("UF", "IEs", "COBERTA", "SILENCIO", "SUSPEITA", "EXEMPLO")
    )
    print("-" * 100)

    cobertas_uf, mudas_uf, suspeitas_uf = [], [], []
    detalhe = Counter()

    for uf in sorted(ies):
        c, s, x, exemplo = testar_uf(uf, ies[uf])
        detalhe["cobertas"] += c
        detalhe["silenciosas"] += s
        detalhe["suspeitas"] += x
        if c:
            cobertas_uf.append(uf)
        if s and not c:
            mudas_uf.append(uf)
        if x:
            suspeitas_uf.append(uf)
        print("%-4s %4d %8d %10d %8d  %s" % (uf, len(ies[uf]), c, s, x, exemplo[:46]))

    print()
    print(
        "I.E. testadas: %d em %d UF(s)" % (sum(len(v) for v in ies.values()), len(ies))
    )
    print("confere o digito : %s" % (", ".join(cobertas_uf) or "nenhuma UF"))
    print("sem conferencia  : %s" % (", ".join(mudas_uf) or "nenhuma"))
    if suspeitas_uf:
        print("recusou I.E. real: %s" % ", ".join(suspeitas_uf))
        print("  -> regra do modulo divergente, ou valor curto nao normalizado")

    if not cobertas_uf:
        print()
        print("Nenhuma UF conferida: o aviso de digito do painel nao protege")
        print("documento nenhum. A unica checagem local possivel e comprimento.")


if __name__ == "__main__":
    main()
