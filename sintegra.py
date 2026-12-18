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


def so_digitos(valor):
    return re.sub(r"\D", "", valor or "")


def sem_acento(valor):
    return unicodedata.normalize("NFKD", valor or "").encode("ascii", "ignore").decode()


def agora():
    return datetime.now().isoformat(timespec="seconds")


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
                limpo[chave] = asdict(consulta)
            self._mem = limpo
            if descartadas:
                self._log(
                    "cache: %d entrada(s) descartada(s) por idade ou formato"
                    % descartadas
                )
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

        # fonte que responde do cache dela: nao pode carimbar a hora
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
        est = outra.estatisticas()
        print(
            "contadores    : %d do cache local, %d do cache da fonte, %d na rede"
            % (est["do_cache"], est["da_fonte"], est["rede"])
        )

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
