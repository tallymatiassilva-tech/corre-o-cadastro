"""Tela CT-e falsa, sem janela. Reproduz a leitura do Cadastro fora do horario.

Simula tres coisas:
  * o valor congelado no wrapper: get_value devolve o que existia quando o
    controle foi capturado, mesmo depois de a tela remontar.
  * a remontagem: trocar de registro incrementa a geracao, e o wrapper
    antigo passa a se declarar morto em exists().
  * a repintura: campos em 'instaveis' ciclam por 'par' a cada leitura,
    para exercitar a guarda de maioria.

Nao tem escrita: o produto nao escreve na tela.
"""

import collections
import json
from pathlib import Path


class _Info:
    __slots__ = ("automation_id", "control_type")

    def __init__(self, auto_id, control_type="Edit"):
        self.automation_id = auto_id
        self.control_type = control_type


class Controle:
    """Um Edit. Congela o valor no instante em que e capturado."""

    __slots__ = ("element_info", "_valor", "_geracao", "_tela", "_base")

    def __init__(self, nome, valor, geracao, tela, base):
        self.element_info = _Info(nome, "Edit")
        self._base = base
        self._valor = valor
        self._geracao = geracao
        self._tela = tela

    def get_value(self):
        if self._base in self._tela.instaveis:
            self._tela.contador[self._base] += 1
            par = self._tela.par or ("",)
            return par[self._tela.contador[self._base] % len(par)]
        return self._valor

    def window_text(self):
        return self._valor

    def exists(self, timeout=None):
        return self._geracao == self._tela.geracao


class Janela:
    def __init__(self, tela, nome="principal"):
        self.tela = tela
        self.nome = nome

    def exists(self, timeout=None):
        return True

    def window_text(self):
        return "Consulta CT-e (falsa) / %s" % self.nome

    def descendants(self, control_type=None):
        return self.tela.controles(self.nome)


class Tela:
    def __init__(self, caminho_mapa="mapa.json"):
        dados = json.loads(Path(caminho_mapa).read_text(encoding="utf-8"))
        self.campos = dados.get("campos") or dados.get("blocos") or {}
        self.registro = {a: "" for a in self.auto_ids()}
        self.geracao = 0
        self.instaveis = set()
        self.par = ("", "")
        self.contador = collections.Counter()
        self.principal = Janela(self)

    # -- responde como janela, para servir nos dois papeis --
    def exists(self, timeout=None):
        return self.janela_dona().exists()

    def window_text(self):
        return self.janela_dona().window_text()

    def descendants(self, control_type=None):
        return self.janela_dona().descendants(control_type)

    # -- controle do teste --
    def auto_ids(self):
        ids = set()
        for dados in self.campos.values():
            if isinstance(dados, dict):
                ids.update(v for v in dados.values() if v)
        return sorted(ids)

    def janela_dona(self):
        return self.principal

    def controles(self, nome="principal"):
        if nome != self.janela_dona().nome:
            return []
        return [
            Controle(a, self.registro.get(a, ""), self.geracao, self, a)
            for a in self.auto_ids()
        ]

    def carregar(self, por_papel, remontar=True):
        novo = {a: "" for a in self.auto_ids()}
        for papel, valores in por_papel.items():
            mapa = self.campos.get(papel) or {}
            for campo, valor in valores.items():
                auto_id = mapa.get(campo)
                if auto_id:
                    novo[auto_id] = valor or ""
        self.registro = novo
        if remontar:
            self.geracao += 1
        return self

    def proximo(self, por_papel):
        return self.carregar(por_papel, remontar=True)

    def secar(self):
        self.registro = {a: "" for a in self.auto_ids()}
        self.geracao += 1
        return self
