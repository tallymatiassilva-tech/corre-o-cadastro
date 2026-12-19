"""Le apenas CNPJ, I.E. e UF dos blocos da tela Consulta CT-e.
Somente leitura: nao clica em 'Editar Dados', nao escreve, nao salva.

Regras de leitura:
  * a janela e reaproveitada entre leituras; o indice de controles NUNCA e
    reaproveitado entre registros. O Cadastro recria os Edit ao trocar de
    CT-e e um wrapper antigo devolve o valor de quando foi capturado.
  * cada campo so e aceito quando as leituras concordam, conforme a politica
    de conferencia escolhida. Sem maioria, volta vazio.
  * a janela em foco precisa expor metade dos auto_id do mapa.

VARREdura por ESCOPO (por que isso existe)

    Medido no painel: a varredura da janela custa ~2.2s e NAO depende de
    quantos campos serao lidos. Um bloco com 6 leituras custou 2.23s; quatro
    blocos com 25 leituras custaram 2.12s. A leitura de campo e gratuita;
    o custo inteiro esta em descendants(control_type="Edit") sobre os 278
    controles do Cadastro.

    O "break quando achou tudo" que existia aqui NAO economizava nada, e o
    comentario anterior estava errado: descendants() monta a lista inteira
    antes de devolver o primeiro item, e o filtro por control_type percorre
    todos os controles por RPC. O break so cortava o laco Python depois.

    O ganho vem de varrer MENOS controles. Quando todos os campos pedidos
    compartilham um mesmo container (GroupBox, TabSheet), _indexar varre so
    esse container. E seguro: descendants() devolve wrappers frescos, entao
    nao ha risco de valor congelado - o que se guarda entre cliques e o
    ESCOPO da busca, nunca os controles.

    Se os campos estiverem em containers distintos, nada muda: o escopo e
    descartado, a varredura volta para a janela e o custo continua 2.2s.
    Nao ha como saber antes de tentar, e a tentativa custa uma varredura.

Custo de conexao:
  * a janela viva e checada por IsWindow do win32, nao por exists() do UIA.
    Um wrapper UIA paga atualizacao de elemento, e neste Cadastro com 278
    controles isso custou 4 segundos por clique no painel.
  * o Application e reaproveitado entre conexoes.
  * conectar() e serializado por trava: _aquecer e verificar rodam em
    threads diferentes e podem chegar juntos.
  * _melhor_janela tenta, nesta ordem: handle aceito, janela em foco,
    varredura completa com parada no primeiro acerto integral. Custava 7.24s
    antes disso; com a janela em foco acertando, fica perto de 1s.

CORRECAO DO CAMINHO DO MAPA

    MAPA = Path("mapa.json") resolvido contra o diretorio de trabalho dava
    FileNotFoundError no empacotado: o PyInstaller poe datas= em _internal e
    pasta_base() devolve a pasta do executavel. Agora localizar_mapa()
    procura na pasta do app, em dados/ e no diretorio atual, e o erro lista
    os caminhos tentados.
"""

import ctypes
import json
import sys
import threading
import time
import unicodedata
from pathlib import Path

from pywinauto import Application

MAPA = Path("mapa.json")
TIMEOUT_CONEXAO = 8
CAMPOS = ("cnpj", "ie", "uf")
POLITICAS = ("todos", "minima", "nenhuma")
CRITICOS = ("cnpj", "ie")

# quantas janelas e quantos auto_id cabem na mensagem de erro
JANELAS_NA_MENSAGEM = 4
IDS_NA_MENSAGEM = 6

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

_user32 = None


def sem_acento(valor):
    return unicodedata.normalize("NFKD", valor or "").encode("ascii", "ignore").decode()


def limpar_rotulo(valor):
    bruto = (valor or "").strip()
    if not bruto:
        return ""
    if sem_acento(bruto).strip().upper().rstrip(".") in ROTULOS:
        return ""
    return bruto


# ------------------------------------------------------------ caminhos ----
def _pasta_base():
    """Pasta do executavel quando congelado; a do projeto em dev.

    Import tardio de caminhos: este modulo tambem roda sozinho em teste, e
    um import de topo criaria dependencia circular se caminhos algum dia
    importar leitor.
    """
    try:
        from caminhos import pasta_base

        return pasta_base()
    except Exception:
        if getattr(sys, "frozen", False):
            return Path(sys.executable).resolve().parent
        return Path(__file__).resolve().parent


