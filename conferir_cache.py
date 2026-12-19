"""conferir_cache.py - UFs com I.E. fora da largura documentada.

Varre os dois caches do app e responde tres perguntas:
    1. que larguras de I.E. aparecem em cada UF;
    2. quais registros divergem da largura documentada para aquela UF;
    3. se o mesmo CNPJ tem I.E. diferente nas duas camadas de cache.

POR QUE COMPARAR COM TABELA, E NAO COM A MAIORIA

    Em 18/12/2026 o CCC devolveu '100218849' para um CNPJ do RS cuja I.E.
    e '0100218849': a pagina renderiza a coluna como numero e perde o zero
    a esquerda.

    Se a fonte perder o zero de TODOS os registros de uma UF, o valor mais
    comum passa a ser o errado - e uma conferencia por maioria nao acusa
    nada. Por isso a comparacao e contra a largura documentada por UF.

    A fonte da tabela descreve o mesmo defeito: "uma IE mineira que comeca
    com 00 fica com 11 digitos e passa a parecer um CPF". RS nao era caso
    isolado; e o comportamento de qualquer estado de tamanho fixo quando a
    I.E. comeca com zero.

LARGURAS COM MAIS DE UM TAMANHO VALIDO

    BA (8 ou 9), PE (9 atual ou 14 antigo), RN (9 ou 10), RO (14, 9 nas
    antigas) e TO (9 ou 11). Para essas, qualquer um dos tamanhos e aceito.
    Acusar aqui seria alarme falso em cima de cliente real.

SP PRODUTOR RURAL

    O formato antigo comeca com P seguido de 12 digitos. Nao e numerico e
    nao ha digito a completar: cai em "nao numerica", para conferencia a
    parte, nunca em "largura errada".

O QUE "SUSPEITA" QUER DIZER

    Lista de conferencia, nao veredito. A tabela documental pode ter erro;
    o dado real nao. Cada suspeita precisa de uma consulta para decidir se
    o valor esta truncado ou se a tabela e que esta errada.

Uso:
    python conferir_cache.py
    python conferir_cache.py --uf MG
    python conferir_cache.py --detalhe
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

SIN = Path("dados") / "sintegra_cache.json"
CCC = Path("dados") / "cache_ccc.json"

# Larguras documentadas da I.E. por UF, sem pontuacao.
# Fonte: FiscalAPI, "guia das 27 UFs", atualizado em 06/11/2026.
# Conjunto com mais de um item = a UF aceita mais de um tamanho em uso.
LARGURAS = {
    "AC": {13},
    "AL": {9},
    "AM": {9},
    "AP": {9},
    "BA": {8, 9},
    "CE": {9},
    "DF": {13},
    "ES": {9},
    "GO": {9},
    "MA": {9},
    "MG": {13},
    "MS": {9},
    "MT": {11},
    "PA": {9},
    "PB": {9},
    "PE": {9, 14},
    "PI": {9},
    "PR": {10},
    "RJ": {8},
    "RN": {9, 10},
    "RO": {9, 14},
    "RR": {9},
    "RS": {10},
    "SC": {9},
    "SE": {9},
    "SP": {12},
    "TO": {9, 11},
}

ESPECIAIS = {"ISENTO", "ISENTA", "NAOCONTRIBUINTE", "SEMINSCRICAO"}


def _so_alnum(valor):
    return "".join(c for c in (valor or "") if c.isalnum()).upper()


def _fmt_cnpj(cnpj):
    d = "".join(c for c in (cnpj or "") if c.isdigit())
    if len(d) != 14:
        return d or "-"
    return "%s.%s.%s/%s-%s" % (d[:2], d[2:5], d[5:8], d[8:12], d[12:])


def _fmt_data(iso):
    texto = (iso or "").strip()
    if len(texto) >= 10 and texto[4] == "-" and texto[7] == "-":
        return "%s/%s/%s" % (texto[8:10], texto[5:7], texto[:4])
    return texto[:10] or "-"


def _ler(caminho, origem):
    """Le um cache e devolve os registros normalizados."""
    if not caminho.exists():
        return []
    try:
        bruto = json.loads(caminho.read_text(encoding="utf-8"))
    except Exception:
        return []
    if not isinstance(bruto, dict):
        return []

    # sintegra grava o dicionario de registros na raiz; ccc grava em "registros"
    registros = bruto.get("registros")
    if not isinstance(registros, dict):
        registros = bruto

    saida = []
    for chave, item in registros.items():
        if not isinstance(item, dict):
            continue
        uf = (item.get("uf") or "").strip().upper()[:2]
        cnpj = item.get("cnpj") or ""
        if not uf:
            for sep in (":", "|"):
                if sep in chave:
                    uf = chave.split(sep)[0].strip().upper()[:2]
                    break
        if not cnpj:
            for sep in (":", "|"):
                if sep in chave:
                    cnpj = chave.split(sep)[-1]
                    break
        saida.append(
            {
                "uf": uf,
                "cnpj": "".join(c for c in str(cnpj) if c.isdigit()),
                "ie": (item.get("ie") or "").strip(),
                "status": item.get("status") or "",
                "razao": (item.get("razao") or "").strip(),
                "quando": item.get("consultado_em") or item.get("quando") or "",
                "arquivo": origem,
            }
        )
    return saida


def classificar(reg):
    """(categoria, detalhe). Categorias:

    ok            largura numerica dentro do documentado
    suspeita      numerica, mas fora da largura documentada
    nao_numerica  ISENTO, prefixo P, letras - conferencia a parte
    sem_ie        status ok e nenhuma I.E. preenchida
    falha         a propria consulta nao respondeu
    """
    if reg["status"] not in ("ok", "nao_cadastrado_na_uf", "ambiguo"):
        return "falha", reg["status"] or "sem status"

    compacto = _so_alnum(reg["ie"])
    if not compacto:
        if reg["status"] == "nao_cadastrado_na_uf":
            return "sem_ie", "sem registro na UF"
        return "sem_ie", "status ok sem I.E."

    if compacto in ESPECIAIS:
        return "nao_numerica", compacto

    if not compacto.isdigit():
        return "nao_numerica", compacto

    esperado = LARGURAS.get(reg["uf"])
    if not esperado:
        return "ok", "%d digitos, UF fora da tabela" % len(compacto)

    if len(compacto) in esperado:
        return "ok", ""

    return "suspeita", "%d digitos, documentado %s" % (
        len(compacto),
        "/".join(str(n) for n in sorted(esperado)),
    )


def divergencias(registros):
    """Mesmo (UF, CNPJ) com I.E. diferente nas duas camadas.

    Uma camada de 30 dias guardando '100218849' e outra de 7 dias ja com
    '0100218849' e a prova de que o patch do ccc.py pegou - e de que o
    dado antigo continua vivo ate alguem limpar.
    """
    por_chave = defaultdict(dict)
    for r in registros:
        if r["ie"]:
            por_chave[(r["uf"], r["cnpj"])][r["arquivo"]] = r["ie"]
    saida = []
    for (uf, cnpj), valores in sorted(por_chave.items()):
        if len(valores) < 2:
            continue
        distintos = {_so_alnum(v) for v in valores.values()}
        if len(distintos) > 1:
            saida.append((uf, cnpj, valores))
    return saida


def relatorio(registros, uf_alvo=None, detalhe=False):
    if not registros:
        print("Nenhum registro encontrado.")
        print("Esperado em: %s" % SIN)
        print("             %s" % CCC)
        return 0

    por_uf = defaultdict(list)
    for r in registros:
        por_uf[r["uf"] or "??"].append(r)

    ufs = [uf_alvo] if uf_alvo else sorted(por_uf)
    for uf in ufs:
        if uf not in por_uf:
            print("\n%s: nenhum registro no cache." % uf)
            continue

    print("%-4s %-5s %-22s %-8s %-5s %s"
          % ("UF", "REG", "LARGURAS", "DOC", "FORA", "MAIS RECENTE"))
    print("-" * 76)

    suspeitas = []
    nao_numericas = []
    sem_ie = []

    for uf in ufs:
        if uf not in por_uf:
            continue
        itens = por_uf[uf]
        contagem = defaultdict(int)
        fora = 0
        recente = ""
        for r in itens:
            categoria, detalhe = classificar(r)
            compacto = _so_alnum(r["ie"])
            if compacto:
                contagem[len(compacto)] += 1
            if categoria == "suspeita":
                fora += 1
                suspeitas.append((r, detalhe))
            elif categoria == "nao_numerica":
                nao_numericas.append((r, detalhe))
            elif categoria == "sem_ie":
                sem_ie.append((r, detalhe))
            if r["quando"] > recente:
                recente = r["quando"]

        larguras = " ".join(
            "%d(%d)" % (n, q)
            for n, q in sorted(contagem.items(), key=lambda t: (-t[1], t[0]))
        ) or "-"
        doc = "/".join(str(n) for n in sorted(LARGURAS.get(uf, []))) or "-"
        print("%-4s %-5d %-22s %-8s %-5s %s"
              % (uf, len(itens), larguras, doc,
                 fora if fora else "-", _fmt_data(recente)))

    print()
    if suspeitas:
        print("SUSPEITAS: largura fora do documentado (%d)" % len(suspeitas))
        print("-" * 76)
        for r, detalhe in suspeitas:
            print("  %-2s %-20s IE %-14r %s"
                  % (r["uf"], _fmt_cnpj(r["cnpj"]), _so_alnum(r["ie"]), detalhe))
            if r["razao"]:
                print("     %s" % r["razao"][:64])
            print("     %s  |  %s" % (r["arquivo"], _fmt_data(r["quando"])))
    else:
        print("Nenhuma suspeita de largura.")

    if nao_numericas:
        print()
        print("NAO NUMERICAS: conferir a parte (%d)" % len(nao_numericas))
        print("-" * 76)
        for r, detalhe in nao_numericas:
            print("  %-2s %-20s %r" % (r["uf"], _fmt_cnpj(r["cnpj"]), detalhe))

    if sem_ie:
        print()
        print("SEM I.E. (%d)" % len(sem_ie))
        print("-" * 76)
        for r, detalhe in sem_ie:
            print("  %-2s %-20s %s" % (r["uf"], _fmt_cnpj(r["cnpj"]), detalhe))

    duplas = divergencias(registros)
    if duplas:
        print()
        print("MESMO CNPJ COM I.E. DIFERENTE NAS DUAS CAMADAS (%d)" % len(duplas))
        print("-" * 76)
        for uf, cnpj, valores in duplas:
            print("  %-2s %s" % (uf, _fmt_cnpj(cnpj)))
            for arquivo, valor in sorted(valores.items()):
                print("     %-26s %r" % (arquivo, _so_alnum(valor)))

    if detalhe:
        print()
        print("TODOS OS REGISTROS")
        print("-" * 76)
        for r in sorted(registros, key=lambda x: (x["uf"], x["cnpj"])):
            if uf_alvo and r["uf"] != uf_alvo:
                continue
            categoria, _ = classificar(r)
            print("  %-2s %-20s %-14r %-12s %s"
                  % (r["uf"], _fmt_cnpj(r["cnpj"]), _so_alnum(r["ie"]),
                     categoria, r["arquivo"]))

    print()
    print("Larguras documentadas, fonte FiscalAPI (06/11/2026).")
    print("'FORA' e lista de conferencia, nao veredito: a tabela pode estar")
    print("errada e o dado real nao. Confirme cada caso numa consulta.")
    return 0


def main():
    uf_alvo = None
    if "--uf" in sys.argv:
        posicao = sys.argv.index("--uf")
        if posicao + 1 < len(sys.argv):
            uf_alvo = sys.argv[posicao + 1].strip().upper()[:2]
            if uf_alvo not in LARGURAS:
                print("UF desconhecida: %s" % uf_alvo)
                return 1

    registros = _ler(SIN, "sintegra 30d") + _ler(CCC, "ccc 7d")
    return relatorio(registros, uf_alvo=uf_alvo, detalhe="--detalhe" in sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())