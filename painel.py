"""Verificador de I.E. em CT-e, com consulta do Simples Nacional.
Le a tela, consulta o CCC e informa a I.E. correta.
A referencia e o cadastro da SEFAZ, nunca o que a tela mostra.

Rapidez:
  * marque so os papeis que quer verificar antes de ler
  * uma unica divergencia ja vai copiada para a area de transferencia
  * a conexao e aquecida ao abrir, em segundo plano
  * o Sintegra e criado uma vez por fonte e reaproveitado entre cliques:
    antes cada clique recarregava o cache do disco
  * CNPJ+UF repetido entre blocos consultado uma unica vez
  * Simples com CNPJ repetido consultado uma vez
  * tempo por etapa, consultas de cache e idas a rede no log
  * idade do dado de cache visivel na coluna SITUACAO

Ignorar cache:
    A caixa chega ate o CCC com forcar=True, e nao so ao cache do Sintegra.
    Antes ela desligava apenas a camada de cima, a de baixo respondia e o
    resultado voltava com carimbo novo: a idade exibida mentia.
    A instancia do Sintegra muda de chave quando a caixa muda, senao a fonte
    nascida com forcar=False continuaria valendo pelo resto da sessao.

NAO escreve nada. NAO clica em 'Editar Dados'. NAO salva.
Interface compacta: as constantes abaixo controlam o tamanho de tudo.
Para checar a VPN sem abrir o app: python fonte_cache.py --status
"""

# >>> ssl-sistema
# Fala o requests pelo store do Windows. Sem isto, CA brasileira
# (ICP-Brasil) falha no HTTPS mesmo com a rede funcionando.
try:
    import truststore as _truststore

    _truststore.inject_into_ssl()
except Exception:
    pass
# <<< ssl-sistema

# >>> ancora-dados
# Ancorar ANTES de importar corretor/sintegra: esses modulos calculam
# Path("dados") no momento do import e ficariam no diretorio errado.
from caminhos import ancorar

ancorar()
# <<< ancora-dados

import queue
import threading
import time
import tkinter as tk
import traceback
from datetime import datetime
from tkinter import messagebox, ttk

import ie_digito
import tema
from corretor import Bloco, documento_formatado, plano_de, tipo_documento
from fonte_automatica import MODOS as MODOS_FONTE
from fonte_automatica import abrir_fonte
from sintegra import Sintegra

PAPEIS = ("remetente", "destinatario", "tomador", "expedidor", "recebedor")

COR = {
    "corrigir": "#A86000",
    "conferir": "#A86000",
    "bloqueado": "#B3261E",
    "ok": "#1E7A46",
}

# --- desempenho: mexa com consciencia ---
#
# PARALELO_CCC = 1 consulta o CCC em serie, que e o comportamento seguro.
# Suba para 3 apenas se a fonte tolerar chamadas simultaneas. Se a fonte
# mantiver sessao HTTP com estado ou automacao de janela, deixe em 1: a
# concorrencia pode trocar respostas entre CNPJ, o pior defeito possivel aqui.
#
# PARALELO_SIMPLES = 1 pelo mesmo motivo: simples.py grava cache em disco e
# precisa de trava propria antes de rodar em varias threads. A deduplicacao
# de CNPJ repetido vale nos dois casos e nao tem risco. Note que simples.py
# impoe INTERVALO_MINIMO global entre chamadas, entao paralelizar aqui nao
# encurta a espera - so trocaria espera por risco.
PARALELO_CCC = 1
PARALELO_SIMPLES = 1

# --- tamanho da interface: mexa so aqui ---
FONTE = 8
FONTE_MONO = 8
ALTURA_LINHA = 17
ALTURA_LOG = 6
JANELA = "900x520"
MINIMO = (820, 450)

# >>> diagnostico-rede
import sys
from pathlib import Path

from diagnostico import abrir_diagnostico, rodar_standalone


