"""Le a tela do Cadastro.exe pelo auto_id. NAO escreve nada.

Leitura usa apenas ValuePattern (get_value) e legacy Value.
window_text() NAO e usado: em WinForms ele devolve o Name do controle,
que neste app e o texto do rotulo ("CEP", "I.E", "Razao").

Regras de leitura:
  * a janela e escolhida pelo conteudo e precisa expor metade dos auto_id
    do mapa. Sem esse minimo, a aba de consulta (11 Edit, zero acertos)
    seria aceita e a leitura voltaria vazia sem avisar.
  * o indice NUNCA e reaproveitado entre registros: o Cadastro recria os
    controles ao trocar de CT-e, e um wrapper antigo devolve o valor de
    quando foi capturado. Cada lote de leitura reindexa.
  * cada campo de decisao (cnpj, ie, uf) so e aceito quando as leituras
    concordam. Sem maioria, volta vazio - e vazio o corretor trata como
    "sem I.E.".

Este modulo nao clica em 'Editar Dados', nao digita e nao salva.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path

from pywinauto import Application

AQUI = Path(__file__).parent
CAMPOS = ("cnpj", "razao", "ie", "endereco", "cep", "cidade", "bairro", "uf")
NUCLEO = ("cnpj", "ie", "uf")
TIPOS_VALOR = ("Edit", "Document", "ComboBox")


@dataclass
class Leitura:
    papel: str
    cnpj: str = ""
    ie: str = ""
    uf: str = ""
    razao: str = ""
    extras: dict = field(default_factory=dict)

    def campos(self):
        return {
            "cnpj": self.cnpj,
            "razao": self.razao,
            "ie": self.ie,
            "uf": self.uf,
            **self.extras,
        }


def _leitura_value(controle):
    """Tenta ValuePattern e depois legacy Value. Nunca usa window_text."""
    for obter in (
        lambda c: c.get_value(),
        lambda c: (c.legacy_properties() or {}).get("Value"),
    ):
        try:
            v = obter(controle)
        except Exception:
            continue
        if v is None:
            continue
        texto = str(v).strip()
        if texto:
            return texto
    return ""


class LeitorTela:
    def __init__(self, config="mapa.json", conectar=True):
        self.cfg = json.loads((AQUI / config).read_text(encoding="utf-8"))
        self.backend = self.cfg.get("backend", "uia")
        self.app = None
        self.janela = None
        self._indice = {}
        self.divergencias_de_leitura = 0
        self.acertos_do_mapa = 0
        self.total_de_campos = 0
        if conectar:
            self._abrir()

    # ------------------------------------------------------- conexao --

    def _abrir(self, forcar=False):
        if self.janela is not None and not forcar:
            return self.janela
        if self.app is None or forcar:
            self.app = Application(backend=self.backend).connect(
                path=self.cfg["processo"], timeout=20
            )
        self.janela = self._janela_de_trabalho()
        self._indice = {}
        self.atualizar()
        return self.janela

    def realinhar(self):
        """Reencontra a janela que expoe os campos."""
        self._indice = {}
        self.janela = None
        return self._abrir(forcar=True)

    def _janela_de_trabalho(self):
        """Escolhe a janela que expoe os campos do mapa.

        Exige metade dos auto_id esperados. Com 40 esperados, o minimo e 20:
        a aba de consulta, com 11 Edit e zero acertos, deixa de ser aceita e
        o operador recebe erro explicito em vez de leitura vazia.
        """
        esperados = set(self.auto_ids_esperados())
        minimo = max(1, len(esperados) // 2)
        melhor, melhor_chave = None, (-1, -1)

        for janela in self.app.windows():
            try:
                ids = {
                    getattr(c.element_info, "automation_id", "") or ""
                    for c in janela.descendants()
                }
            except Exception:
                continue
            chave = (len(esperados & ids), len(ids))
            if chave > melhor_chave:
                melhor, melhor_chave = janela, chave

        if melhor is None or melhor_chave[0] < minimo:
            raise RuntimeError(
                "janela do CT-e nao encontrada: %d de %d campos do mapa "
                "(Edit na maior janela: %d). O documento esta aberto na "
                "tela Consulta CT-e?"
                % (melhor_chave[0], len(esperados), melhor_chave[1])
            )

        self.acertos_do_mapa = melhor_chave[0]
        self.total_de_campos = melhor_chave[1]
        return melhor

    # --------------------------------------------------------- indice --

    def atualizar(self):
        """Indexa auto_id -> [(control_type, controle)]. Sempre do zero."""
        if self.janela is None:
            self._abrir()

        indice = {}
        for c in self.janela.descendants():
            info = c.element_info
            auto_id = getattr(info, "automation_id", "") or ""
            if not auto_id:
                continue
            tipo = getattr(info, "control_type", "") or ""
            indice.setdefault(auto_id, []).append((tipo, c))

        if not indice:
            raise RuntimeError("nenhum auto_id encontrado na janela")

        self._indice = indice
        return indice

    def ocorrencias(self, auto_id):
        return list(self._indice.get(auto_id, []))

    def _vivo(self, controle, auto_id):
        """O wrapper ainda aponta para o campo desta arvore?"""
        try:
            if getattr(controle.element_info, "automation_id", "") != auto_id:
                return False
        except Exception:
            return False
        try:
            if hasattr(controle, "exists") and not controle.exists(timeout=0):
                return False
        except Exception:
            pass
        return True

    def _controle(self, auto_id, recarregar=True):
        """Devolve (tipo, controle vivo). Reindexa uma vez se o wrapper morreu."""
        lista = self._indice.get(auto_id, [])
        for tipo, controle in lista:
            if tipo in TIPOS_VALOR and self._vivo(controle, auto_id):
                return tipo, controle

        if recarregar:
            self.atualizar()
            return self._controle(auto_id, recarregar=False)

        if lista:
            return lista[0][0], lista[0][1]
        return "", None

    # -------------------------------------------------------- leitura --

    def _valor_bruto(self, auto_id):
        """Uma leitura, sem conferencia."""
        if not auto_id:
            return ""
        _, controle = self._controle(auto_id)
        if controle is None:
            return ""
        try:
            return _leitura_value(controle)
        except Exception:
            return ""

    def valor(self, auto_id, conferir=True):
        """Aceita o valor so quando as leituras concordam.

        Duas leituras iguais bastam. Se divergirem, uma terceira decide por
        maioria. Sem maioria, devolve vazio: o corretor trata vazio como
        "sem I.E.", e valor herdado de outro registro ele nao detectaria.
        """
        if not auto_id:
            return ""

        primeiro = self._valor_bruto(auto_id)
        if not primeiro or not conferir:
            return primeiro

        segundo = self._valor_bruto(auto_id)
        if primeiro == segundo:
            return primeiro

        terceiro = self._valor_bruto(auto_id)
        if terceiro == primeiro or terceiro == segundo:
            return terceiro

        self.divergencias_de_leitura += 1
        return ""

    def bruto(self, auto_id):
        """Diagnostico: mostra o que cada via de leitura devolve."""
        tipo, controle = self._controle(auto_id)
        if controle is None:
            return {"tipo": "NADA", "value": "", "texto": "", "legacy": ""}

        def tentar(fn):
            try:
                v = fn(controle)
                return "vazio" if v is None else str(v)[:34]
            except Exception as exc:
                return "ERRO: %s" % str(exc)[:28]

        return {
            "tipo": tipo,
            "value": tentar(lambda c: c.get_value()),
            "texto": tentar(lambda c: c.window_text()),
            "legacy": tentar(lambda c: (c.legacy_properties() or {}).get("Value")),
        }

    def bloco(self, papel, reindexar=True):
        """Le um papel. I.E. e UF so quando existe CNPJ no bloco."""
        if reindexar:
            self.atualizar()
            self.divergencias_de_leitura = 0

        mapa = self.cfg["campos"].get(papel) or {}
        lido = {campo: "" for campo in CAMPOS}
        lido["cnpj"] = self.valor(mapa.get("cnpj"), conferir=True)

        if lido["cnpj"]:
            for campo in CAMPOS:
                if campo == "cnpj":
                    continue
                lido[campo] = self.valor(mapa.get(campo), conferir=campo in NUCLEO)

        return Leitura(
            papel=papel,
            cnpj=lido["cnpj"],
            ie=lido["ie"],
            uf=lido["uf"],
            razao=lido["razao"],
            extras={
                k: v for k, v in lido.items() if k not in ("cnpj", "ie", "uf", "razao")
            },
        )

    def todos(self):
        self.atualizar()
        self.divergencias_de_leitura = 0
        return [self.bloco(p, reindexar=False) for p in self.cfg["campos"]]

    def auto_ids_esperados(self):
        return [
            auto_id
            for mapa in self.cfg["campos"].values()
            for auto_id in mapa.values()
            if auto_id
        ]

    def chave_cte(self):
        self.atualizar()
        for _, controle in self.ocorrencias(self.cfg["chave_auto_id"]):
            texto = _leitura_value(controle)
            digitos = "".join(ch for ch in texto if ch.isdigit())
            if len(digitos) == 44:
                return digitos
        return ""
