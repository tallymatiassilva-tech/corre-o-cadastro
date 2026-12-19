"""Consulta de situacao cadastral com cache local em disco.

O cache e por UF + CNPJ, com validade configuravel. Esta versao corrige
defeitos do arquivo anterior:
  * gravacao atomica: escreve em .tmp e faz os.replace. Antes, um desligamento
    no meio da escrita truncava o arquivo, o load falhava em silencio e TODO o
    cache era perdido;
  * trava de thread: arquivo e dicionario sao compartilhados entre instancias
    e entre threads;
  * gravacao adiada: cada entrada nova reescrevia o arquivo inteiro. Agora
    grava a cada LOTE_SUJO entradas ou quando o painel chama descarregar();
  * leitura tolerante a esquema: campo desconhecido no JSON nao derruba o load
    nem descarta o cache;
  * poda de entradas antigas, para o arquivo nao crescer sem limite;
  * idade_dias(), esquecer() e descarregar() para o painel mostrar a idade do
    dado e forcar consulta;
  * arquivo ilegivel e renomeado para .corrompido em vez de descartado;
  * tres contadores de origem, zeraveis por lote: do cache local, do cache da
    fonte e da rede. Sem separar os dois ultimos, "3 na rede" convivia com
    ccc 0.00s, o que e impossivel: tres consultas ao CCC custam 1.5s de pausa
    cada, no minimo.

Carimbo de origem (por que isso existe):
    A fonte pode responder do cache dela. Antes, esta classe escrevia
    consultado_em = agora() sobre o resultado viesse de onde viesse, e o dado
    de 14 minutos atras passava a se declarar novo. A coluna SITUACAO deixava
    de mostrar "(cache de Nd)" e o operador confiava num dado velho.
    Agora, so a origem "rede" carimba a hora; "cache_fonte" preserva a data
    original que veio no proprio resultado.

Regra mantida: falha nunca entra no cache. Repetir erro por 30 dias seria pior
do que consultar de novo.

ZERO A ESQUERDA (o que esta versao acrescenta)

    A pagina do CCC perde os zeros a esquerda ao renderizar a coluna de I.E.:
    o campo sai como numero no HTML. Varredura de 18/12/2026 em 219 registros
    achou o mesmo defeito em oito UFs:

        MG  40 registros com 11 digitos (documentado 13)
        DF  12 registros com 12 digitos (documentado 13)
        ES   8 registros com  8 digitos (documentado 9)
        CE   4 registros com  8 digitos (documentado 9)
        PR   4 registros com  9 digitos (documentado 10)
        RS   4 registros com  9 digitos (documentado 10)
        MT   2 registros com  9 digitos (documentado 11)
        RO   2 registros com  7 digitos (documentado 9)

    A prova direta: CNPJ 02.097.677/0001-15 no RS. O CCC devolveu
    '100218849'; a I.E. real e '0100218849'. E o formato confirma em cada UF:
    no CE, '69161135' com zero vira '069161135', que repoe o prefixo 06 do
    estado; em MG, os valores de 11 digitos viram municipios 004 a 056, e os
    de 13 digitos ja corretos ficam em 223 e 369.

ONDE E APLICADO

    No __post_init__ da Consulta, e nao em cada modulo. Os tres caminhos do
    app (resposta ao vivo do ccc.py, cache de 7 dias do fonte_cache.py e cache
    de 30 dias desta classe) constroem Consulta - entao um unico ponto cobre
    todos, inclusive registro antigo ja gravado truncado.

    Antes disso a reconstrucao ficava so no ccc.py, e o cache continuava
    entregando o valor menor: o painel mostrava 12 digitos para um CNPJ do DF
    mesmo com o ccc.py corrigido.

    Como registro antigo tambem passa por aqui ao ser relido, valor ja gravado
    errado sai corrigido na leitura, sem precisar apagar arquivo.
"""

import json
import os
import re
import threading
import unicodedata
from dataclasses import asdict, dataclass, fields
from datetime import datetime, timedelta
from pathlib import Path

CACHE = Path("dados/sintegra_cache.json")
VALIDADE_DIAS = 30
PODA_DIAS = 180
LOTE_SUJO = 8

# origens que a fonte pode declarar em Consulta.origem
ORIGEM_REDE = "rede"
ORIGEM_CACHE_FONTE = "cache_fonte"