def localizar_mapa(nome=MAPA):
    """Caminho do mapa, procurado onde ele realmente pode estar.

    Tres tentativas, nesta ordem:
        1. pasta do app        - onde o build.ps1 copia no empacotado
        2. pasta dados/        - organizacao alternativa
        3. diretorio atual     - dev, quando o painel e aberto da pasta certa

    Caminho absoluto passa direto: quem informou sabe o que quer.

    Falhar aqui e melhor que falhar depois. O erro anterior era um
    FileNotFoundError cru dentro do __init__, apresentado ao operador como
    "Falhou" generico.
    """
    alvo = Path(nome)
    if alvo.is_absolute():
        tentativas = [alvo]
    else:
        base = _pasta_base()
        tentativas = [base / alvo, base / "dados" / alvo, Path.cwd() / alvo]

    vistos = []
    for caminho in tentativas:
        if caminho in vistos:
            continue
        vistos.append(caminho)
        if caminho.is_file():
            return caminho

    raise RuntimeError(
        "mapa.json nao encontrado. Procurei em:\n  %s\n"
        "No executavel, ele precisa ficar AO LADO do .exe, nunca dentro de "
        "_internal: o PyInstaller poe o conteudo de datas= em _internal, e "
        "este modulo le pela pasta do app." % "\n  ".join(str(c) for c in vistos)
    )


def janela_viva(handle):
    """Existe HWND vivo? True/False, ou None quando nao da para saber.

    IsWindow e win32 puro: responde na hora e nao toca na arvore UIA, ao
    contrario de Wrapper.exists(), que paga atualizacao de elemento.
    """
    global _user32
    if not handle:
        return None
    try:
        if _user32 is None:
            _user32 = ctypes.WinDLL("user32", use_last_error=True)
            _user32.IsWindow.argtypes = [ctypes.c_void_p]
            _user32.IsWindow.restype = ctypes.c_bool
        return bool(_user32.IsWindow(ctypes.c_void_p(handle)))
    except Exception:
        return None


