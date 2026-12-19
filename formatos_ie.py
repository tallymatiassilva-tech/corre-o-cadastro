"""formatos_ie.py - comprimento e digito da Inscricao Estadual por UF.

PAPEL DESTE MODULO: avisar, nunca corrigir.

O que decide o valor gravado e o MOC CT-e 3.00, regra G188, sobre a I.E. do
destinatario (ha regra equivalente para os outros papeis):

    "Antes da validacao, a IE devera ser normalizada, na aplicacao da SEFAZ,
     com o acrescimo de zeros nao significativos previstos na definicao do
     formato da IE se necessario. Ex.: IE informada 130000019, formato da IE:
     NNNNNNNNNND, a IE deve ser padronizada para 00130000019, com o acrescimo
     dos zeros nao significativos necessarios para a validacao do digito
     verificador."

Completar zero e tarefa da SEFAZ. Fazer isso aqui seria refazer, com regra
propria, o que ela ja faz - e divergir dela quando a UF aceita mais de um
comprimento. Pior: o valor copiado deixaria de ser o que a fonte devolveu.

Entao:

    copiar()          devolve a I.E. exatamente como o CCC devolveu
    conferir()        avisa sobre o comprimento, sem alterar nada
    conferir_digito() confere o digito verificador, onde ha regra

A conferencia de digito completa com zeros internamente, porque a conta exige
o numero no formato do estado - e o MOC manda exatamente isso. Esse valor
completado existe so dentro do calculo e nunca volta para quem chama.

REGRAS DE DIGITO IMPLEMENTADAS: as sete UF que aparecem no cache.

    CE  2 valores do cache            069161135, 069888949
    DF  5 do cache + exemplo oficial  0844937300104, 0817406700147,
                                      0855930900110, 0746217100107,
                                      0848215000167, 0730000100109
    ES  5 valores do cache            085072524, 084868929, 085184900,
                                      084450525, 000027952
    MG  1 canonica + 3 do cache       0623079040081, 0049707030011,
                                      0043558230027, 0623345680083
    PE  exemplo trabalhado da Sefaz   032141840
    SP  1 oficial + 3 do cache        110042490114, 127497290110,
                                      312210513110, 636595774114
    MT  NENHUM VALOR REAL. Ver abaixo.

MT e a unica regra deste arquivo que nao foi conferida contra I.E. de Mato
Grosso. Ela veio da transcricao da tabela do SINTEGRA, e a mesma transcricao
reproduz corretamente as regras de ES, PE e DF - cinco sequencias de pesos
identicas as que este arquivo ja tinha, derivadas de dados reais. Isso
calibra a fonte, mas nao substitui o teste. Se --testar acusar erro na I.E.
de MT do cache, a regra ou o dado esta errado, e as duas hipoteses precisam
ser separadas antes de confiar.

Historico de correcoes erradas neste arquivo, para nao repetir:

    1. Havia PREFIXOS = {"ES": ("08", "11")} e alarme para valores com muitos
       zeros, rotulados como "provavelmente lixo". O caso real 27952, da BEL
       MICRO TECNOLOGIA S/A, provou o contrario: 000027952 tem digito 2 e
       confere pela regra do ES. O prefixo vinha de observacao de amostra.
    2. A versao seguinte completava zeros antes de copiar. Contrariava o MOC.
    3. A terceira delegava o digito a um digitos_ie.py importado dentro de
       try/except. O arquivo nunca existiu em disco, o import falhava calado e
       tem_regra_de_digito respondia False para toda UF.
    4. A quarta chamava o ie_digito para SP, cuja regra paulista estava errada
       e acusava digito invalido em I.E. valida.
    5. A quinta implementou MG de memoria, sem testar.
    6. A sexta implementou CE, DF e PE contra valores reais e deixou MT fora.
    7. A setima implementa MT pela fonte. Corrigiu um defeito que teria
       passado: MT conta sempre sobre 11 digitos, e usar o menor comprimento
       aceito (9) recusaria toda I.E. mineira-de-MT de 9 digitos.

Rode: python formatos_ie.py              auditoria de comprimento e digito
      python formatos_ie.py --testar     valida as regras contra o cache
      python formatos_ie.py --conhecidos valida contra I.E. de referencia
      python formatos_ie.py --pendentes  mostra UF ainda sem regra de digito
"""
import re
import unicodedata
from collections import Counter