# uma trava por processo: protege o dicionario e a escrita do arquivo
_TRAVA = threading.RLock()

# Tamanhos validos da I.E. por UF, sem pontuacao.
# Fonte: FiscalAPI, "guia das 27 UFs", atualizado em 06/11/2026.
# Conjunto com mais de um item = a UF aceita mais de um tamanho em uso.
LARGURAS = {
    "AC": (13,),
    "AL": (9,),
    "AM": (9,),
    "AP": (9,),
    "BA": (8, 9),
    "CE": (9,),
    "DF": (13,),
    "ES": (9,),
    "GO": (9,),
    "MA": (9,),
    "MG": (13,),
    "MS": (9,),
    "MT": (11,),
    "PA": (9,),
    "PB": (9,),
    "PE": (9, 14),
    "PI": (9,),
    "PR": (10,),
    "RJ": (8,),
    "RN": (9, 10),
    "RO": (9, 14),
    "RR": (9,),
    "RS": (10,),
    "SC": (9,),
    "SE": (9,),
    "SP": (12,),
    "TO": (9, 11),
}

# Teto de zeros que a reconstrucao pode acrescentar.
#
# O necessario varia de 1 (CE, DF, ES, PR, RS) a 2 (MG, MT, RO). Teto de 3
# cobre todos com folga e barra o caso que NAO e zero a esquerda: a varredura
# achou 'ES 27952' com 5 digitos para 9 lugares - quatro zeros nao e reparo,
# e dado ruim da fonte, e inventar ali seria pior.
MAX_ZEROS = 3


def so_digitos(valor):
    return re.sub(r"\D", "", valor or "")


def sem_acento(valor):
    return unicodedata.normalize("NFKD", valor or "").encode("ascii", "ignore").decode()


def agora():
    return datetime.now().isoformat(timespec="seconds")


def largura_da_ie(uf, ie):
    """Repoe zeros a esquerda perdidos na renderizacao da fonte.

    So age em valor puramente numerico, mais curto que o MENOR tamanho
    valido da UF, e com diferenca de ate MAX_ZEROS digitos.

    Nunca toca:
      * ISENTO, NAO CONTRIBUINTE ou qualquer valor com letra - produtor
        rural com prefixo P, por exemplo, nao tem digito a completar;
      * valor ja no tamanho documentado;
      * valor MAIOR que o documentado - truncar seria pior que mostrar;
      * diferenca acima do teto - nao e zero perdido, e dado ruim.

    Com dois tamanhos validos (BA, PE, RN, RO, TO) completa ate o menor: e o
    que encaixa no formato sem inventar, e um valor que ja cabe nao e tocado.
    """
    texto = re.sub(r"[^0-9A-Za-z]", "", ie or "")
    if not texto or not texto.isdigit():
        return texto

    tamanhos = LARGURAS.get((uf or "").strip().upper()[:2])
    if not tamanhos:
        return texto

    alvo = min(tamanhos)
    faltam = alvo - len(texto)
    if 0 < faltam <= MAX_ZEROS:
        return texto.zfill(alvo)
    return texto


@dataclass
class Consulta:
    uf: str
    cnpj: str
    status: str = "falha"  # ok | nao_cadastrado_na_uf | ambiguo | indeterminado | falha
    ie: str = ""
    razao: str = ""
    endereco: str = ""
    numero: str = ""
    complemento: str = ""
    bairro: str = ""
    cidade: str = ""
    cep: str = ""
    situacao: str = ""
    motivo: str = ""
    consultado_em: str = ""
    origem: str = ""

    def __post_init__(self):
        """Normaliza a I.E. em TODO caminho que constroi uma Consulta.

        Aqui e nao no ccc.py: aquele modulo so trata a resposta ao vivo, e o
        cache - de 7 e de 30 dias - continuava devolvendo o valor truncado.
        Como cache antigo tambem passa por aqui ao ser relido, registro ja
        gravado errado sai corrigido na leitura, sem precisar apagar arquivo.

        A anotacao no motivo e o rastro: sem ela, um valor reconstruido fica
        indistinguivel de um valor lido.
        """
        bruta = re.sub(r"[^0-9A-Za-z]", "", self.ie or "")
        pronta = largura_da_ie(self.uf, bruta)
        if pronta != bruta and pronta:
            nota = "zero a esquerda reposto (%s -> %s)" % (bruta, pronta)
            self.motivo = "%s; %s" % (self.motivo, nota) if self.motivo else nota
        self.ie = pronta

    @property
    def respondida(self):
        return self.status in ("ok", "nao_cadastrado_na_uf", "ambiguo")

    @property
    def situacao_chave(self):
        """habilitado | nao_habilitado | excluido | desconhecida."""
        t = sem_acento(self.situacao).upper().strip()
        if not t:
            return "desconhecida"
        if "EXCLUSAO LOGICA" in t:
            return "excluido"
        if "NAO HABILITAD" in t:
            return "nao_habilitado"
        if "HABILITAD" in t:
            return "habilitado"
        if re.search(r"\bBAIXAD|\bINATIV|\bCANCELAD|\bSUSPENS", t):
            return "nao_habilitado"
        if re.search(r"\bATIV|\bREGULAR", t):
            return "habilitado"
        return "desconhecida"


