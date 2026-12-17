"""Le apenas CNPJ, I.E. e UF dos blocos da tela Consulta CT-e.

Somente leitura: nao clica em 'Editar Dados', nao escreve, nao salva.

Regras de leitura:
  * a janela e reaproveitada entre leituras; o indice de controles NUNCA e
    reaproveitado entre registros. O Cadastro recria os Edit ao trocar de
    CT-e e um wrapper antigo devolve o valor de quando foi capturado.
  * uma varredura por ler_blocos, em vez de uma por campo ausente.
  * cada campo so e aceito quando as leituras concordam. Se nao houver
    maioria, volta vazio - e vazio o corretor.py trata como "sem I.E.".
  * a janela em foco precisa expor metade dos auto_id do mapa. Sem isso a
    aba de consulta (11 Edit, zero acertos) seria aceita e a leitura
    voltaria vazia sem avisar.

Fatos da tela, confirmados pelo mapeamento:
  * o top-level do Cadastro.exe tem titulo vazio; 'Consulta CT-e' e janela
    MDI. A janela certa e escolhida pelo conteudo, nunca pelo titulo.
  * os 40 auto_id do mapa.json existem e apontam para os campos certos.
  * expedidor e recebedor exibem o rotulo dentro do Edit ('CEP', 'I.E'...).
"""

import json
import unicodedata
from pathlib import Path

from pywinauto import Application

MAPA = Path("mapa.json")
TIMEOUT_CONEXAO = 8
CAMPOS = ("cnpj", "ie", "uf")

ROTULOS = {
    "CEP",
    "RAZAO",
    "RAZAO SOCIAL",
    "I.E",
    "IE",
    "INSCRICAO ESTADUAL",
    "ENDERECO",
    "CIDADE",
    "BAIRRO",
    "UF",
    "PESSOA",
    "CNPJ",
    "FONE",
    "DATA",
    "TELEFONE",
}


def sem_acento(valor):
    return unicodedata.normalize("NFKD", valor or "").encode("ascii", "ignore").decode()


def limpar_rotulo(valor):
    bruto = (valor or "").strip()
    if not bruto:
        return ""
    if sem_acento(bruto).strip().upper().rstrip(".") in ROTULOS:
        return ""
    return bruto


