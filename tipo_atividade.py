"""tipo_atividade.py - qual Tipo Atividade corresponde ao CNPJ do bloco.

O campo Tipo Atividade fica na Cadastro Pessoa, janela separada, um registro
por vez. O app NAO le essa tela e NAO escreve nela. Este modulo so diz qual
dos sete itens corresponde ao CNPJ lido do CT-e, para o operador trocar no
ERP quando estiver diferente.

POR QUE NAO LER A SEGUNDA TELA

  * a Cadastro Pessoa mostra um registro por vez. Percorrer os cinco papeis
    do CT-e exigiria cinco buscas e cinco cliques - o painel teria de operar
    a outra tela, e o projeto inteiro e leitor puro: "NAO escreve nada, NAO
    clica em Editar Dados".

  * um segundo mapa, um segundo Application e um segundo Leitor, so para
    mostrar um valor que o operador tem na frente, nao paga o custo.

  * o que interessa e o valor que DEVE estar. Comparar com o que esta e do
    operador, e leva um segundo.

AS SETE OPCOES CLASSIFICAM PARA FINS DE ICMS

  Servico de ISS (escola, clinica, escritorio, software) e NAO CONTRIBUINTE,
  item 6, e essa e a resposta certa - nao ausencia de resposta. Sobra um unico
  caso sem casa: TRANSPORTE DE PASSAGEIROS (grupo 492), que e contribuinte de
  ICMS e nao tem opcao na lista. Para ele o modulo devolve 6 com confianca
  "conflito" e nao recomenda nada: a escolha e manual.

TRES EVIDENCIAS, NESTA ORDEM

  1. CCC com I.E. ativa ....... contribuinte
  2. CCC sem registro na UF ... nao contribuinte, e o assunto encerra
  3. CCC nao respondeu ....... vale a I.E. do proprio CT-e, que prova
                              contribuicao: ninguem poe I.E. valida em
                              documento por acaso
  4. O CNAE .................. define QUAL dos sete, com confianca declarada

Uso:
    python tipo_atividade.py                  casos de referencia
    python tipo_atividade.py 4679699          classifica um CNAE
    python tipo_atividade.py 4679699 --ccc    como se o CCC tivesse I.E.
    python tipo_atividade.py 4679699 --sem    como se o CCC nao tivesse
"""

import re

TIPOS = {
    "1": "ESTABELECIMENTO INDUSTRIAL",
    "2": "ESTABELECIMENTO COMERCIAL",
    "3": "PRESTADOR DE SERVICO DE COMUNICACAO",
    "4": "GERADORA / DISTRIBUIDORA ENERGIA ELETRICA",
    "5": "PRODUTOR RURAL",
    "6": "NAO CONTRIBUINTE",
    "7": "TRANSPORTE DE CARGA",
}

# rotulo de coluna: a tabela tem 116 px e precisa caber o texto inteiro
CURTOS = {
    "1": "1 - IND",
    "2": "2 - COM",
    "3": "3 - COMUN",
    "4": "4 - ENERG",
    "5": "5 - RURAL",
    "6": "6 - NAO CONTRIB",
    "7": "7 - TRANSP",
}

NAO_CONTRIBUINTE = "6"

# (divisao inicial, divisao final, tipo, motivo). A primeira faixa que casar
# vence, entao a ordem importa. A divisao 49 e tratada a parte, pelo grupo.
FAIXAS = (
    (1, 3, "5", "agropecuaria (divisao %d)"),
    (5, 9, "1", "industria extrativa (divisao %d)"),
    (10, 33, "1", "industria de transformacao (divisao %d)"),
    (35, 35, "4", "eletricidade e gas (divisao %d)"),
    (45, 47, "2", "comercio (divisao %d)"),
    (60, 61, "3", "comunicacao (divisao %d)"),
)

# Construcao civil: ISS na execucao da obra, ICMS na parcela de material.
# Varia por estado e por regime, entao a confianca e media.
CONSTRUCAO = (41, 43)


def so_digitos(valor):
    """Digitos de um valor, aceitando texto OU numero.

    A fonte devolve cnae_fiscal como inteiro (4679699) e cnpj como texto.
    re.sub direto levanta TypeError no primeiro inteiro. O float e convertido
    antes para nao virar '4679699.0' e depois '46796990'.
    """
    if valor is None or isinstance(valor, bool):
        return ""
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)
    return re.sub(r"\D", "", str(valor))


def normalizar_tipo(valor):
    """'2', '2 - ESTABELECIMENTO COMERCIAL' ou 'comercial' -> '2'."""
    if valor is None:
        return None
    bruto = str(valor).strip()
    if not bruto:
        return None
    if bruto.isdigit() and bruto in TIPOS:
        return bruto
    achado = re.match(r"^(\d)\b", bruto)
    if achado and achado.group(1) in TIPOS:
        return achado.group(1)
    alvo = bruto.upper()
    for chave, nome in TIPOS.items():
        if nome in alvo:
            return chave
    return None