# ------------------------------------------------------------ comprimentos --
# UF -> comprimentos aceitos no cadastro estadual.
#
# CE 9, DF 13, ES 9, MG 13, PE 9 (Portaria SF 087/2007, que reduziu de 14).
# MT 11 (numeracao atual) e 9 (numeracao anterior, os mesmos 11 com dois
# zeros a esquerda). SP 12 (9o e 12o digitos verificadores); alguns cadastros
# usam 13.
COMPRIMENTOS = {
    "CE": (9,),
    "DF": (13,),
    "ES": (9,),
    "MG": (13,),
    "MT": (11, 9),
    "PE": (9,),
    "SP": (12, 13),
}

# UF -> comprimento para onde a I.E. e completada na conta do digito.
# Ausente aqui significa "o menor comprimento aceito".
#
# MT e o unico caso: a regra sempre conta sobre 11 digitos, qualquer que seja
# a forma que chegou. Usar o menor aceito (9) faria a conta sobre 9 digitos e
# recusaria toda I.E. de MT de 9 digitos por "esperado 11".
TAMANHO_CALCULO = {"MT": 11}

# Valores legitimos que nao sao numero e nunca devem ser completados.
ESPECIAIS = {
    "ISENTO",
    "NAO CONTRIBUINTE",
    "SEM IE",
    "NAO INSCRITO",
}


def sem_acento(valor):
    return (
        unicodedata.normalize("NFKD", valor or "")
        .encode("ascii", "ignore")
        .decode()
    )


def eh_especial(ie):
    return sem_acento(ie).strip().upper() in ESPECIAIS


def so_digitos(valor):
    return re.sub(r"\D", "", valor or "")


def formatos(uf):
    """Comprimentos aceitos. () quando nao ha regra conferida."""
    return COMPRIMENTOS.get((uf or "").strip().upper()[:2], ())


def _alvo(uf):
    """Comprimento para onde a I.E. e completada."""
    if uf in TAMANHO_CALCULO:
        return TAMANHO_CALCULO[uf]
    aceitos = formatos(uf)
    return min(aceitos) if aceitos else 0


def _como_a_sefaz_completa(uf, ie):
    """Forma completada, SO para calcular o digito e para aparecer em mensagem.

    Nunca devolva isto como valor a gravar: quem normaliza o campo e a SEFAZ.
    """
    alvo = _alvo(uf)
    valor = (ie or "").strip()
    if not alvo or not valor.isdigit():
        return valor
    return valor.zfill(alvo) if len(valor) < alvo else valor


def _digito_modulo11(soma):
    """11 - (soma % 11), com 10 ou 11 virando 0.

    E a rotina E do SINTEGRA: o DV nao passa de um algarismo, entao os dois
    resultados de dois digitos viram zero.
    """
    digito = 11 - (soma % 11)
    return "0" if digito >= 10 else str(digito)


def _digito_resto_01(soma):
    """Resto 0 ou 1 resulta 0; nos demais, 11 menos o resto."""
    resto = soma % 11
    return 0 if resto in (0, 1) else 11 - resto


# -------------------------------------------------------- digito: regra CE --
# 9 digitos, verificador no 9o. Modulo 11 com pesos 9 a 2 sobre os 8
# primeiros; resto 0 ou 1 resulta digito 0.
#
# O SINTEGRA agrupa CE e ES entre os "primeiros treze casos" com identicos f,
# Md e TP - o que preve a mesma regra, e e o que os dados confirmam.
#
# Conferida contra os dois valores do cache:
#   069161135  soma 160 resto 6 digito 5   confere
#   069888949  soma 266 resto 2 digito 9   confere
PESOS_CE = (9, 8, 7, 6, 5, 4, 3, 2)


def conferir_ce(ie):
    d = so_digitos(ie)
    if len(d) != 9:
        return "CE: %d digitos, esperado 9" % len(d)
    soma = sum(int(x) * p for x, p in zip(d[:8], PESOS_CE))
    resto = soma % 11
    esperado = 0 if resto in (0, 1) else 11 - resto
    if esperado != int(d[8]):
        return "CE: digito nao confere (calculado %d, informado %s)" % (
            esperado,
            d[8],
        )
    return ""