class Leitor:
    def __init__(self, caminho_mapa=MAPA):
        dados = json.loads(Path(caminho_mapa).read_text(encoding="utf-8"))
        self.processo = dados.get("processo", "")
        self.campos = dados.get("campos") or dados.get("blocos") or {}
        self.janela = None
        self._indice = {}
        self._pid = None
        self.leituras = 0
        self.divergencias_de_leitura = 0
        self.acertos_do_mapa = 0
        self.total_de_campos = 0

    # ------------------------------------------------------- conexao --

    def processo_rodando(self):
        if not self.processo:
            return False
        import psutil

        if self._pid:
            try:
                p = psutil.Process(self._pid)
                if p.is_running() and p.status() != psutil.STATUS_ZOMBIE:
                    return True
            except Exception:
                pass
            self._pid = None

        alvo = self.processo.lower()
        for p in psutil.process_iter(["name", "pid"]):
            nome = (p.info.get("name") or "").lower()
            if nome and (nome == alvo or alvo in nome):
                self._pid = p.info.get("pid")
                return True
        return False

    def _todos_auto_ids(self):
        conjunto = set()
        for dados in self.campos.values():
            if isinstance(dados, dict):
                conjunto.update(a for a in dados.values() if a)
        return conjunto

    def _melhor_janela(self, app):
        """Escolhe a janela que expoe os campos do mapa.

        Exige metade dos auto_id esperados. Com 40 esperados, o minimo e 20:
        a aba de consulta, com 11 Edit e zero acertos, deixa de ser aceita e
        o operador recebe erro explicito em vez de retrato vazio.
        """
        esperados = self._todos_auto_ids()
        minimo = max(1, len(esperados) // 2)
        melhor, melhor_chave = None, (-1, -1)

        for janela in app.windows():
            try:
                ids = {
                    getattr(c.element_info, "automation_id", "") or ""
                    for c in janela.descendants(control_type="Edit")
                }
            except Exception:
                continue
            chave = (len(esperados & ids), len(ids))
            if chave > melhor_chave:
                melhor, melhor_chave = janela, chave

        if melhor is None or melhor_chave[0] < minimo:
            raise RuntimeError(
                "a janela do %s nao parece ser a Consulta CT-e: %d de %d "
                "campos do mapa encontrados. Abra o CT-e na tela Consulta CT-e."
                % (self.processo, melhor_chave[0], len(esperados))
            )

        self.acertos_do_mapa = melhor_chave[0]
        self.total_de_campos = melhor_chave[1]
        return melhor

    def conectar(self, atualizar=False):
        """Garante a janela e descarta o indice de controles.

        A janela pode ser reaproveitada entre registros. O indice, nunca:
        o Cadastro recria os Edit ao trocar de CT-e, e um wrapper antigo
        devolve o valor do momento em que foi capturado.
        """
        if not self.processo:
            raise RuntimeError("mapa.json sem a chave 'processo'")

        if self.janela is not None and not atualizar:
            try:
                if self.janela.exists(timeout=0.2):
                    self._indice = {}
                    return self.janela
            except Exception:
                pass

        self.janela = None
        self._indice = {}

        if not self.processo_rodando():
            raise RuntimeError("%s nao esta rodando nesta maquina." % self.processo)

        app = Application(backend="uia").connect(
            path=self.processo, timeout=TIMEOUT_CONEXAO
        )

        self.janela = self._melhor_janela(app)
        try:
            self.janela.set_focus()
        except Exception:
            pass

        self._indice = {}
        return self.janela

    def realinhar(self):
        """Reencontra a janela que expoe os campos."""
        app = Application(backend="uia").connect(
            path=self.processo, timeout=TIMEOUT_CONEXAO
        )
        self.janela = self._melhor_janela(app)
        self._indice = {}
        return self.janela

    def esquecer(self):
        """Descarta janela e indice. Use ao trocar de CT-e."""
        self.janela = None
        self._indice = {}

    # --------------------------------------------------------- indice --

    def _indexar(self, procurados=None):
        """Uma passada so, substituindo o indice. Para cedo quando achou tudo."""
        procurados = set(procurados or ())
        indice = {}
        try:
            for controle in self.janela.descendants(control_type="Edit"):
                auto_id = getattr(controle.element_info, "automation_id", "") or ""
                if not auto_id or auto_id in indice:
                    continue
                indice[auto_id] = controle
                if procurados and procurados <= indice.keys():
                    break
        except Exception as exc:
            raise RuntimeError("nao consegui varrer os campos: %s" % exc)

        self._indice = indice
        return indice

    def _vivo(self, controle, auto_id):
        try:
            if getattr(controle.element_info, "automation_id", "") != auto_id:
                return False
        except Exception:
            return False
        try:
            if not controle.exists(timeout=0.1):
                return False
        except Exception:
            pass
        return True

    def _controle(self, auto_id):
        """Devolve um controle vivo; descarta wrapper de arvore anterior."""
        controle = self._indice.get(auto_id)
        if controle is not None and not self._vivo(controle, auto_id):
            self._indice.pop(auto_id, None)
            controle = None

        if controle is None:
            self._indexar({auto_id})
            controle = self._indice.get(auto_id)

        if controle is None:
            raise RuntimeError("campo %s nao esta na tela agora" % auto_id)
        return controle

    def _ler(self, controle):
        try:
            valor = controle.get_value()
        except Exception:
            valor = None

        limpo = limpar_rotulo(valor)
        if limpo:
            return limpo

        try:
            return limpar_rotulo(controle.window_text())
        except Exception:
            return ""

    def _valor_bruto(self, auto_id):
        """Uma leitura, sem conferencia."""
        self.leituras += 1
        try:
            controle = self._controle(auto_id)
        except RuntimeError:
            return ""

        try:
            return self._ler(controle)
        except Exception:
            try:
                self._indice.pop(auto_id, None)
                return self._ler(self._controle(auto_id))
            except Exception:
                return ""

    def _valor(self, auto_id, conferir=True):
        """Aceita o valor so quando as leituras concordam.

        Duas leituras iguais bastam. Se divergirem, uma terceira decide por
        maioria. Sem maioria, devolve vazio.
        """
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

    def _aviso_instavel(self):
        if not self.divergencias_de_leitura:
            return ""
        return (
            ", %d campo(s) descartado(s) por leitura instavel"
            % self.divergencias_de_leitura
        )

    # -------------------------------------------------------- leitura --

    def ler_blocos(self, papeis=None, avisar=None):
        """Le CNPJ de todos os papeis; I.E. e UF so de quem tem documento."""
        self.leituras = 0
        self.divergencias_de_leitura = 0

        alvo = {}
        for papel in list(papeis or self.campos.keys()):
            dados = self.campos.get(papel) or {}
            if not isinstance(dados, dict):
                continue
            mapa = {c: dados[c] for c in CAMPOS if dados.get(c)}
            if mapa:
                alvo[papel] = mapa

        if not alvo:
            return {}

        # uma varredura por leitura; descarta qualquer wrapper anterior
        self._indice = {}
        self._indexar()

        cnpjs = {p: self._valor(m["cnpj"]) for p, m in alvo.items() if m.get("cnpj")}
        com_documento = [p for p, v in cnpjs.items() if v.strip()]

        retrato = {}
        for papel, mapa in alvo.items():
            dados = {}
            if "cnpj" in mapa:
                dados["cnpj"] = cnpjs.get(papel, "")
            if papel in com_documento:
                for campo in ("ie", "uf"):
                    if campo in mapa:
                        dados[campo] = self._valor(mapa[campo])
            retrato[papel] = dados

        if avisar:
            avisar(
                "lidos %d bloco(s) com documento em %d leitura(s)%s"
                % (len(com_documento), self.leituras, self._aviso_instavel())
            )
        return retrato

    def ler_todos(self, avisar=None):
        """Compatibilidade com o painel."""
        return self.ler_blocos(avisar=avisar)