def rotulo(tipo):
    tipo = normalizar_tipo(tipo)
    if tipo is None:
        return "(nao definido)"
    return "%s - %s" % (tipo, TIPOS[tipo])


def rotulo_curto(tipo):
    """Para a coluna da tabela. '?' quando nao ha recomendacao."""
    tipo = normalizar_tipo(tipo)
    if tipo is None:
        return "?"
    return CURTOS[tipo]


def classificar(cnae):
    """(tipo, motivo, confianca). tipo e SEMPRE um dos sete, ou None sem CNAE.

    confianca:
        forte     divisao inequivoca
        media     construcao civil, depende do regime
        conflito  transporte de passageiros: contribuinte sem opcao na lista
        exclusao  servico de ISS: 6 e a resposta correta
        sem-dado  CNAE ausente ou incompleto
    """
    digitos = so_digitos(cnae)
    if len(digitos) < 7:
        return None, "CNAE ausente ou incompleto", "sem-dado"

    divisao = int(digitos[:2])
    grupo = int(digitos[:3])

    if divisao == 49:
        if grupo == 493:
            return "7", "transporte rodoviario de carga (grupo 493)", "forte"
        if grupo == 492:
            return (
                NAO_CONTRIBUINTE,
                "transporte de passageiros (grupo 492): e contribuinte de "
                "ICMS, e a lista so tem TRANSPORTE DE CARGA. Escolher a mao.",
                "conflito",
            )
        return "7", "transporte (divisao 49, grupo %d)" % grupo, "media"

    for inicio, fim, tipo, motivo in FAIXAS:
        if inicio <= divisao <= fim:
            return tipo, motivo % divisao, "forte"

    if CONSTRUCAO[0] <= divisao <= CONSTRUCAO[1]:
        return (
            NAO_CONTRIBUINTE,
            "construcao civil (divisao %d): ISS na execucao da obra, ICMS na "
            "parcela de material. Confirmar o regime no estado." % divisao,
            "media",
        )

    return (
        NAO_CONTRIBUINTE,
        "servico de ISS (divisao %d): fora da competencia do ICMS" % divisao,
        "exclusao",
    )


def _evidencia(consulta, tem_ie=False):
    """(contribuinte, respondeu, uf, prova). Ordem de confianca, com motivo.

      1. CCC com I.E. ativa. Vem do cadastro estadual, e a fonte que manda.

      2. CCC respondeu que nao ha registro na UF. Definitivo no sentido
         contrario: nao esta registrado ali, entao 6 esta certo. A I.E. que a
         tela mostra e problema do corretor, nao do Tipo Atividade.

      3. CCC nao respondeu (rede, VPN, falha, ambiguo). Vale a I.E. do CT-e:
         existe e fecha o digito, logo a parte e contribuinte.

    prova e a frase que explica de onde saiu a conclusao, para o log.
    """
    tem_ccc = False
    sem_registro = False
    uf = ""
    ie = ""

    if consulta is not None and getattr(consulta, "respondida", False):
        uf = (getattr(consulta, "uf", "") or "").strip().upper()
        ie = (getattr(consulta, "ie", "") or "").strip()
        if consulta.status == "ok" and ie:
            tem_ccc = True
        elif consulta.status == "nao_cadastrado_na_uf":
            sem_registro = True

    if tem_ccc:
        return True, True, uf, "I.E. %s ativa em %s" % (ie, uf)
    if sem_registro:
        return False, True, uf, "sem registro em %s" % uf
    if tem_ie:
        return True, False, uf, "I.E. valida na tela do CT-e"
    return False, False, uf, "sem CCC e sem I.E."


def escolher(cnae, consulta=None, tem_ie=False):
    """(tipo_recomendado, nota). O tipo para o operador por na Cadastro Pessoa.

    tipo None significa "decisao do operador", em tres situacoes:
      * transporte de passageiros: contribuinte sem opcao na lista
      * construcao civil com I.E. ativa: ISS na obra, ICMS no material
      * servico com I.E. ativa: a atividade principal e de ISS, mas ha
        comercio entre as secundarias, e so quem opera sabe qual pesa

    nota vazia significa "nada a acrescentar", nao "esta correto".
    """
    contribuinte, respondeu, uf, prova = _evidencia(consulta, tem_ie)
    sugerido, motivo, confianca = classificar(cnae)

    # o CCC respondeu que nao ha registro: 6, e o assunto encerra
    if respondeu and not contribuinte:
        return NAO_CONTRIBUINTE, ""

    if sugerido is None:
        return None, "sem CNAE: rode --forcar no simples.py para atualizar"

    if confianca == "conflito":
        return None, motivo

    if confianca == "media" and contribuinte:
        return None, motivo

    if sugerido == NAO_CONTRIBUINTE and contribuinte:
        return None, (
            "atividade de servico, mas ha %s: conferir se o comercio esta "
            "entre as secundarias" % prova
        )

    return sugerido, ""


# ---------------------------------------------------------- referencia ----
class _ConsultaFalsa:
    """So para os casos de referencia, sem depender do sintegra."""

    def __init__(self, uf="SC", status="ok", ie="258982756"):
        self.uf = uf
        self.status = status
        self.ie = ie

    @property
    def respondida(self):
        return self.status in ("ok", "nao_cadastrado_na_uf", "ambiguo")


