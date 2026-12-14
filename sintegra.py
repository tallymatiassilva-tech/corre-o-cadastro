"""Modelo de consulta, cache local e leitura da situacao cadastral."""

import json
import re
import unicodedata
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path

CACHE = Path("dados/sintegra_cache.json")
VALIDADE_DIAS = 30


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
    status: str = "falha"  # ok | nao_cadastrado_na_uf | falha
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


class Sintegra:
    """Orquestra cache e fonte. A fonte e (uf, cnpj) -> Consulta."""

    def __init__(self, fonte, usar_cache=True):
        self.fonte = fonte
        self.usar_cache = usar_cache
        self._mem = self._carregar()

    def _chave(self, uf, cnpj):
        return "%s:%s" % (uf.upper()[:2], so_digitos(cnpj).zfill(14))

    def _carregar(self):
        if CACHE.exists():
            try:
                return json.loads(CACHE.read_text(encoding="utf-8"))
            except Exception:
                return {}
        return {}

    def _salvar(self):
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(
            json.dumps(self._mem, ensure_ascii=False, indent=1), encoding="utf-8"
        )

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
            )

        chave = self._chave(uf, cnpj)
        if self.usar_cache and chave in self._mem:
            bruto = self._mem[chave]
            try:
                idade = datetime.now() - datetime.fromisoformat(bruto["consultado_em"])
            except Exception:
                idade = timedelta(days=VALIDADE_DIAS + 1)
            if idade < timedelta(days=VALIDADE_DIAS):
                return Consulta(**bruto)

        resultado = self.fonte(uf, cnpj)
        resultado.consultado_em = agora()

        # falha nunca entra em cache: repetir erro por 30 dias seria pior
        if resultado.respondida:
            self._mem[chave] = asdict(resultado)
            self._salvar()
        return resultado