class Leitor:
    def __init__(self, caminho_mapa=MAPA, conferencia="todos"):
        self.caminho_mapa = localizar_mapa(caminho_mapa)
        dados = json.loads(self.caminho_mapa.read_text(encoding="utf-8"))
        if not isinstance(dados, dict):
            raise RuntimeError("%s nao contem um objeto JSON" % self.caminho_mapa)

        self.processo = dados.get("processo", "")
        self.campos = dados.get("campos") or dados.get("blocos") or {}
        if not self.campos:
            raise RuntimeError(
                "%s sem 'campos' nem 'blocos': o mapa esta vazio" % self.caminho_mapa
            )

        self._trava = threading.Lock()
        self.janela = None
        self._app = None
        self._indice = {}
        self._confiaveis = set()
        self._ausentes = set()
        self._pid = None
        # handle da janela aceita na ultima varredura. Dica, nao cache.
        self._handle = None
        # escopo estreito da varredura: container que expos todos os campos
        # pedidos na ultima tentativa. Guarda a AREA da busca, nunca os
        # controles. None = varrer a janela inteira.
        self._escopo = None
        self._escopo_tentado = False
        self.leituras = 0
        self.divergencias_de_leitura = 0
        self.acertos_do_mapa = 0
        self.total_de_campos = 0
        # tempo total gasto em varredura na ultima chamada de ler_blocos,
        # em segundos. Separa "a arvore esta cara" de "as leituras de campo
        # estao caras" - e as duas tem correcoes diferentes.
        self.ultima_varredura = 0.0
        self.conferencia = conferencia if conferencia in POLITICAS else "todos"

        # auto_id -> nome do campo, para a politica de conferencia
        self._campo_de = {}
        for dados_papel in self.campos.values():
            if isinstance(dados_papel, dict):
                for campo, auto_id in dados_papel.items():
                    if auto_id:
                        self._campo_de[auto_id] = campo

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
        a aba de consulta, com 12 Edit e zero acertos, deixa de ser aceita e
        o operador recebe erro explicito em vez de retrato vazio.

        Tres tentativas, nesta ordem:
          1. o handle aceito na vez anterior. Reconectar - erro de leitura,
             ERP reiniciado, clique durante o aquecimento - repetia tudo
             sem necessidade;
          2. a janela em foco, que e a que o operador esta olhando;
          3. varredura completa, parando no primeiro acerto integral.

        Custava 7.24s na primeira conexao quando so existia o passo 3.
        """
        esperados = self._todos_auto_ids()
        minimo = max(1, len(esperados) // 2)

        def varrer(janela):
            """(ids, erro). ids None quando a varredura falhou."""
            try:
                ids = {
                    getattr(c.element_info, "automation_id", "") or ""
                    for c in janela.descendants(control_type="Edit")
                }
                return ids, ""
            except Exception as exc:
                return None, "erro ao varrer: %s" % exc

        def aceitar(janela, ids):
            self.acertos_do_mapa = len(esperados & ids)
            self.total_de_campos = len(ids)
            self._handle = getattr(janela, "handle", None)
            return janela

        # 1. o handle aceito na vez anterior, se ainda estiver util
        if self._handle:
            try:
                janela = app.window(handle=self._handle)
                ids, _ = varrer(janela)
                if ids is not None and len(esperados & ids) >= minimo:
                    return aceitar(janela, ids)
            except Exception:
                pass
            self._handle = None

        # 2. a janela em foco: e a que o operador esta usando
        try:
            janela = app.top_window()
        except Exception:
            janela = None
        if janela is not None:
            ids, _ = varrer(janela)
            if ids is not None and len(esperados & ids) >= minimo:
                return aceitar(janela, ids)

        # 3. varredura completa, parando no primeiro acerto integral
        melhor = None
        melhor_ids = set()
        melhor_chave = (-1, -1)
        vistoriadas = []
        for janela in app.windows():
            try:
                titulo = janela.window_text()
            except Exception:
                titulo = "?"
            ids, erro = varrer(janela)
            if ids is None:
                vistoriadas.append((titulo, -1, [erro]))
                continue
            limpos = sorted(i for i in ids if i)
            chave = (len(esperados & ids), len(ids))
            vistoriadas.append((titulo, len(ids), limpos[:IDS_NA_MENSAGEM]))
            if chave > melhor_chave:
                melhor, melhor_ids, melhor_chave = janela, ids, chave
                if chave[0] == len(esperados):
                    break
        if melhor is None or melhor_chave[0] < minimo:
            raise RuntimeError(
                "a janela do %s nao parece ser a Consulta CT-e: %d de %d "
                "campos do mapa encontrados. Visto: %s. Abra o CT-e na tela "
                "Consulta CT-e."
                % (
                    self.processo,
                    melhor_chave[0],
                    len(esperados),
                    self._resumo_janelas(vistoriadas),
                )
            )
        return aceitar(melhor, melhor_ids)

    def _resumo_janelas(self, vistoriadas):
        """Uma linha por janela, curta o bastante para caber num dialogo."""
        if not vistoriadas:
            return "nenhuma janela encontrada"
        partes = []
        for titulo, total, ids in vistoriadas[:JANELAS_NA_MENSAGEM]:
            if total < 0:
                partes.append("%r: %s" % (titulo, ids[0]))
                continue
            partes.append(
                "%r com %d Edit: %s" % (titulo, total, ", ".join(ids) or "sem id")
            )
        if len(vistoriadas) > JANELAS_NA_MENSAGEM:
            partes.append("+%d janela(s)" % (len(vistoriadas) - JANELAS_NA_MENSAGEM))
        return " | ".join(partes)

    def _aplicacao(self):
        """Reaproveita o Application entre conexoes.

        Application.connect() custa segundos e o alvo nao muda enquanto o
        processo for o mesmo. Se o Cadastro for reiniciado, _melhor_janela
        falha, _app e zerado e a reconexao acontece uma unica vez.
        """
        if self._app is not None:
            return self._app
        self._app = Application(backend="uia").connect(
            path=self.processo, timeout=TIMEOUT_CONEXAO
        )
        return self._app

    def _limpar_indice(self):
        self._indice = {}
        self._confiaveis = set()
        self._ausentes = set()

    def _esquecer_escopo(self):
        """Descarta a area de busca conhecida.

        Chamado quando a janela muda de identidade: o container de antes pode
        nao ser mais o mesmo no de agora, e varrer a area errada devolveria
        indice vazio - o que o codigo trataria como "campo ausente", nao como
        erro de escopo.
        """
        self._escopo = None
        self._escopo_tentado = False

    def conectar(self, atualizar=False, avisar=None):
        """Serializa a conexao: _aquecer e verificar podem chegar juntos.

        Sem a trava, dois conectar() simultaneos criam dois Application,
        varrem as janelas duas vezes e deixam self._app com o perdedor. O
        segundo espera o primeiro terminar e encontra "janela reaproveitada".

        Roda em thread de trabalho, nunca na thread do Tk, entao a espera nao
        congela a interface.
        """
        with self._trava:
            return self._conectar(atualizar=atualizar, avisar=avisar)

    def _conectar(self, atualizar=False, avisar=None):
        """Garante a janela e descarta o indice de controles.

        A janela pode ser reaproveitada entre registros. O indice, nunca:
        o Cadastro recria os Edit ao trocar de CT-e, e um wrapper antigo
        devolve o valor do momento em que foi capturado.
        """
        if not self.processo:
            raise RuntimeError("%s sem a chave 'processo'" % self.caminho_mapa)

        if self.janela is not None and not atualizar:
            vivo = janela_viva(getattr(self.janela, "handle", None))
            if vivo is None:
                try:
                    vivo = bool(self.janela.exists(timeout=0.2))
                except Exception:
                    vivo = False
            if vivo:
                self._limpar_indice()
                if avisar:
                    avisar("conectar: janela reaproveitada")
                return self.janela
            motivo = "a janela nao existe mais"
        elif atualizar:
            motivo = "atualizar=True"
        else:
            motivo = "sem janela em memoria"

        self.janela = None
        self._limpar_indice()
        if not self.processo_rodando():
            self._app = None
            raise RuntimeError("%s nao esta rodando nesta maquina." % self.processo)

        t0 = time.perf_counter()
        app = self._aplicacao()
        t_connect = time.perf_counter() - t0

        t0 = time.perf_counter()
        try:
            self.janela = self._melhor_janela(app)
        except Exception:
            # o Application em cache pode apontar para um processo morto
            self._app = None
            app = self._aplicacao()
            self.janela = self._melhor_janela(app)
        t_melhor = time.perf_counter() - t0

        t0 = time.perf_counter()
        try:
            self.janela.set_focus()
        except Exception:
            pass
        t_focus = time.perf_counter() - t0

        self._limpar_indice()
        if avisar:
            avisar(
                "conectar: RECONECTOU (%s) | connect %.2fs | "
                "melhor_janela %.2fs | set_focus %.2fs"
                % (motivo, t_connect, t_melhor, t_focus)
            )
        return self.janela

    def realinhar(self):
        """Reencontra a janela que expoe os campos.

        Usa a mesma trava de conectar: se um clique estiver conectando
        enquanto isto roda, as duas varreduras competiriam pelo mesmo
        Application e self._app poderia ficar com o perdedor.

        Descarta o handle e o escopo: se alguem pediu realinhamento, e porque
        desconfia da janela atual, e reaproveitar as duas dicas seria
        contradizer o pedido.
        """
        with self._trava:
            self._handle = None
            self._esquecer_escopo()
            app = self._aplicacao()
            self.janela = self._melhor_janela(app)
            self._limpar_indice()
            return self.janela

    def esquecer(self):
        """Descarta janela, Application, indice, handle e escopo.

        Use ao trocar de CT-e.
        """
        with self._trava:
            self.janela = None
            self._app = None
            self._handle = None
            self._esquecer_escopo()
            self._limpar_indice()

    # --------------------------------------------------------- indice --
    def _varrer(self, no, procurados):
        """Varre um no da arvore e devolve {auto_id: controle}.

        None quando a varredura falhou - o chamador decide se cai para a
        janela. Devolve wrappers FRESCOS: descendants() sempre materializa os
        elementos de novo, entao nenhum valor fica congelado.
        """
        indice = {}
        try:
            for controle in no.descendants(control_type="Edit"):
                auto_id = getattr(controle.element_info, "automation_id", "") or ""
                if not auto_id or auto_id in indice:
                    continue
                indice[auto_id] = controle
        except Exception:
            return None
        return indice

    def _fixar_escopo(self, indice, procurados):
        """Guarda o container comum dos campos, quando ele existe.

        Uma varredura a mais, uma unica vez: so roda quando ainda nao ha
        escopo. A partir dela, cada clique varre o container em vez dos 278
        controles da janela.

        Exige que os campos pedidos compartilhem o MESMO pai. Se estiverem
        em GroupBoxes distintos, nao ha container comum e o escopo continua
        vazio - o custo volta a ser o da janela, sem prejuizo.
        """
        if len(procurados) < 2 or not procurados <= indice.keys():
            return
        try:
            pai = next(c for a, c in indice.items() if a in procurados).parent()
            no_pai = {
                getattr(c.element_info, "automation_id", "") or ""
                for c in pai.descendants(control_type="Edit")
            }
        except Exception:
            return
        if procurados <= no_pai:
            self._escopo = pai

    def _indexar(self, procurados=None):
        """Substitui o indice de controles, tentando varrer o minimo.

        Ordem: escopo conhecido, depois a janela inteira. Quando o escopo
        responde todos os campos pedidos, a varredura custa uma fracao da
        janela. Quando nao responde, e descartado e a janela e varrida - o
        escopo guarda a AREA da busca, nunca os controles, entao nao ha risco
        de devolver wrapper velho.

        Registra o tempo total em self.ultima_varredura. Sem esse numero nao
        da para saber se a lentidao do clique esta na arvore ou nas leituras
        de campo.
        """
        procurados = set(procurados or ())
        inicio = time.perf_counter()

        # 1. escopo estreito, quando ja conhecido
        if self._escopo is not None:
            indice = self._varrer(self._escopo, procurados)
            if indice is not None and (not procurados or procurados <= indice.keys()):
                self.ultima_varredura = time.perf_counter() - inicio
                self._indice = indice
                self._confiaveis = set(indice)
                return indice
            # o escopo nao serve mais: descarta e vae para a janela
            self._escopo = None

        # 2. janela inteira
        indice = self._varrer(self.janela, procurados)
        if indice is None:
            raise RuntimeError("nao consegui varrer os campos da janela")

        # 3. tenta fixar o escopo, uma unica vez por janela
        if not self._escopo_tentado:
            self._escopo_tentado = True
            self._fixar_escopo(indice, procurados)

        self.ultima_varredura = time.perf_counter() - inicio
        self._indice = indice
        # o que acabou de ser varrido e fresco: nao precisa de exists()
        self._confiaveis = set(indice)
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
        if auto_id in self._ausentes:
            raise RuntimeError("campo %s nao esta na tela agora" % auto_id)

        controle = self._indice.get(auto_id)
        if controle is not None and auto_id not in self._confiaveis:
            if not self._vivo(controle, auto_id):
                self._indice.pop(auto_id, None)
                controle = None

        if controle is None:
            self._indexar({auto_id})
            controle = self._indice.get(auto_id)

        if controle is None:
            self._ausentes.add(auto_id)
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
                self._confiaveis.discard(auto_id)
                return self._ler(self._controle(auto_id))
            except Exception:
                return ""

    def _confere(self, auto_id):
        """A politica decide se vale pagar a segunda leitura."""
        if self.conferencia == "nenhuma":
            return False
        if self.conferencia == "minima":
            return self._campo_de.get(auto_id, "") in CRITICOS
        return True

    def _valor(self, auto_id):
        """Aceita o valor so quando as leituras concordam.

        Duas leituras iguais bastam. Se divergirem, uma terceira decide por
        maioria. Sem maioria, devolve vazio.
        """
        primeiro = self._valor_bruto(auto_id)
        if not primeiro or not self._confere(auto_id):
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
    def ler_blocos(self, papeis=None, avisar=None, conferencia=None):
        """Le CNPJ de todos os papeis; I.E. e UF so de quem tem documento."""
        if conferencia in POLITICAS:
            self.conferencia = conferencia
        self.leituras = 0
        self.divergencias_de_leitura = 0
        self.ultima_varredura = 0.0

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

        pedidos = {a for m in alvo.values() for a in m.values()}
        self._limpar_indice()
        self._indexar(pedidos)
        # o que nao apareceu nesta varredura nao esta na tela. Marcar aqui
        # evita que _controle pague uma varredura nova por campo ausente.
        self._ausentes = {a for a in pedidos if a not in self._indice}

        cnpjs = {p: self._valor(m["cnpj"]) for p, m in alvo.items() if m.get("cnpj")}
        com_documento = [p for p, v in cnpjs.items() if v.strip()]
        sem_documento = [p for p in alvo if p in cnpjs and not cnpjs[p].strip()]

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
                "   (varredura %.2fs%s)"
                % (
                    len(com_documento),
                    self.leituras,
                    self._aviso_instavel(),
                    self.ultima_varredura,
                    ", escopo" if self._escopo is not None else "",
                )
            )
            if sem_documento:
                avisar("sem CNPJ na tela: %s" % ", ".join(sem_documento))
            if self._ausentes:
                avisar("%d campo(s) inexistente(s) na tela" % len(self._ausentes))
        return retrato

    def ler_todos(self, avisar=None):
        """Compatibilidade com o painel."""
        return self.ler_blocos(avisar=avisar)

    def estatisticas(self):
        return {
            "leituras": self.leituras,
            "divergencias": self.divergencias_de_leitura,
            "ausentes": len(self._ausentes),
            "conferencia": self.conferencia,
            "varredura": self.ultima_varredura,
            "escopo": self._escopo is not None,
        }