COM_IE = _ConsultaFalsa()
SEM_IE = _ConsultaFalsa(status="nao_cadastrado_na_uf", ie="")

# cnae, tipo esperado, confianca esperada, motivo do caso
REFERENCIA_CLASSIFICACAO = [
    ("4679699", "2", "forte", "atacado de material de construcao: o CNPJ da tela"),
    ("0111301", "5", "forte", "lavoura"),
    ("1011201", "1", "forte", "frigorifico"),
    ("0710301", "1", "forte", "extracao de minerio de ferro"),
    ("3511500", "4", "forte", "geracao de energia"),
    ("6110801", "3", "forte", "telecomunicacoes"),
    ("4930202", "7", "forte", "transporte de carga municipal"),
    ("4929901", "6", "conflito", "passageiros: sem opcao na lista"),
    ("8513900", "6", "exclusao", "educacao infantil: ISS"),
    ("8630504", "6", "exclusao", "clinica: ISS"),
    ("6202300", "6", "exclusao", "desenvolvimento de software: ISS"),
    ("4120400", "6", "media", "construcao de edificio: depende do regime"),
    ("", None, "sem-dado", "sem CNAE"),
]

# cnae, consulta, tem_ie, tipo esperado, motivo
REFERENCIA_ESCOLHA = [
    ("4679699", COM_IE, False, "2", "comercio com IE ativa"),
    ("4679699", SEM_IE, False, "6", "CCC sem registro vence o CNAE"),
    ("4679699", None, True, "2", "sem CCC, IE da tela, CNAE comercio"),
    ("4679699", None, False, "2", "sem CCC e sem IE, CNAE comercio"),
    ("8513900", COM_IE, False, None, "servico com IE ativa: operador decide"),
    ("8513900", SEM_IE, False, "6", "servico sem registro: 6"),
    ("8513900", None, True, None, "servico com IE na tela: operador decide"),
    ("8513900", None, False, "6", "servico sem prova nenhuma: 6"),
    ("4929901", COM_IE, False, None, "passageiros: operador decide"),
    ("4930202", COM_IE, False, "7", "carga: 7"),
    ("4120400", COM_IE, True, None, "construcao com IE ativa: operador decide"),
    ("4120400", SEM_IE, False, "6", "construcao sem registro: 6"),
    ("", None, True, None, "sem CNAE: nao recomenda"),
]


def testar():
    falhas = 0

    print("%-10s %-4s %-10s %s" % ("CNAE", "TIPO", "CONFIANCA", "CASO"))
    print("-" * 96)
    for cnae, esperado, conf, motivo in REFERENCIA_CLASSIFICACAO:
        tipo, _txt, obtida = classificar(cnae)
        bate = tipo == esperado and obtida == conf
        if not bate:
            falhas += 1
        print("%-10s %-4s %-10s %s" % (cnae or "-", tipo or "-", obtida, motivo))
        if not bate:
            print("           esperado %s / %s" % (esperado, conf))

    print()
    print("%-10s %-6s %-20s %s" % ("CNAE", "TEMIE", "RECOMENDA", "CASO"))
    print("-" * 96)
    for cnae, consulta, tem_ie, esperado, motivo in REFERENCIA_ESCOLHA:
        tipo, nota = escolher(cnae, consulta, tem_ie)
        bate = tipo == esperado
        if not bate:
            falhas += 1
        print(
            "%-10s %-6s %-20s %s"
            % (
                cnae or "-",
                "sim" if tem_ie else "nao",
                rotulo(tipo) if tipo else "(operador)",
                motivo,
            )
        )
        if not bate:
            print("           esperado %r" % esperado)
        if nota:
            print("           %s" % nota[:78])

    total = len(REFERENCIA_CLASSIFICACAO) + len(REFERENCIA_ESCOLHA)
    print()
    if falhas:
        print("FALHARAM %d de %d casos." % (falhas, total))
        print("Regra errada, ou o caso de referencia estava errado.")
    else:
        print("Todos os %d casos de referencia passaram." % total)
    return 0 if not falhas else 1


if __name__ == "__main__":
    import sys

    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        raise SystemExit(testar())

    cnae = args[0]
    if "--ccc" in sys.argv:
        consulta, tem_ie = COM_IE, False
    elif "--sem" in sys.argv:
        consulta, tem_ie = SEM_IE, False
    else:
        consulta, tem_ie = None, False

    tipo, motivo, confianca = classificar(cnae)
    print("CNAE       %s" % so_digitos(cnae))
    print("tipo       %s" % rotulo(tipo))
    print("confianca  %s" % confianca)
    print("motivo     %s" % motivo)
    print()

    recomendado, nota = escolher(cnae, consulta, tem_ie)
    print(
        "gravar     %s"
        % (rotulo(recomendado) if recomendado else "(decisao do operador)")
    )
    if nota:
        print("nota       %s" % nota)