_CAMPOS_CONSULTA = {f.name for f in fields(Consulta)}


def _consulta_de(bruto):
    """Reconstroi a Consulta ignorando campo desconhecido do JSON.

    Consulta(**bruto) quebrava o load inteiro quando o arquivo tinha uma chave
    a mais, e o except devolvia cache vazio sem avisar.
    """
    if not isinstance(bruto, dict):
        return None
    dados = {k: v for k, v in bruto.items() if k in _CAMPOS_CONSULTA}
    if "uf" not in dados or "cnpj" not in dados:
        return None
    try:
        return Consulta(**dados)
    except Exception:
        return None


class Sintegra:
    """Orquestra cache e fonte. A fonte e (uf, cnpj) -> Consulta."""

    def __init__(
        self, fonte, usar_cache=True, validade_dias=VALIDADE_DIAS, avisar=None
    ):
        self.fonte = fonte
        self.usar_cache = usar_cache
        self.validade_dias = validade_dias
        self.avisar = avisar
        self.rede = 0
        self.do_cache = 0
        self.da_fonte = 0
        self._mem = {}
        self._sujos = 0
        self._carregar()

    # ---------------------------------------------------------- apoio --
    def _chave(self, uf, cnpj):
        return "%s:%s" % (uf.upper()[:2], so_digitos(cnpj).zfill(14))

    def _log(self, texto):
        if self.avisar:
            try:
                self.avisar(texto)
            except Exception:
                pass

    # ---------------------------------------------------------- disco --
    def _carregar(self):
        with _TRAVA:
            if not CACHE.exists():
                self._mem = {}
                return
            try:
                bruto = json.loads(CACHE.read_text(encoding="utf-8"))
                if not isinstance(bruto, dict):
                    raise ValueError("conteudo nao e um objeto")
            except Exception as exc:
                alvo = CACHE.with_suffix(".corrompido")
                try:
                    CACHE.replace(alvo)
                    self._log("cache ilegivel (%s): guardado em %s" % (exc, alvo.name))
                except Exception:
                    self._log("cache ilegivel (%s): descartado" % exc)
                self._mem = {}
                return
            limpo = {}
            descartadas = 0
            corrigidas = 0
            limite = datetime.now() - timedelta(days=PODA_DIAS)
            for chave, item in bruto.items():
                consulta = _consulta_de(item)
                if consulta is None:
                    descartadas += 1
                    continue
                try:
                    quando = datetime.fromisoformat(consulta.consultado_em)
                except Exception:
                    descartadas += 1
                    continue
                if quando < limite:
                    descartadas += 1
                    continue
                if item.get("ie") != consulta.ie:
                    # __post_init__ repoes o zero: marca para regravar
                    corrigidas += 1
                limpo[chave] = asdict(consulta)
            self._mem = limpo
            if descartadas:
                self._log(
                    "cache: %d entrada(s) descartada(s) por idade ou formato"
                    % descartadas
                )
            if corrigidas:
                self._log(
                    "cache: %d I.E. com zero a esquerda reposto na leitura" % corrigidas
                )
            if descartadas or corrigidas:
                self._sujos = LOTE_SUJO
                self._salvar(force=True)

    def _salvar(self, force=False):
        """Grava somente quando vale a pena, e sempre de forma atomica."""
        with _TRAVA:
            if not force and self._sujos < LOTE_SUJO:
                return
            try:
                CACHE.parent.mkdir(parents=True, exist_ok=True)
                temporario = CACHE.with_suffix(".tmp")
                temporario.write_text(
                    json.dumps(self._mem, ensure_ascii=False, indent=1),
                    encoding="utf-8",
                )
                os.replace(temporario, CACHE)
                self._sujos = 0
            except Exception as exc:
                self._log("nao consegui gravar o cache: %s" % exc)
                try:
                    CACHE.with_suffix(".tmp").unlink()
                except Exception:
                    pass

    def descarregar(self):
        """Grava o que estiver pendente. Chame ao fim de um lote e ao fechar."""
        self._salvar(force=True)

    # ------------------------------------------------------ contadores --
    def zerar_contadores(self):
        """Zera os contadores do lote. Chame antes de montar o plano."""
        with _TRAVA:
            self.rede = 0
            self.do_cache = 0
            self.da_fonte = 0

    # -------------------------------------------------------- consulta --
    def idade_dias(self, uf, cnpj):
        """Idade do dado em cache, em dias. None quando nao ha entrada."""
        chave = self._chave((uf or "").strip().upper()[:2], cnpj)
        with _TRAVA:
            bruto = self._mem.get(chave)
        if not bruto:
            return None
        try:
            return (
                datetime.now() - datetime.fromisoformat(bruto["consultado_em"])
            ).days
        except Exception:
            return None

    def esquecer(self, uf, cnpj):
        """Remove uma entrada. Use quando o operador souber que o dado mudou."""
        chave = self._chave((uf or "").strip().upper()[:2], cnpj)
        with _TRAVA:
            removida = self._mem.pop(chave, None) is not None
        if removida:
            self._sujos = LOTE_SUJO
            self._salvar(force=True)
        return removida

    def consultar(self, uf, cnpj):
        uf = (uf or "").strip().upper()[:2]
        cnpj = so_digitos(cnpj)
        if len(uf) != 2 or len(cnpj) != 14:
            return Consulta(
                uf=uf,
                cnpj=cnpj,
                status="falha",
                motivo="UF ou CNPJ invalido",
                consultado_em=agora(),
                origem=ORIGEM_REDE,
            )
        chave = self._chave(uf, cnpj)
        if self.usar_cache:
            with _TRAVA:
                bruto = self._mem.get(chave)
            consulta = _consulta_de(bruto) if bruto else None
            if consulta is not None:
                try:
                    idade = datetime.now() - datetime.fromisoformat(
                        consulta.consultado_em
                    )
                except Exception:
                    idade = timedelta(days=self.validade_dias + 1)
                if idade < timedelta(days=self.validade_dias):
                    with _TRAVA:
                        self.do_cache += 1
                    return consulta
        resultado = self.fonte(uf, cnpj)
        # A fonte pode responder do cache dela. Carimbar agora() nesse caso
        # faria o dado velho se declarar novo, e a idade exibida na coluna
        # SITUACAO passaria a mentir. So a rede carimba a hora.
        origem = getattr(resultado, "origem", "") or ORIGEM_REDE
        if origem == ORIGEM_CACHE_FONTE:
            with _TRAVA:
                self.da_fonte += 1
            if not resultado.consultado_em:
                resultado.consultado_em = agora()
            resultado.origem = ORIGEM_CACHE_FONTE
            self._log(
                "cache da fonte: %s %s (de %s)"
                % (uf, cnpj, resultado.consultado_em or "?")
            )
        else:
            resultado.consultado_em = agora()
            resultado.origem = ORIGEM_REDE
            with _TRAVA:
                self.rede += 1
        # falha nunca entra em cache: repetir erro por 30 dias seria pior
        if resultado.respondida:
            with _TRAVA:
                self._mem[chave] = asdict(resultado)
                self._sujos += 1
            self._salvar()
        return resultado

    def estatisticas(self):
        hoje = datetime.now()
        idades = []
        with _TRAVA:
            for item in self._mem.values():
                try:
                    idades.append(
                        (hoje - datetime.fromisoformat(item["consultado_em"])).days
                    )
                except Exception:
                    pass
            total = len(self._mem)
            rede = self.rede
            do_cache = self.do_cache
            da_fonte = self.da_fonte
        return {
            "total": total,
            "validade_dias": self.validade_dias,
            "mais_antigo": max(idades) if idades else None,
            "rede": rede,
            "do_cache": do_cache,
            "da_fonte": da_fonte,
        }