# -------------------------------------------------------- digito: regra DF --
# 13 digitos: 11 de base e 2 verificadores, na 12a e na 13a posicao.
#
# 1o verificador: pesos 4,3,2,9,8,7,6,5,4,3,2 sobre os 11 primeiros.
# 2o verificador: pesos 5,4,3,2,9,8,7,6,5,4,3,2 sobre os 12 primeiros.
# Ambos com 11 - (soma % 11); resultado 10 ou 11 vira 0.
#
# Conferida contra seis valores, doze digitos verificadores, doze acertos:
#   0844937300104  DV1 0 DV2 4     do cache
#   0817406700147  DV1 4 DV2 7     do cache
#   0855930900110  DV1 1 DV2 0     do cache
#   0746217100107  DV1 0 DV2 7     do cache
#   0848215000167  DV1 6 DV2 7     do cache
#   0730000100109  DV1 0 DV2 9     exemplo do roteiro oficial do DF
# Os pesos conferem com a transcricao da tabela do SINTEGRA.
PESOS_DF_DV1 = (4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
PESOS_DF_DV2 = (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)


def conferir_df(ie):
    d = so_digitos(ie)
    if len(d) != 13:
        return "DF: %d digitos, esperado 13" % len(d)
    soma1 = sum(int(x) * p for x, p in zip(d[:11], PESOS_DF_DV1))
    primeiro = _digito_modulo11(soma1)
    if primeiro != d[11]:
        return "DF: 1o digito nao confere (calculado %s, informado %s)" % (
            primeiro,
            d[11],
        )
    soma2 = sum(int(x) * p for x, p in zip(d[:12], PESOS_DF_DV2))
    segundo = _digito_modulo11(soma2)
    if segundo != d[12]:
        return "DF: 2o digito nao confere (calculado %s, informado %s)" % (
            segundo,
            d[12],
        )
    return ""


# -------------------------------------------------------- digito: regra ES --
# 9 digitos, modulo 11 com pesos 9 a 2 sobre os 8 primeiros. Resto 0 ou 1
# resulta digito 0; nos demais casos, 11 menos o resto.
#
# Conferida contra os cinco valores do cache, um a um:
#   085072524 soma 161 resto 7 digito 4   confere
#   084868929 soma 233 resto 2 digito 9   confere
#   085184900 soma 188 resto 1 digito 0   confere
#   084450525 soma 160 resto 6 digito 5   confere
#   000027952 soma  75 resto 9 digito 2   confere
PESOS_ES = (9, 8, 7, 6, 5, 4, 3, 2)


def digito_es(oito):
    soma = sum(int(d) * p for d, p in zip(oito, PESOS_ES))
    resto = soma % 11
    return 0 if resto in (0, 1) else 11 - resto


def conferir_es(ie):
    d = so_digitos(ie)
    if len(d) != 9:
        return "ES: %d digitos, esperado 9" % len(d)
    esperado = digito_es(d[:8])
    if esperado != int(d[8]):
        return "ES: digito nao confere (calculado %d, informado %d)" % (
            esperado,
            int(d[8]),
        )
    return ""


# -------------------------------------------------------- digito: regra MG --
# 13 digitos: 3 de municipio, 1 de tipo, 7 de sequencia, 2 verificadores.
# Os verificadores ficam na 12a e na 13a posicao, e cada um usa uma rotina
# diferente - A e E na classificacao do proprio SINTEGRA.
#
# 1o verificador, rotina A (modulo 10):
#     Reinsere um 0 depois dos 3 primeiros digitos, obtendo 12 digitos.
#     Multiplica por 1,2,1,2,... e SOMA OS ALGARISMOS de cada produto - 14
#     vira 1+4=5, nao 14. O digito e o que falta para a proxima dezena exata:
#     (10 - soma % 10) % 10. Soma que ja e dezena exata resulta 0.
#
# 2o verificador, rotina E (modulo 11):
#     Usa os 11 primeiros digitos mais o 1o verificador, com pesos
#     3,2,11,10,9,8,7,6,5,4,3,2. Digito = 11 - (soma % 11); resultado 10 ou
#     11 vira 0.
#
# Conferida contra quatro I.E. reais, uma a uma:
#   0623079040081  canonica do SINTEGRA     DV1 8  DV2 1
#   0049707030011  do cache deste projeto   DV1 1  DV2 1
#   0043558230027  do cache deste projeto   DV1 2  DV2 7
#   0623345680083  do cache, chegou com 12  DV1 8  DV2 3
PESOS_MG_DV2 = (3, 2, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2)


def _soma_algarismos(numero):
    """14 -> 5. Usada na rotina A, onde o produto nao entra inteiro na soma."""
    return sum(int(c) for c in str(numero))


def digito_mg_1(corpo11):
    """Rotina A: proxima dezena da soma dos algarismos dos produtos."""
    com_zero = corpo11[:3] + "0" + corpo11[3:]
    soma = 0
    for i, c in enumerate(com_zero):
        peso = 1 if i % 2 == 0 else 2
        soma += _soma_algarismos(int(c) * peso)
    return str((10 - soma % 10) % 10)


def digito_mg_2(corpo11, primeiro):
    """Rotina E: modulo 11 sobre os 11 digitos mais o 1o verificador."""
    doze = corpo11 + primeiro
    soma = sum(int(d) * p for d, p in zip(doze, PESOS_MG_DV2))
    digito = 11 - (soma % 11)
    return "0" if digito >= 10 else str(digito)


def conferir_mg(ie):
    d = so_digitos(ie)
    if len(d) != 13:
        return "MG: %d digitos, esperado 13" % len(d)
    corpo = d[:11]
    primeiro = digito_mg_1(corpo)
    if primeiro != d[11]:
        return "MG: 1o digito nao confere (calculado %s, informado %s)" % (
            primeiro,
            d[11],
        )
    segundo = digito_mg_2(corpo, primeiro)
    if segundo != d[12]:
        return "MG: 2o digito nao confere (calculado %s, informado %s)" % (
            segundo,
            d[12],
        )
    return ""


# -------------------------------------------------------- digito: regra MT --
# 11 digitos, UM verificador na 11a posicao.
# Pesos 3,2,9,8,7,6,5,4,3,2 sobre os 10 primeiros.
# Resto 0 ou 1 resulta digito 0; nos demais casos, 11 menos o resto.
#
# A forma antiga de 9 digitos e tratada completando para 11 antes da conta: os
# zeros nao somam, e o verificador cai na 11a posicao. Conferido que a conta
# sobre 9 digitos isolados recusaria I.E. valida - por isso TAMANHO_CALCULO.
#
# ESTA E A UNICA REGRA DO ARQUIVO SEM VALOR REAL DE CONFERENCIA. Veio da
# transcricao da tabela do SINTEGRA, e a mesma transcricao reproduz as regras
# de ES, PE e DF com os mesmos pesos que este arquivo derivou de dados reais.
# Isso calibra a fonte; nao prova a regra de MT.
#
#   fonte: tabela de verificacao de digitos do SINTEGRA, transcrita em
#          guiadoexcel.com.br/validar-inscricao-estadual-excel (case "MT")
PESOS_MT = (3, 2, 9, 8, 7, 6, 5, 4, 3, 2)


def conferir_mt(ie):
    d = so_digitos(ie)
    if len(d) not in (9, 11):
        return "MT: %d digitos, esperado 9 ou 11" % len(d)
    d = d.zfill(11)
    soma = sum(int(x) * p for x, p in zip(d[:10], PESOS_MT))
    resto = soma % 11
    esperado = 0 if resto in (0, 1) else 11 - resto
    if esperado != int(d[10]):
        return "MT: digito nao confere (calculado %d, informado %s)" % (
            esperado,
            d[10],
        )
    return ""


# -------------------------------------------------------- digito: regra PE --
# 9 digitos, dois verificadores: o 8o e o 9o.
#
# 1o verificador: pesos 8,7,6,5,4,3,2 sobre os 7 primeiros.
# 2o verificador: pesos 9,8,7,6,5,4,3,2 sobre os 8 primeiros.
# Resto 0 ou 1 resulta digito 0; nos demais casos, 11 menos o resto.
#
# Conferida no exemplo trabalhado da propria Sefaz-PE, 0321418-40:
#   DV1  soma 0+21+12+5+16+3+16 = 73, 73/11 resto 7, 11-7 = 4   confere
#   DV2  soma 100, resto 1, digito 0                            confere
# Os pesos conferem com a transcricao da tabela do SINTEGRA.
PESOS_PE_DV1 = (8, 7, 6, 5, 4, 3, 2)
PESOS_PE_DV2 = (9, 8, 7, 6, 5, 4, 3, 2)


def conferir_pe(ie):
    d = so_digitos(ie)
    if len(d) != 9:
        return "PE: %d digitos, esperado 9" % len(d)
    soma1 = sum(int(x) * p for x, p in zip(d[:7], PESOS_PE_DV1))
    primeiro = _digito_resto_01(soma1)
    if primeiro != int(d[7]):
        return "PE: 1o digito nao confere (calculado %d, informado %s)" % (
            primeiro,
            d[7],
        )
    soma2 = sum(int(x) * p for x, p in zip(d[:8], PESOS_PE_DV2))
    segundo = _digito_resto_01(soma2)
    if segundo != int(d[8]):
        return "PE: 2o digito nao confere (calculado %d, informado %s)" % (
            segundo,
            d[8],
        )
    return ""


# -------------------------------------------------------- digito: regra SP --
# 12 digitos, com verificadores na 9a e na 12a posicoes.
#
# O digito e o ALGARISMO MAIS A DIREITA DO RESTO da divisao por 11. Nao e
# "11 menos o resto": com resto 10, o digito e 0, e nao 1.
#
# Conferida contra quatro I.E. validas, oito digitos no total:
#   110042490114  soma1 164 resto 10 -> 0 | soma2 125 resto  4 -> 4  SEFAZ-SP
#   127497290110  soma1 264 resto  0 -> 0 | soma2 296 resto 10 -> 0
#   312210513110  soma1  80 resto  3 -> 3 | soma2 109 resto 10 -> 0  CT-e
#   636595774114  soma1 279 resto  4 -> 4 | soma2 334 resto  4 -> 4
PESOS_SP_DV1 = (1, 3, 4, 5, 6, 7, 8, 10)
PESOS_SP_DV2 = (3, 2, 10, 9, 8, 7, 6, 5, 4, 3, 2)


def _digito_sp(digitos, pesos):
    soma = sum(int(d) * p for d, p in zip(digitos, pesos))
    return str((soma % 11) % 10)


def conferir_sp(ie):
    d = so_digitos(ie)
    if len(d) == 13 and d.startswith("0"):
        # cadastro antigo com zero a esquerda: a regra usa os 12 ultimos
        d = d[1:]
    if len(d) != 12:
        return "SP: %d digitos, esperado 12" % len(d)
    esperado1 = _digito_sp(d[:8], PESOS_SP_DV1)
    if esperado1 != d[8]:
        return "SP: 1o digito nao confere (calculado %s, informado %s)" % (
            esperado1,
            d[8],
        )
    esperado2 = _digito_sp(d[:11], PESOS_SP_DV2)
    if esperado2 != d[11]:
        return "SP: 2o digito nao confere (calculado %s, informado %s)" % (
            esperado2,
            d[11],
        )
    return ""


# UF -> funcao que confere o digito. Ausente daqui significa "regra nao
# implementada", e o painel cai no ie_digito para essas UFs.
CONFERIDORES = {
    "CE": conferir_ce,
    "DF": conferir_df,
    "ES": conferir_es,
    "MG": conferir_mg,
    "MT": conferir_mt,
    "PE": conferir_pe,
    "SP": conferir_sp,
}

# UF cuja regra veio de fonte mas nunca foi conferida contra I.E. real.
# --conhecidos avisa no fim; --testar e que fecha.
SEM_VALOR_REAL = ("MT",)


def tem_regra_de_digito(uf):
    return (uf or "").strip().upper()[:2] in CONFERIDORES


def conferir_digito(uf, ie):
    """Aviso do digito verificador. '' quando a UF nao tem regra aqui.

    Para a conta, usa a forma completada - que e o que a SEFAZ valida.

    Vazio significa "nada a declarar" ou "nao sei", nunca "esta correto".
    Quem chama precisa saber diferenciar; o painel consulta antes
    tem_regra_de_digito() justamente para nao confundir os dois.
    """
    uf = (uf or "").strip().upper()[:2]
    conferidor = CONFERIDORES.get(uf)
    if conferidor is None:
        return ""
    valor = (ie or "").strip()
    if not valor or eh_especial(valor) or not valor.isdigit():
        return ""
    return conferidor(_como_a_sefaz_completa(uf, valor))


# ------------------------------------------------------- valor a gravar ----
def copiar(uf, ie):
    """A I.E. como a fonte devolveu. E este o valor que vai para o documento.

    Nao completa, nao trunca, nao normaliza. A SEFAZ faz isso na validacao,
    conforme a regra G188 do MOC CT-e 3.00.
    """
    return (ie or "").strip()


# --------------------------------------------------- avisos informativos ---
def conferir(uf, ie):
    """Aviso sobre o comprimento. Nao altera nada, nao impede gravacao.

    Serve para o operador entender que a forma curta e esperada, e nao erro.
    Vazio significa "nada a declarar" - nunca "validado".
    """
    uf = (uf or "").strip().upper()[:2]
    valor = (ie or "").strip()

    if not valor or eh_especial(valor):
        return ""

    aceitos = formatos(uf)
    if not aceitos:
        return ""

    if not valor.isdigit():
        return "%s: I.E. com caractere nao numerico" % uf

    if len(valor) in aceitos:
        return ""

    alvo = _alvo(uf)

    if len(valor) < alvo:
        return (
            "%s: %d digitos; o formato tem %d, a SEFAZ completa para %s"
            % (uf, len(valor), alvo, _como_a_sefaz_completa(uf, valor))
        )

    return "%s: %d digitos, o formato tem %s" % (
        uf,
        len(valor),
        " ou ".join(str(n) for n in aceitos),
    )


def verificar(uf, ie):
    """(valor_a_gravar, aviso_comprimento, aviso_digito).

    O primeiro item NUNCA vem completado. Os dois avisos sao independentes e
    existem para a tela: um valor pode estar no comprimento certo e ter digito
    errado, ou o contrario.
    """
    valor = copiar(uf, ie)
    return valor, conferir(uf, ie), conferir_digito(uf, ie)


def rotulo(uf, ie):
    """Texto pronto para a coluna SITUACAO, ao lado do valor."""
    partes = [a for a in (conferir(uf, ie), conferir_digito(uf, ie)) if a]
    return "   ".join(partes)


# ------------------------------------------------------------------ cache --
def _ler_cache(caminho=None):
    import json
    from pathlib import Path

    if caminho is None:
        try:
            from caminhos import pasta_dados

            caminho = Path(pasta_dados()) / "sintegra_cache.json"
        except Exception:
            caminho = Path("dados") / "sintegra_cache.json"
    caminho = Path(caminho)

    if not caminho.exists():
        print("cache nao encontrado: %s" % caminho)
        return None
    try:
        bruto = json.loads(caminho.read_text(encoding="utf-8"))
    except Exception as exc:
        print("cache ilegivel: %s" % exc)
        return None
    if not isinstance(bruto, dict):
        print("cache com formato inesperado: %r" % type(bruto).__name__)
        return None
    return bruto


def _ies_do_cache(bruto):
    """[(uf, ie, cnpj)] unicos com status ok."""
    vistas, saida = set(), []
    for chave, item in bruto.items():
        if not isinstance(item, dict) or item.get("status") != "ok":
            continue
        uf = (item.get("uf") or str(chave).split(":")[0] or "").upper()[:2]
        ie = (item.get("ie") or "").strip()
        if not uf or not ie or (uf, ie) in vistas:
            continue
        vistas.add((uf, ie))
        saida.append((uf, ie, (item.get("cnpj") or "").strip()))
    return saida


def auditar_cache(caminho=None):
    """Mostra o que a SEFAZ completaria e onde o digito nao fecha.

    Nada aqui altera o cache.
    """
    bruto = _ler_cache(caminho)
    if bruto is None:
        return []

    pares = _ies_do_cache(bruto)
    linhas, vistas = [], set()
    total_uf, curtas, com_dv, dv_ruim = Counter(), Counter(), Counter(), Counter()

    for uf, ie, _cnpj in pares:
        vistas.add((uf, ie))
        if not formatos(uf):
            continue
        total_uf[uf] += 1
        valor = copiar(uf, ie)
        aviso = conferir(uf, ie)
        if len(valor) < _alvo(uf):
            curtas[uf] += 1
        if tem_regra_de_digito(uf):
            com_dv[uf] += 1
            aviso_dv = conferir_digito(uf, valor)
            if aviso_dv:
                dv_ruim[uf] += 1
        else:
            aviso_dv = ""
        if aviso or aviso_dv:
            linhas.append((uf, valor, aviso or "-", aviso_dv or "-"))

    if linhas:
        print("%-4s %-16s %-48s %s" % ("UF", "COMO VEM DO CCC", "COMPRIMENTO", "DIGITO"))
        print("-" * 112)
        for uf, valor, aviso, aviso_dv in linhas:
            print("%-4s %-16s %-48s %s" % (uf, valor, aviso, aviso_dv))
        print()

    print("I.E. unicas no cache: %d" % len(vistas))
    print(
        "I.E. com regra de comprimento aqui: %d em %d UF(s)"
        % (sum(total_uf.values()), len(total_uf))
    )
    print(
        "I.E. com regra de digito aqui: %s"
        % (", ".join(sorted(CONFERIDORES)) or "nenhuma UF")
    )
    if SEM_VALOR_REAL:
        print(
            "ATENCAO: sem valor real de conferencia: %s"
            % ", ".join(SEM_VALOR_REAL)
        )

    cobertas = sum(com_dv.values())
    print(
        "I.E. efetivamente conferidas: %d de %d  (%.0f%%)"
        % (cobertas, len(vistas), 100.0 * cobertas / max(len(vistas), 1))
    )

    if not linhas:
        print("\nnada a observar")
        return []

    print()
    for uf in sorted(total_uf):
        partes = ["%d I.E." % total_uf[uf]]
        if curtas.get(uf):
            partes.append("%d em forma curta (a SEFAZ completa)" % curtas[uf])
        if com_dv.get(uf):
            partes.append(
                "%d digito conferido, %d com digito errado"
                % (com_dv[uf], dv_ruim.get(uf, 0))
            )
        else:
            partes.append("sem regra de digito aqui")
        print("  %s  %s" % (uf, ", ".join(partes)))
    return linhas


def listar_pendentes(caminho=None):
    """Mostra as I.E. de UF que ainda nao tem regra de digito aqui."""
    bruto = _ler_cache(caminho)
    if bruto is None:
        return

    pares = _ies_do_cache(bruto)
    pendentes = [
        (uf, ie, cnpj) for uf, ie, cnpj in pares if not tem_regra_de_digito(uf)
    ]

    if not pendentes:
        print(
            "todas as UF do cache tem regra de digito aqui: %s"
            % ", ".join(sorted(CONFERIDORES))
        )
        if SEM_VALOR_REAL:
            print()
            print("mas ainda sem valor real de conferencia: %s"
                  % ", ".join(SEM_VALOR_REAL))
            print("rode --testar: a I.E. dessa UF no cache e o teste.")
        return

    print("I.E. sem regra de digito aqui: %d" % len(pendentes))
    print()
    print("%-4s %-20s %-18s %s" % ("UF", "I.E. NO CACHE", "CNPJ", "O QUE FALTA"))
    print("-" * 78)

    por_uf = Counter()
    for uf, ie, cnpj in sorted(pendentes):
        por_uf[uf] += 1
        print(
            "%-4s %-20s %-18s %s"
            % (uf, _como_a_sefaz_completa(uf, ie), cnpj or "-", "implementar regra")
        )

    print()
    print("por UF: %s" % ", ".join("%s %d" % (u, n) for u, n in sorted(por_uf.items())))
    print()
    print("Para implementar a proxima: pegue a regra na SEFAZ da UF ou no")
    print("SINTEGRA, escreva a funcao, acrescente em CONFERIDORES e rode")
    print("--conhecidos antes de confiar. Um digito errado gera alarme falso")
    print("em documento valido, que e pior do que nao conferir.")


# I.E. de referencia, para testar as regras sem depender do cache.
# Cada uma foi conferida contra a fonte citada; ver o comentario de cada regra.
# MT nao esta aqui: nao ha valor real de Mato Grosso para servir de referencia.
CONHECIDAS = [
    # MG
    ("0623079040081", "MG", True, "canonica do SINTEGRA"),
    ("0049707030011", "MG", True, "cache, chegou com 11 digitos"),
    ("0043558230027", "MG", True, "cache, chegou com 11 digitos"),
    ("0623345680083", "MG", True, "cache, chegou com 12 digitos"),
    ("0623079040082", "MG", False, "ultimo digito trocado"),
    ("0623079040181", "MG", False, "1o verificador trocado"),
    ("49707030011", "MG", True, "curta: 0049707030011, a SEFAZ completa"),
    # SP
    ("110042490114", "SP", True, "exemplo publicado pela SEFAZ-SP"),
    ("127497290110", "SP", True, "remetente de CT-e autorizado"),
    ("312210513110", "SP", True, "tomador de CT-e autorizado"),
    ("636595774114", "SP", True, "tomador lido na tela"),
    ("110042491114", "SP", False, "1o verificador trocado"),
    ("110042490115", "SP", False, "2o verificador trocado"),
    # ES
    ("085072524", "ES", True, "I.E. capixaba valida"),
    ("085072525", "ES", False, "verificador trocado"),
    ("27952", "ES", True, "curta: 000027952, a SEFAZ completa"),
    # CE
    ("069161135", "CE", True, "cache do projeto"),
    ("069888949", "CE", True, "cache do projeto"),
    ("069161136", "CE", False, "verificador trocado"),
    # DF
    ("0844937300104", "DF", True, "cache, chegou com 12 digitos"),
    ("0817406700147", "DF", True, "cache, chegou com 12 digitos"),
    ("0855930900110", "DF", True, "cache, chegou com 12 digitos"),
    ("0746217100107", "DF", True, "cache, chegou com 12 digitos"),
    ("0848215000167", "DF", True, "cache, chegou com 12 digitos"),
    ("0730000100109", "DF", True, "exemplo do roteiro oficial do DF"),
    ("0746217100108", "DF", False, "ultimo digito trocado"),
    ("0746217100207", "DF", False, "1o verificador trocado"),
    # PE
    ("032141840", "PE", True, "exemplo trabalhado da Sefaz-PE: 0321418-40"),
    ("032141841", "PE", False, "ultimo digito trocado"),
    # sem regra
    ("262060396", "SC", None, "UF sem regra aqui"),
    ("ISENTO", "AM", None, "valor especial"),
]


def testar_conhecidas():
    """Roda as I.E. de referencia. Nao depende do cache."""
    print("%-16s %-4s %-14s %s" % ("I.E.", "UF", "RESULTADO", "NOTA"))
    print("-" * 92)

    erros = 0
    for ie, uf, esperado, nota in CONHECIDAS:
        aviso = conferir_digito(uf, ie)
        if not tem_regra_de_digito(uf):
            obtido = None
        else:
            obtido = not aviso
        if obtido != esperado:
            erros += 1
            marca = "FALHOU"
        else:
            marca = {True: "ok", False: "recusada", None: "sem regra"}[obtido]
        print("%-16s %-4s %-14s %s" % (ie, uf, marca, nota))
        if obtido != esperado:
            print(
                "%-21s esperado %s, obtido %s   %s"
                % ("", esperado, obtido, aviso or "sem aviso")
            )

    print()
    if erros:
        print("FALHARAM %d de %d casos de referencia." % (erros, len(CONHECIDAS)))
        print("Regra errada, ou o caso de referencia estava errado. Conferir")
        print("antes de usar no painel: um digito errado gera alarme falso.")
    else:
        print("Todos os %d casos de referencia passaram." % len(CONHECIDAS))

    if SEM_VALOR_REAL:
        print()
        print("Fora deste teste, sem valor real de conferencia: %s"
              % ", ".join(SEM_VALOR_REAL))
        print("Rode --testar: a I.E. dessa UF no cache e o unico teste possivel.")


def testar_digito(caminho=None):
    """Valida as regras de digito contra as I.E. reais do cache."""
    bruto = _ler_cache(caminho)
    if bruto is None:
        return

    pares = _ies_do_cache(bruto)
    print("%-4s %-16s %s" % ("UF", "I.E. DO CACHE", "RESULTADO"))
    print("-" * 78)

    ok = falhas = sem_regra = 0
    falhas_por_uf = Counter()
    passou_sem_valor = []

    for uf, ie, _cnpj in pares:
        if not tem_regra_de_digito(uf):
            sem_regra += 1
            continue
        valor = _como_a_sefaz_completa(uf, ie)
        aviso = conferir_digito(uf, ie)
        if aviso:
            falhas += 1
            falhas_por_uf[uf] += 1
            print("%-4s %-16s %s" % (uf, valor, aviso))
        else:
            ok += 1
            if uf in SEM_VALOR_REAL:
                passou_sem_valor.append(uf)
            print("%-4s %-16s confere" % (uf, valor))

    print()
    print("conferem       : %d" % ok)
    print("nao conferem   : %d" % falhas)
    for uf in sorted(falhas_por_uf):
        print("  %s: %d" % (uf, falhas_por_uf[uf]))
    print(
        "sem regra aqui : %d I.E. em UF fora de %s"
        % (sem_regra, ", ".join(sorted(CONFERIDORES)) or "nenhuma")
    )

    if passou_sem_valor:
        print()
        print(
            "Regra sem valor real de conferencia que passou no cache: %s"
            % ", ".join(sorted(set(passou_sem_valor)))
        )
        print("Passar aqui NAO prova a regra: pode ser coincidencia com um dado")
        print("unico. Confirme com uma segunda I.E. dessa UF quando aparecer.")

    if falhas:
        print()
        faltando = [u for u in falhas_por_uf if u in SEM_VALOR_REAL]
        if faltando:
            print("ATENCAO: %s falhou, e a regra dessa UF nunca foi conferida"
                  % ", ".join(faltando))
            print("contra valor real. Antes de acusar o dado, confirme a regra")
            print("na SEFAZ da UF.")
        print("Digito errado em I.E. vinda do CCC tem duas leituras: o CCC")
        print("devolveu valor errado, ou esta regra esta errada. Confira a")
        print("regra contra a SEFAZ da UF antes de acusar o dado.")
        print("Use --conhecidos para separar as duas: se os casos de")
        print("referencia passam, a regra esta certa e o dado e que esta ruim.")


if __name__ == "__main__":
    import sys

    if "--testar" in sys.argv:
        testar_digito()
    elif "--conhecidos" in sys.argv:
        testar_conhecidas()
    elif "--pendentes" in sys.argv:
        listar_pendentes()
    else:
        auditar_cache()