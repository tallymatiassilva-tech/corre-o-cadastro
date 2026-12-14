"""Le apenas CNPJ, I.E. e UF dos blocos da tela Consulta CT-e.

Somente leitura: nao clica em 'Editar Dados', nao escreve, nao salva.

Rapidez:
  * o handle da janela e reaproveitado entre leituras (sem re-varrer)
  * _indexar roda sob demanda: so quando um handle falha
  * o PID do Cadastro.exe e guardado depois do primeiro acerto

Fatos da tela, confirmados pelo mapeamento:
  * o top-level do Cadastro.exe tem titulo vazio; 'Consulta CT-e' e janela
    MDI. A janela certa e escolhida pelo conteudo, nunca pelo titulo.
  * os 40 auto_id do mapa.json existem e apontam para os campos certos.
  * expedidor e recebedor exibem o rotulo dentro do Edit ('CEP', 'I.E'...),
    por isso o valor passa por limpar_rotulo.
  * leitura em duas fases: CNPJ primeiro; I.E. e UF so de quem tem documento.
"""
import json
import unicodedata
from pathlib import Path

from pywinauto import Application

MAPA = Path("mapa.json")
TIMEOUT_CONEXAO = 8
CAMPOS = ("cnpj", "ie", "uf")

ROTULOS = {
    "CEP", "RAZAO", "RAZAO SOCIAL", "I.E", "IE", "INSCRICAO ESTADUAL",
    "ENDERECO", "CIDADE", "BAIRRO", "UF", "PESSOA", "CNPJ", "FONE",
    "DATA", "TELEFONE",
}


def sem_acento(valor):
    return (unicodedata.normalize("NFKD", valor or "")
            .encode("ascii", "ignore").decode())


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
        esperados = self._todos_auto_ids()
        melhor, melhor_chave = None, (-1, -1)

        for janela in app.windows():
            try:
                ids = {getattr(c.element_info, "automation_id", "") or ""
                       for c in janela.descendants(control_type="Edit")}
            except Exception:
                continue
            chave = (len(esperados & ids), len(ids))
            if chave > melhor_chave:
                melhor, melhor_chave = janela, chave

        if melhor is None or melhor_chave[1] == 0:
            raise RuntimeError(
                "nenhuma janela do %s expoe campos. O CT-e esta aberto na "
                "tela Consulta CT-e?" % self.processo)

        self.acertos_do_mapa = melhor_chave[0]
        self.total_de_campos = melhor_chave[1]
        return melhor

    def conectar(self):
        if not self.processo:
            raise RuntimeError("mapa.json sem a chave 'processo'")

        # janela ainda viva: reutiliza sem varrer nada
        if self.janela is not None:
            try:
                if self.janela.exists(timeout=0.2):
                    return self.janela
            except Exception:
                pass
            self.janela = None
            self._indice = {}

        if not self.processo_rodando():
            raise RuntimeError(
                "%s nao esta rodando nesta maquina." % self.processo)

        app = Application(backend="uia").connect(
            path=self.processo, timeout=TIMEOUT_CONEXAO)

        self.janela = self._melhor_janela(app)
        try:
            self.janela.set_focus()
        except Exception:
            pass

        self._indice = {}
        return self.janela

    def esquecer(self):
        """Descarta janela e indice. Use ao trocar de CT-e."""
        self.janela = None
        self._indice = {}

    # --------------------------------------------------------- indice --

    def _indexar(self, procurados=None):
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

    def _controle(self, auto_id):
        if auto_id not in self._indice:
            self._indexar({auto_id})
        if auto_id not in self._indice:
            raise RuntimeError("campo %s nao esta na tela agora" % auto_id)
        return self._indice[auto_id]

    def _valor(self, auto_id):
        self.leituras += 1
        try:
            controle = self._controle(auto_id)
        except RuntimeError:
            return ""

        try:
            return self._ler(controle)
        except Exception:
            # handle invalido: a tela foi redesenhada, reindexa uma vez
            try:
                self._indexar({auto_id})
                return self._ler(self._controle(auto_id))
            except Exception:
                return ""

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

    # -------------------------------------------------------- leitura --

    def ler_blocos(self, papeis=None, avisar=None):
        """Le CNPJ de todos os papeis; I.E. e UF so de quem tem documento."""
        self.leituras = 0
        papeis = list(papeis or self.campos.keys())

        alvo = {}
        for papel in papeis:
            dados = self.campos.get(papel) or {}
            if not isinstance(dados, dict):
                continue
            mapa = {c: dados[c] for c in CAMPOS if dados.get(c)}
            if mapa:
                alvo[papel] = mapa

        if not alvo:
            return {}

        cnpjs = {p: self._valor(m["cnpj"])
                 for p, m in alvo.items() if m.get("cnpj")}
        com_documento = [p for p, v in cnpjs.items() if v.strip()]

        pedidos = {alvo[p][c] for p in com_documento
                   for c in ("ie", "uf") if c in alvo[p]}
        if pedidos:
            self._indexar(pedidos)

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
            avisar("lidos %d bloco(s) com documento em %d leitura(s)"
                   % (len(com_documento), self.leituras))
        return retrato