if __name__ == "__main__":
    import tempfile

    # 1. cache: mesma consulta nao vai duas vezes a fonte
    with tempfile.TemporaryDirectory() as pasta:
        CACHE = Path(pasta) / "sintegra_cache.json"
        chamadas = {"n": 0}

        def fonte(uf, cnpj):
            chamadas["n"] += 1
            return Consulta(
                uf=uf,
                cnpj=cnpj,
                status="ok",
                ie="127497290110",
                situacao="HABILITADO",
                origem=ORIGEM_REDE,
            )

        sin = Sintegra(fonte)
        a = sin.consultar("SP", "20704757000173")
        print(
            "1a consulta   : status=%s ie=%s  fonte chamada %d vez(es)"
            % (a.status, a.ie, chamadas["n"])
        )
        b = sin.consultar("SP", "20704757000173")
        print(
            "2a consulta   : status=%s ie=%s  fonte chamada %d vez(es)  <- cache"
            % (b.status, b.ie, chamadas["n"])
        )
        print("idade em cache: %s dia(s)" % sin.idade_dias("SP", "20704757000173"))
        est = sin.estatisticas()
        print(
            "contadores    : %d do cache local, %d do cache da fonte, %d na rede"
            % (est["do_cache"], est["da_fonte"], est["rede"])
        )

        # 2. fonte que responde do cache dela: nao pode carimbar a hora
        antigo = "2026-01-01T10:00:00"

        def fonte_em_cache(uf, cnpj):
            return Consulta(
                uf=uf,
                cnpj=cnpj,
                status="ok",
                ie="999999999",
                situacao="HABILITADO",
                consultado_em=antigo,
                origem=ORIGEM_CACHE_FONTE,
            )

        outra = Sintegra(fonte_em_cache)
        outra.zerar_contadores()
        c = outra.consultar("SP", "11111111000111")
        print("fonte em cache: carimbo=%s  (preservado, nao lavado)" % c.consultado_em)

        ruim = sin.consultar("XX", "123")
        print("invalido      : status=%s motivo=%s" % (ruim.status, ruim.motivo))
        sin.descarregar()
        print(
            "arquivo       : existe=%s  %d byte(s)"
            % (CACHE.exists(), CACHE.stat().st_size)
        )
        reaberta = Sintegra(fonte)
        print(
            "reabrindo     : %d entrada(s) no cache" % reaberta.estatisticas()["total"]
        )

    # 3. zero a esquerda: reconstrucao na leitura, nos tres caminhos
    print()
    print("zero a esquerda")
    print("-" * 60)
    casos = (
        ("RS", "100218849", "0100218849", "caso real: CNPJ 02.097.677/0001-15"),
        ("DF", "800143600100", "0800143600100", "caso real: tomador do CT-e"),
        ("MG", "49707030011", "0049707030011", "caso real da varredura"),
        ("CE", "69161135", "069161135", "repoe o prefixo 06 do estado"),
        ("MT", "141407638", "00141407638", "2 zeros"),
        ("RO", "5025931", "005025931", "2 zeros"),
        ("ES", "27952", "27952", "4 zeros: NAO reconstroi, dado ruim"),
        ("SP", "336860865111", "336860865111", "ja correto, nao toca"),
        ("PR", "9121696182", "9121696182", "ja correto, nao toca"),
        ("RS", "ISENTO", "ISENTO", "nao numerico, nao toca"),
        ("SP", "P1234567890", "P1234567890", "produtor rural, nao toca"),
    )
    falhas = 0
    for uf, bruta, esperada, motivo in casos:
        obtida = Consulta(uf=uf, cnpj="", ie=bruta).ie
        bate = obtida == esperada
        if not bate:
            falhas += 1
        print(
            "  %-3s %-14r -> %-14r %s   %s"
            % (uf, bruta, obtida, "ok    " if bate else "FALHOU", motivo)
        )
    print()
    if falhas:
        print("FALHARAM %d de %d casos." % (falhas, len(casos)))
    else:
        print("Todos os %d casos passaram." % len(casos))