def _abrir_diagnostico_rede(janela_pai=None):
    """Abre o diagnostico em processo separado; se falhar, abre janela filha."""
    import subprocess

    try:
        if getattr(sys, "frozen", False):
            cmd = [sys.executable, "--diagnostico"]
        else:
            alvo = Path(__file__).resolve().with_name("diagnostico.py")
            cmd = [sys.executable, str(alvo)]
        subprocess.Popen(cmd)
        return None
    except Exception:
        return abrir_diagnostico(janela_pai)


if __name__ == "__main__" and "--diagnostico" in sys.argv:
    rodar_standalone()
    raise SystemExit(0)
# <<< diagnostico-rede


class Painel(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Verificador de I.E. em CT-e  |  " + tema.AUTORA)
        self.geometry(JANELA)
        self.minsize(*MINIMO)
        self._ajustar_fontes()
        self.fila = queue.Queue()
        self.ocupado = False
        self.leitor = None
        self.blocos = []
        self.plano = []
        self.corretas = {}
        self.duvidosos = []
        self.simples_de = {}
        self.copiado_auto = ""
        self.copiado_lote = False
        self._sintegra = {}
        self.marcados = {p: tk.BooleanVar(value=True) for p in PAPEIS}
        self.consultar_simples = tk.BooleanVar(value=True)
        self.modo_fonte = tk.StringVar(value="auto")
        self.ignorar_cache = tk.BooleanVar(value=False)
        self.conferencia = tk.StringVar(value="todos")
        self._montar()
        self.after(120, self._drenar)
        self.after(600, self._aquecer)
        self.protocol("WM_DELETE_WINDOW", self._fechar)

    # -------------------------------------------------------- visual --
    def _ajustar_fontes(self):
        self.estilo = tema.aplicar(self, fonte=FONTE, altura_linha=ALTURA_LINHA)

    # ------------------------------------------------------ interface --
    def _montar(self):
        faixa = ttk.Frame(self, style="Faixa.TFrame")
        faixa.pack(fill="x", side="top")
        ttk.Label(faixa, text="Verificador de I.E. em CT-e", style="Faixa.TLabel").pack(
            side="left"
        )
        ttk.Label(faixa, text="consulta CCC / SEFAZ", style="FaixaFraco.TLabel").pack(
            side="right"
        )

        topo = ttk.Frame(self, padding=(6, 6, 6, 0))
        topo.pack(fill="x")
        self.botoes = {}
        for coluna, (rotulo, acao, largura) in enumerate(
            [
                ("Ler e verificar", self.verificar, 15),
                ("Copiar I.E.", self.copiar_ie, 11),
                ("Copiar todas", self.copiar_todas, 12),
            ]
        ):
            b = ttk.Button(
                topo,
                text=rotulo,
                command=acao,
                width=largura,
                style="Principal.TButton" if coluna == 0 else "TButton",
            )
            b.grid(row=0, column=coluna, padx=(0, 4))
            self.botoes[rotulo] = b

        # >>> diagnostico-rede
        self.btn_rede = ttk.Button(
            topo,
            text="Testar rede (CNPJ)",
            width=18,
            command=lambda: _abrir_diagnostico_rede(self),
        )
        self.btn_rede.grid(row=0, column=3, padx=(0, 4))
        # <<< diagnostico-rede

        # >>> fonte de consulta
        ttk.Label(topo, text="fonte", style="Fraco.TLabel").grid(
            row=0, column=4, padx=(10, 4), sticky="e"
        )
        self.cmb_fonte = ttk.Combobox(
            topo,
            values=MODOS_FONTE,
            width=8,
            state="readonly",
            textvariable=self.modo_fonte,
        )
        self.cmb_fonte.grid(row=0, column=5, sticky="w")
        # <<< fonte de consulta

        escolha = ttk.LabelFrame(self, text=" O que verificar ", padding=(6, 3))
        escolha.pack(fill="x", padx=6, pady=(6, 2))
        for papel in PAPEIS:
            ttk.Checkbutton(
                escolha,
                text=papel,
                variable=self.marcados[papel],
                command=self._contar,
            ).pack(side="left", padx=(0, 8))
        ttk.Button(
            escolha, text="todos", width=5, command=lambda: self._marcar_todos(True)
        ).pack(side="left", padx=(3, 2))
        ttk.Button(
            escolha, text="limpar", width=6, command=lambda: self._marcar_todos(False)
        ).pack(side="left")
        ttk.Checkbutton(escolha, text="Simples", variable=self.consultar_simples).pack(
            side="left", padx=(8, 0)
        )
        self.lbl_escopo = ttk.Label(escolha, text="", style="Fraco.TLabel")
        self.lbl_escopo.pack(side="right")

        # linha de desempenho
        desempenho = ttk.Frame(self, padding=(6, 2, 6, 0))
        desempenho.pack(fill="x")
        ttk.Checkbutton(
            desempenho,
            text="ignorar cache",
            variable=self.ignorar_cache,
        ).pack(side="left")
        ttk.Label(
            desempenho,
            text="(vai ao CCC; nao afeta o Simples)",
            style="Fraco.TLabel",
        ).pack(side="left", padx=(4, 0))
        ttk.Label(desempenho, text="conferencia", style="Fraco.TLabel").pack(
            side="left", padx=(14, 4)
        )
        self.cmb_conferencia = ttk.Combobox(
            desempenho,
            values=("todos", "minima", "nenhuma"),
            width=8,
            state="readonly",
            textvariable=self.conferencia,
        )
        self.cmb_conferencia.pack(side="left")
        ttk.Label(
            desempenho,
            text="todos = confere cada campo 2x   |   minima = so CNPJ e I.E.",
            style="Fraco.TLabel",
        ).pack(side="left", padx=(10, 0))

        self.lbl_pendente = ttk.Label(
            self,
            text="",
            padding=(6, 3, 6, 3),
            wraplength=870,
            font=("Segoe UI", FONTE + 1, "bold"),
            foreground=COR["corrigir"],
        )
        self.lbl_pendente.pack(fill="x")

        self.lbl_info = ttk.Label(
            self,
            text="Clique em 'Ler e verificar'.  F5 repete, Ctrl+Shift+C copia tudo.",
            padding=(6, 0, 6, 3),
            style="Fraco.TLabel",
        )
        self.lbl_info.pack(fill="x")

        meio = ttk.Frame(self, padding=(6, 0, 6, 0))
        meio.pack(fill="both", expand=True)
        colunas = ("papel", "doc", "uf", "ie_tela", "ie_certa", "simples", "situacao")
        titulos = (
            "PAPEL",
            "DOCUMENTO",
            "UF",
            "IE TELA",
            "IE CERTA",
            "SIMPLES",
            "SITUACAO",
        )
        larguras = (74, 120, 28, 94, 94, 56, 310)
        self.tabela = ttk.Treeview(meio, columns=colunas, show="headings", height=6)
        for col, titulo, largura in zip(colunas, titulos, larguras):
            self.tabela.heading(col, text=titulo)
            self.tabela.column(
                col,
                width=largura,
                minwidth=24,
                anchor="w" if col == "situacao" else "center",
            )
        self.tabela.pack(side="left", fill="both", expand=True)
        barra = ttk.Scrollbar(meio, orient="vertical", command=self.tabela.yview)
        barra.pack(side="right", fill="y")
        self.tabela.configure(yscrollcommand=barra.set)
        for tag, cor in COR.items():
            self.tabela.tag_configure(tag, foreground=cor)
        self.tabela.tag_configure("par", background=tema.LINHA_PAR)
        self.tabela.tag_configure("impar", background=tema.LINHA_IMPAR)
        self.tabela.bind("<Double-1>", lambda e: self.copiar_ie())
        self.tabela.bind("<Control-c>", lambda e: self.copiar_ie())

        baixo = ttk.Frame(self, padding=(6, 4, 6, 4))
        baixo.pack(fill="both")
        self.log = tk.Text(
            baixo,
            height=ALTURA_LOG,
            wrap="word",
            font=("Consolas", FONTE_MONO),
            background=tema.BRANCO,
            foreground=tema.TEXTO,
            insertbackground=tema.TEXTO,
            borderwidth=1,
            relief="solid",
            padx=6,
            pady=4,
        )
        self.log.pack(side="left", fill="both", expand=True)
        barra_log = ttk.Scrollbar(baixo, orient="vertical", command=self.log.yview)
        barra_log.pack(side="right", fill="y")
        self.log.configure(yscrollcommand=barra_log.set)

        rodape = ttk.Frame(self, style="Rodape.TFrame")
        rodape.pack(fill="x", side="bottom")
        self.status = ttk.Label(
            rodape, text="pronto", style="Status.TLabel", anchor="w"
        )
        self.status.pack(side="left", fill="x", expand=True)
        ttk.Label(rodape, text=tema.AUTORA, style="Assinatura.TLabel", anchor="e").pack(
            side="right"
        )

        # atalhos
        self.bind_all("<F5>", lambda e: self.verificar())
        self.bind_all("<Control-Shift-C>", lambda e: self.copiar_todas())
        self.bind_all("<Control-Shift-c>", lambda e: self.copiar_todas())

        self._contar()

    # ------------------------------------------------ thread e fila ----
    def registrar(self, texto):
        carimbo = time.strftime("%H:%M:%S")
        self.fila.put(("log", "%s  %s" % (carimbo, texto), None))

    def _travar(self, travar):
        estado = "disabled" if travar else "normal"
        for b in self.botoes.values():
            b.configure(state=estado)

    def _rodar(self, rotulo, funcao, ao_terminar=None):
        if self.ocupado:
            return
        self.ocupado = True
        self._travar(True)
        self.informar("%s..." % rotulo)

        def alvo():
            inicio = time.perf_counter()
            try:
                resultado = funcao()
                self.fila.put(
                    ("ok", (resultado, ao_terminar, time.perf_counter() - inicio), None)
                )
            except Exception:
                self.fila.put(("erro", traceback.format_exc(), None))

        threading.Thread(target=alvo, daemon=True).start()

    def _drenar(self):
        try:
            while True:
                tipo, dado, _ = self.fila.get_nowait()
                if tipo == "log":
                    self.log.insert("end", str(dado).rstrip() + "\n")
                    self.log.see("end")
                    continue
                self.ocupado = False
                self._travar(False)
                if tipo == "erro":
                    self.log.insert("end", str(dado).strip() + "\n")
                    self.log.see("end")
                    self.informar("falhou - veja o log")
                    messagebox.showerror("Falhou", "Veja o log abaixo.")
                else:
                    resultado, ao_terminar, gasto = dado
                    if ao_terminar:
                        try:
                            ao_terminar(resultado, gasto)
                        except Exception:
                            self.log.insert("end", traceback.format_exc() + "\n")
                            self.informar("erro ao atualizar a tela")
        except queue.Empty:
            pass
        self.after(120, self._drenar)

    def informar(self, texto):
        self.status.configure(text=texto)

    def _fechar(self):
        self.ocupado = True
        for sin in self._sintegra.values():
            try:
                sin.descarregar()
            except Exception:
                pass
        self.destroy()

    def _copiar(self, texto):
        """Publica no clipboard sem processar eventos de entrada.

        update() esvazia a fila inteira de eventos e pode reentrar no _drenar,
        que roda por after. update_idletasks() so despacha o desenho, que e o
        que garante que o Windows recebeu o clipboard.
        """
        self.clipboard_clear()
        self.clipboard_append(texto)
        self.update_idletasks()

    # ------------------------------------------------------ aquecimento --
    def _obter_leitor(self, conferencia=None):
        from leitor import Leitor

        if self.leitor is None:
            self.leitor = Leitor(conferencia=conferencia or "todos")
        return self.leitor

    def _obter_sintegra(self, modo, renovar=False):
        """Uma instancia por (fonte, ignorar_cache), reaproveitada entre cliques.

        A chave inclui a caixa "ignorar cache" porque fonte_cache nasce com
        forcar fixo: sem isso, marcar a caixa depois do primeiro clique nao
        teria efeito nenhum, e desmarcar tambem nao.
        """
        ignorar = bool(self.ignorar_cache.get())
        chave = (modo, ignorar)
        if renovar:
            self._sintegra.pop(chave, None)
        if chave not in self._sintegra:
            fonte = abrir_fonte(modo=modo, avisar=self.registrar, forcar=ignorar)
            self._sintegra[chave] = Sintegra(fonte, avisar=self.registrar)
        sin = self._sintegra[chave]
        sin.usar_cache = not ignorar
        return sin

    def _aquecer(self):
        """Conecta em segundo plano. Silencioso: se falhar, o erro real
        aparece no primeiro clique."""

        def alvo():
            try:
                leitor = self._obter_leitor()
                leitor.conectar(avisar=self.registrar)
                self.registrar(
                    "aquecido: %r  |  %d de %d auto_id"
                    % (
                        leitor.janela.window_text() or "(sem titulo)",
                        leitor.acertos_do_mapa,
                        len(leitor._todos_auto_ids()),
                    )
                )
            except Exception:
                pass

        threading.Thread(target=alvo, daemon=True).start()

    # ------------------------------------------------------ selecao ----
    def _marcar_todos(self, valor):
        for papel in PAPEIS:
            self.marcados[papel].set(valor)
        self._contar()

    def _selecionados(self):
        return [p for p in PAPEIS if self.marcados[p].get()]

    def _contar(self):
        escolhidos = self._selecionados()
        if not escolhidos:
            self.lbl_escopo.configure(text="nenhum: todos", foreground=COR["corrigir"])
            return
        if len(escolhidos) == len(PAPEIS):
            self.lbl_escopo.configure(text="os 5", foreground=tema.TEXTO_FRACO)
            return
        self.lbl_escopo.configure(
            text="%d: %s" % (len(escolhidos), ", ".join(escolhidos)),
            foreground=COR["ok"],
        )

    # ---------------------------------------------------------- acoes --
    def _idade_texto(self, consulta):
        """Idade do dado desta Consulta, em texto curto. '' quando nao da."""
        if consulta is None or not consulta.consultado_em:
            return ""
        try:
            dias = (
                datetime.now() - datetime.fromisoformat(consulta.consultado_em)
            ).days
        except Exception:
            return ""
        if dias <= 0:
            return "hoje"
        return "%dd" % dias

    def _consultar_simples(self, plano):
        """CNPJ repetido consultado uma vez; em paralelo quando liberado."""
        from simples import consultar_simples

        alvos = {}
        for item in plano:
            b = item["bloco"]
            if tipo_documento(b.cnpj) != "cnpj":
                continue
            alvos.setdefault(b.cnpj, []).append(b.papel)
        if not alvos:
            return {}

        resultado = {}

        def guardar(cnpj, resposta):
            for papel in alvos[cnpj]:
                resultado[papel] = resposta

        if len(alvos) == 1 or PARALELO_SIMPLES <= 1:
            for cnpj in alvos:
                try:
                    guardar(cnpj, consultar_simples(cnpj, avisar=self.registrar))
                except Exception as exc:
                    self.registrar("simples falhou em %s: %s" % (cnpj, exc))
            return resultado

        from concurrent.futures import ThreadPoolExecutor, as_completed

        with ThreadPoolExecutor(max_workers=min(PARALELO_SIMPLES, len(alvos))) as pool:
            futuros = {
                pool.submit(consultar_simples, cnpj, avisar=self.registrar): cnpj
                for cnpj in alvos
            }
            for futuro in as_completed(futuros):
                cnpj = futuros[futuro]
                try:
                    guardar(cnpj, futuro.result())
                except Exception as exc:
                    self.registrar("simples falhou em %s: %s" % (cnpj, exc))
        return resultado

    def verificar(self):
        escolhidos = self._selecionados() or list(PAPEIS)
        com_simples = self.consultar_simples.get()
        modo_fonte = self.modo_fonte.get()
        conferencia = self.conferencia.get()
        usar_cache = not self.ignorar_cache.get()
        self.registrar(
            "=== lendo: %s%s ===  |  fonte: %s  |  conferencia: %s%s"
            % (
                ", ".join(escolhidos),
                "  |  Simples" if com_simples else "",
                modo_fonte,
                conferencia,
                "" if usar_cache else "  |  ignorando cache",
            )
        )
        self.registrar(
            "paralelo: ccc=%d, simples=%d   (1 = serie, o modo seguro)"
            % (PARALELO_CCC, PARALELO_SIMPLES)
        )

        def trabalho():
            tempos = {}
            relogio = [time.perf_counter()]

            def marco(nome):
                agora = time.perf_counter()
                tempos[nome] = agora - relogio[0]
                relogio[0] = agora

            if com_simples:
                try:
                    from simples import estado_cache as estado_simples

                    sim = estado_simples()
                    self.registrar(
                        "cache Simples: %d registro(s), %d optante(s)"
                        % (sim["total"], sim["optantes"])
                    )
                except Exception:
                    pass

            leitor = self._obter_leitor(conferencia)
            leitor.conectar(avisar=self.registrar)
            self.registrar(
                "janela: %r  |  %d de %d auto_id na tela"
                % (
                    leitor.janela.window_text() or "(sem titulo)",
                    leitor.acertos_do_mapa,
                    len(leitor._todos_auto_ids()),
                )
            )
            marco("conectar")

            retrato = leitor.ler_blocos(
                papeis=escolhidos, avisar=self.registrar, conferencia=conferencia
            )
            marco("ler")

            blocos = []
            for papel in escolhidos:
                d = retrato.get(papel, {})
                blocos.append(
                    Bloco(
                        papel=papel,
                        cnpj=d.get("cnpj", ""),
                        ie=d.get("ie", ""),
                        uf=d.get("uf", ""),
                    )
                )

            sin = self._obter_sintegra(modo_fonte)
            sin.zerar_contadores()
            plano = plano_de(blocos, sin, paralelo=PARALELO_CCC)
            sin.descarregar()
            marco("ccc")

            sem_resposta = [
                i["bloco"].papel
                for i in plano
                if i["consulta"] is not None and not i["consulta"].respondida
            ]
            if sem_resposta:
                try:
                    from fonte_cache import alcancavel

                    ok, motivo = alcancavel()
                    self.registrar(
                        "VPN/CCC: %s"
                        % ("alcancavel" if ok else "NAO ALCANCAVEL - " + motivo)
                    )
                except Exception:
                    pass
            marco("vpn")

            simples_de = {}
            if com_simples:
                simples_de = self._consultar_simples(plano)
            marco("simples")

            est = leitor.estatisticas()
            cache = sin.estatisticas()
            self.registrar(
                "tempos: conectar %.2fs | ler %.2fs | ccc %.2fs | "
                "vpn %.2fs | simples %.2fs   (%d leituras, %d ausente(s))"
                % (
                    tempos.get("conectar", 0.0),
                    tempos.get("ler", 0.0),
                    tempos.get("ccc", 0.0),
                    tempos.get("vpn", 0.0),
                    tempos.get("simples", 0.0),
                    est["leituras"],
                    est["ausentes"],
                )
            )
            self.registrar(
                "consulta CCC: %d do cache local, %d do cache da fonte, "
                "%d na rede   |   cache: %d registro(s), validade %d dias%s"
                % (
                    cache["do_cache"],
                    cache["da_fonte"],
                    cache["rede"],
                    cache["total"],
                    cache["validade_dias"],
                    ""
                    if cache["mais_antigo"] is None
                    else ", mais antigo %dd" % cache["mais_antigo"],
                )
            )
            return plano, est["leituras"], simples_de

        self._rodar("Ler e verificar", trabalho, self._pos_verificar)

    def _pos_verificar(self, dados, gasto=0.0):
        plano, leituras, simples_de = dados
        self.plano = plano
        self.simples_de = simples_de
        self.corretas = {}
        self.duvidosos = []
        self.copiado_auto = ""
        self.copiado_lote = False
        self._limpar_tabela()
        contagem = {"ok": 0, "conferir": 0, "corrigir": 0, "bloqueado": 0}
        optantes, sem_simples = [], []

        for indice, item in enumerate(plano):
            b, c = item["bloco"], item["consulta"]
            tipo = tipo_documento(b.cnpj)
            etiqueta = documento_formatado(b.cnpj) if b.cnpj else "-"
            if tipo == "cpf":
                etiqueta += " CPF"
            certa = "-"
            curto = ""
            idade = self._idade_texto(c)

            if item["impedimento"]:
                situacao = "BLOQUEADO: " + item["impedimento"]
                curto = "BLOQUEADO"
                tag = "bloqueado"
            elif item["divergencias"]:
                _, _, certa, motivo = item["divergencias"][0]
                duvida = ie_digito.aviso(certa, b.uf)
                if duvida:
                    situacao = "CORRIGIR para %s   (%s)   ATENCAO: %s" % (
                        certa,
                        motivo,
                        duvida,
                    )
                    curto = "CORRIGIR (DIGITO?)"
                else:
                    situacao = "CORRIGIR para %s   (%s)" % (certa, motivo)
                    curto = "CORRIGIR"
                tag = "corrigir"
                self.corretas[str(indice)] = certa
            elif tipo == "cpf":
                situacao = "pessoa fisica, nada a corrigir"
                curto = "CPF, nada a fazer"
                tag = "ok"
            elif c is None:
                # bloco sem CNPJ: nao houve consulta, entao "sem resposta"
                # sugere falha de rede onde o documento esta incompleto
                situacao = "SEM CONSULTA: sem CNPJ no documento"
                curto = "SEM CNPJ"
                tag = "bloqueado"
            elif not c.respondida:
                situacao = "SEM CONSULTA: %s" % (c.motivo or "VPN ligada?")
                curto = "SEM CONSULTA"
                tag = "bloqueado"
            else:
                certa = c.ie or (
                    "ISENTO" if c.status == "nao_cadastrado_na_uf" else "-"
                )
                duvida = ie_digito.aviso(b.ie, b.uf)
                if duvida:
                    situacao = "OK no CCC, mas o digito nao fecha: %s" % duvida
                    curto = "CONFERIR DIGITO"
                    tag = "conferir"
                    self.duvidosos.append(b.papel)
                else:
                    situacao = "OK"
                    curto = "OK"
                    tag = "ok"
                if idade and idade != "hoje":
                    situacao += "   (cache de %s)" % idade

            contagem[tag] += 1

            simples = simples_de.get(b.papel)
            rotulo_simples = (
                simples.rotulo if simples else ("-" if not simples_de else "?")
            )
            if simples is not None:
                if simples.status == "optante":
                    optantes.append(b.papel)
                elif not simples.respondida:
                    sem_simples.append(b.papel)

            self.tabela.insert(
                "",
                "end",
                iid=str(indice),
                values=(
                    b.papel,
                    etiqueta,
                    b.uf or "-",
                    b.ie or "-",
                    certa,
                    rotulo_simples,
                    curto,
                ),
                tags=(tag, "par" if indice % 2 == 0 else "impar"),
            )
            self.registrar(
                "  %-13s %-20s %-4s tela=%-14s certo=%-14s "
                "simples=%-9s %s"
                % (
                    b.papel,
                    etiqueta,
                    b.uf or "-",
                    b.ie or "-",
                    certa,
                    rotulo_simples,
                    situacao[:44],
                )
            )
            if simples is not None and simples.detalhe:
                self.registrar("                simples: %s" % simples.detalhe)

        info = (
            "%d ok   |   %d conferir   |   %d corrigir   |   %d bloqueado   |   "
            "%d leituras   |   %.1fs"
            % (
                contagem["ok"],
                contagem["conferir"],
                contagem["corrigir"],
                contagem["bloqueado"],
                leituras,
                gasto,
            )
        )
        if simples_de:
            info += "   |   Simples: %d optante" % len(optantes)
            if sem_simples:
                info += ", %d sem resposta" % len(sem_simples)
        self.lbl_info.configure(text=info)

        # copiar primeiro, rotular depois: o rotulo descreve o clipboard
        self._copiar_automatico()
        self._atualizar_destaque()
        self.informar(
            "%d correcao(oes) pendente(s) em %.1fs" % (contagem["corrigir"], gasto)
        )
        if sem_simples:
            self.registrar("\nSimples sem resposta: %s" % ", ".join(sem_simples))
            self.registrar("Rode: python simples.py --bruto <CNPJ>")

    def _copiar_automatico(self):
        """Uma unica pendencia: copia sozinho, sem clique e sem popup."""
        if not self.corretas:
            return
        iid = sorted(self.corretas, key=int)[0]
        valor = self.corretas[iid]
        papel = self.plano[int(iid)]["bloco"].papel
        self._copiar(valor)
        self.copiado_auto = iid
        self.copiado_lote = False
        self.registrar(
            "\nCOPIADO: %s -> %s   (cole na pagina e salve)" % (papel, valor)
        )

    def _atualizar_destaque(self):
        """O rotulo descreve o clipboard, nao a lista de pendencias."""
        if not self.corretas:
            if self.duvidosos:
                self.lbl_pendente.configure(
                    text="Sem I.E. a corrigir.  Conferir o digito de: %s"
                    % ", ".join(self.duvidosos),
                    foreground=COR["corrigir"],
                )
                return
            self.lbl_pendente.configure(
                text="Nada a corrigir nos papeis verificados.", foreground=COR["ok"]
            )
            return
        total = len(self.corretas)
        partes = []
        for iid, valor in sorted(self.corretas.items(), key=lambda t: int(t[0])):
            b = self.plano[int(iid)]["bloco"]
            partes.append("%s -> %s" % (b.papel, valor))
        lista = "   |   ".join(partes)
        if self.copiado_lote:
            texto = "%d I.E. copiadas como tabela   (nao cole no Cadastro)" % total
        elif self.copiado_auto and self.copiado_auto in self.corretas:
            b = self.plano[int(self.copiado_auto)]["bloco"]
            valor = self.corretas[self.copiado_auto]
            texto = "COPIADO: %s -> %s" % (b.papel, valor)
            if total > 1:
                texto += "     (1 de %d - clique em outra linha para copiar)" % total
            else:
                texto += "     cole na pagina e salve"
        elif total == 1:
            texto = "1 correcao pendente:  %s" % lista
        else:
            texto = "%d correcoes, nenhuma copiada ainda:  %s" % (total, lista)
        self.lbl_pendente.configure(text=texto, foreground=COR["corrigir"])

    def _limpar_tabela(self):
        for linha in self.tabela.get_children():
            self.tabela.delete(linha)

    def _selecionado(self):
        selecao = self.tabela.selection()
        return selecao[0] if selecao else None

    def copiar_ie(self):
        iid = self._selecionado() or self.copiado_auto
        if not iid:
            if len(self.corretas) == 1:
                iid = next(iter(self.corretas))
            else:
                messagebox.showinfo("Selecione", "Clique na linha que quer copiar.")
                return
        valor = self.corretas.get(iid)
        if not valor:
            item = self.plano[int(iid)]
            if item["impedimento"]:
                messagebox.showwarning("Bloqueado", item["impedimento"])
            else:
                messagebox.showinfo(
                    "Nada a copiar",
                    "O bloco %s nao tem I.E. a corrigir." % item["bloco"].papel,
                )
            return
        papel = self.plano[int(iid)]["bloco"].papel
        self._copiar(valor)
        self.copiado_auto = iid
        self.copiado_lote = False
        self.informar("copiado de %s: %s" % (papel, valor))
        self._atualizar_destaque()

    def copiar_todas(self):
        if not self.corretas:
            messagebox.showinfo("Sem pendencias", "Nenhuma I.E. a corrigir.")
            return
        linhas = []
        for iid, valor in sorted(self.corretas.items(), key=lambda t: int(t[0])):
            b = self.plano[int(iid)]["bloco"]
            linhas.append(
                "%-13s %-22s %-4s %s"
                % (b.papel, documento_formatado(b.cnpj) or "-", b.uf or "-", valor)
            )
        texto = "\n".join(linhas)
        self._copiar(texto)
        self.copiado_lote = True
        self.informar("%d I.E. copiada(s)" % len(linhas))
        self._atualizar_destaque()


if __name__ == "__main__":
    Painel().mainloop()
