"""Verificador de I.E. em CT-e, com consulta do Simples Nacional.

Le a tela, consulta o CCC e informa a I.E. correta.
A referencia e o cadastro da SEFAZ, nunca o que a tela mostra.

VELOCIDADE

    1. CCC e Simples em PARALELO. O Simples depende so do CNPJ lido da
       tela, nao do resultado do CCC. Em serie o total era a soma dos dois;
       agora e o maior dos dois. Num run de 5 CNPJs sem cache a economia
       fica perto de 7s.

    2. Sonda de rede com timeout curto (SONDA_TIMEOUT). Ela so responde
       "a VPN esta ligada?" e nao vale segurar o fim do run por isso.

    3. Log em lote. Antes cada linha ia para o Text com um see() proprio, e
       um run de 5 blocos custava ~20 redesenho. Agora acumula e insere uma
       vez por ciclo do drenar.

    4. Medidor de etapa. O log fecha com o total medido e o nome do
       gargalo, para a proxima duvida sobre lentidao ser respondida com
       numero, nao com impressao. O total e MEDIDO, nao somado: ccc e
       simples rodam ao mesmo tempo, e somar os marcos contaria o mesmo
       intervalo duas vezes.

    O que NAO foi feito, e por que:
      * PARALELO_SIMPLES continua 1: simples.py impoe INTERVALO_MINIMO
        global entre chamadas, entao paralelizar nao encurta a espera -
        so troca espera por risco de bloqueio.
      * PARALELO_CCC continua 1: a pausa de 1.5s e por requisicao, nao por
        thread, e concorrencia no CCC pode trocar resposta entre CNPJ.

IGNORAR CACHE

  O checkbox precisa desligar AS DUAS camadas. Antes ele so desligava a de
  30 dias do sintegra.py, e a de 7 dias do fonte_cache.py continuava
  respondendo - o log mostrava "cache da fonte" com "ignorando cache"
  aceso, e medir tempo nesse estado nao dizia nada sobre a rede.

TIPO ATIVIDADE

  O campo Tipo Atividade fica na Cadastro Pessoa, janela separada, um
  registro por vez. O painel NAO le aquela tela e NAO escreve nela: o
  projeto inteiro e leitor puro. O que ele faz e dizer QUAL dos sete itens
  corresponde ao CNPJ lido do CT-e, na coluna TIPO ATIV. e na linha de
  detalhe. Nao custa requisicao nova: o CNAE vem do mesmo JSON do Simples.

I.E. SUSPEITA: NAO COPIAR

  Quando a fonte devolve um candidato a correcao, a I.E. passa por duas
  conferencias: a conta do digito verificador (so nas UFs com regra) e o
  comprimento esperado. Achado um problema, o valor NAO entra na fila de
  copia - copiar numero nunca conferido e pior que nao copiar nada.

NAO escreve nada. NAO clica em 'Editar Dados'. NAO salva.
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
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from tkinter import messagebox, ttk

import ie_digito
import tema
import tipo_atividade
from corretor import (
    Bloco,
    documento_formatado,
    plano_de,
    so_digitos,
    tipo_documento,
)
from fonte_automatica import MODOS as MODOS_FONTE
from fonte_automatica import abrir_fonte
from sintegra import Sintegra

try:
    import formatos_ie
except Exception:  # ausente: cai no ie_digito, que cobre so SP
    formatos_ie = None

PAPEIS = ("remetente", "destinatario", "tomador", "expedidor", "recebedor")

COR = {
    "corrigir": "#A86000",
    "conferir": "#8A6D00",
    "bloqueado": "#B3261E",
    "ok": "#1E7A46",
}

# cor de cada chip. O "conferir" e um amarelo escuro para nao se confundir
# com o laranja do "corrigir": sao situacoes diferentes e o operador precisa
# distinguir de relance.
CORES_CHIP = {
    "ok": COR["ok"],
    "conferir": COR["conferir"],
    "corrigir": COR["corrigir"],
    "bloqueado": COR["bloqueado"],
}
COR_CHIP_ZERO = "#9A9A9A"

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

# Timeout da sonda de rede. Ela responde "a VPN esta ligada?", e um valor
# alto segura o fim do run por um dado que nao muda a decisao do operador.
SONDA_TIMEOUT = 3

# Intervalo do drenar da fila. 120ms e o suficiente para o log parecer
# instantaneo sem redesenhar demais.
DRENAR_MS = 120

# --- tamanho da interface: mexa so aqui ---
FONTE = 8
FONTE_MONO = 8
ALTURA_LINHA = 17
ALTURA_LOG = 6
JANELA = "960x580"
MINIMO = (900, 540)

# UFs em que o app sabe conferir o digito. Espelha formatos_ie + ie_digito.
# Se formatos_ie ganhar UF nova, acrescente aqui: sem isso a UF continua
# tratada como "nao conferivel" - seguro, mas esconde uma conferencia que
# ja existe.
UFS_COM_REGRA_DIGITO = frozenset(("CE", "DF", "ES", "MG", "MT", "PE", "SP"))

# Comprimento da I.E. por UF, so das confirmadas.
#
# A reconstrucao do zero a esquerda vive no sintegra.Consulta.__post_init__,
# que cobre os tres caminhos (resposta ao vivo, cache de 7 dias e cache de
# 30 dias). Aqui a tabela serve so para avisar quando o valor AINDA nao
# fecha - caso em que a diferenca passa do teto de zeros e nao e zero
# perdido. Deixe vazio ate confirmar uma UF numa consulta real.
TAMANHO_IE = {}


def _aviso_de_digito(uf, ie):
    """Aviso do digito verificador da I.E., quando ha regra para a UF.

    Usa formatos_ie onde ele tem regra, e cai no ie_digito onde ele tem. Os
    dois juntos cobrem mais UF do que qualquer um sozinho:
        ES  -> formatos_ie (a conta usa a forma completada, que e a que a
               SEFAZ valida pela regra G188 do MOC CT-e 3.00)
        SP  -> ie_digito   (formatos_ie nao implementa a regra paulista)
        resto -> silencio  (nenhum dos dois confere; ausencia de aviso
                 significa "nao sei", nunca "esta certo")

    O fallback e pelo tem_regra_de_digito, e nao por "tentar e ver se volta
    vazio": sem isso, SP perderia a conferencia em silencio, porque
    formatos_ie.conferir_digito responde vazio para UF que ele nao cobre.

    Valor nao numerico (ISENTO, NAO CONTRIBUINTE, vazio, prefixo P de
    produtor rural) nunca e conferido: nao ha digito a calcular, e acusar
    erro ali seria alarme falso.
    """
    texto_ie = (ie or "").strip()
    if not texto_ie or not texto_ie.isdigit():
        return ""
    if formatos_ie is not None:
        try:
            if formatos_ie.tem_regra_de_digito(uf):
                return formatos_ie.conferir_digito(uf, texto_ie)
        except Exception:
            pass
    try:
        return ie_digito.aviso(texto_ie, uf)
    except Exception:
        return ""


def _uf_conferivel(uf):
    """A UF tem regra de digito no app?"""
    return (uf or "").strip().upper() in UFS_COM_REGRA_DIGITO


def _aviso_tamanho(uf, ie):
    """Comprimento fora do padrao da UF. '' quando nao ha padrao conhecido."""
    texto = (ie or "").strip()
    if not texto or not texto.isdigit():
        return ""
    sigla = (uf or "").strip().upper()
    esperado = TAMANHO_IE.get(sigla)
    if esperado and len(texto) != esperado:
        return "I.E. de %s tem %d digitos, nao %d" % (sigla, esperado, len(texto))
    return ""


def _reparos(uf, ie):
    """Todos os problemas conhecidos da I.E., numa frase. '' se nenhum."""
    return "; ".join(x for x in (_aviso_de_digito(uf, ie), _aviso_tamanho(uf, ie)) if x)


def _cnae_formatado(cnae):
    """4679699 -> '46.79-6/99'. Devolve o cru quando nao tem 7 digitos."""
    digitos = so_digitos(cnae)
    if len(digitos) != 7:
        return digitos or "-"
    return "%s.%s-%s/%s" % (digitos[:2], digitos[2:4], digitos[4], digitos[5:])


def _data_br(valor):
    """'2019-02-20' -> '20/02/2019'. Devolve o original quando nao casa."""
    texto = (valor or "").strip()
    if len(texto) == 10 and texto[4] == "-" and texto[7] == "-":
        return "%s/%s/%s" % (texto[8:], texto[5:7], texto[:4])
    return texto


def _curto_do_tipo(tipo):
    """Sigla para a coluna estreita. '?' quando nao ha recomendacao."""
    if tipo is None:
        return "?"
    curto = getattr(tipo_atividade, "rotulo_curto", None)
    if curto is not None:
        try:
            return curto(tipo)
        except Exception:
            pass
    try:
        return tipo_atividade.TIPOS.get(str(tipo), "?")[:10]
    except Exception:
        return "?"


def _escolher_tipo(cnae, consulta, tem_ie):
    """tipo_atividade.escolher com e sem o parametro tem_ie.

    O tem_ie existe na versao nova do modulo e cobre o caso em que o CCC nao
    responde mas a I.E. da tela prova contribuicao. Com a versao anterior a
    chamada de tres argumentos levantaria TypeError.
    """
    try:
        return tipo_atividade.escolher(cnae, consulta, tem_ie)
    except TypeError:
        return tipo_atividade.escolher(cnae, consulta)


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
        # sem tema.AUTORA na barra de titulo: o nome e assinatura, e fica
        # apenas no rodape. Numa maquina compartilhada, nome de pessoa no
        # titulo faz o app parecer de uso pessoal.
        self.title("Verificador de I.E. em CT-e")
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
        self.suspeitos_de = {}
        self.simples_de = {}
        self.atividade_de = {}
        self.copiado_auto = ""
        self.copiado_lote = False
        self._sintegra = {}
        self.marcados = {p: tk.BooleanVar(value=True) for p in PAPEIS}
        self.consultar_simples = tk.BooleanVar(value=True)
        self.modo_fonte = tk.StringVar(value="auto")
        self.ignorar_cache = tk.BooleanVar(value=False)
        self.conferencia = tk.StringVar(value="todos")
        self._montar()
        self.after(DRENAR_MS, self._drenar)
        self.after(600, self._aquecer)
        self.protocol("WM_DELETE_WINDOW", self._fechar)

    # -------------------------------------------------------- visual --
    def _ajustar_fontes(self):
        self.estilo = tema.aplicar(self, fonte=FONTE, altura_linha=ALTURA_LINHA)

    def _criar_chip(self, pai, chave):
        """Etiqueta colorida com a contagem de uma situacao.

        tk.Label e nao ttk.Label porque o ttk nao aceita cor de fundo direta
        com o tema em uso. Comeca vazia: _atualizar_chips preenche.
        """
        etiqueta = tk.Label(
            pai,
            text="",
            background=COR_CHIP_ZERO,
            foreground=tema.BRANCO,
            padx=9,
            pady=1,
            borderwidth=0,
            font=("Segoe UI", FONTE, "bold"),
        )
        etiqueta.pack(side="left", padx=(0, 5))
        return etiqueta

    def _atualizar_chips(self, contagem):
        """Pinta cada chip com a cor da situacao, ou cinza quando zerado.

        Cinza quando zero e o detalhe que faz a faixa funcionar: uma tela com
        "CORRIGIR 0" em cinza comunica "nada a fazer" sem que o operador
        precise ler o numero.
        """
        for chave in ("ok", "conferir", "corrigir", "bloqueado"):
            total = contagem.get(chave, 0)
            self.chip[chave].configure(
                text="%s %d" % (chave.upper(), total),
                background=CORES_CHIP[chave] if total else COR_CHIP_ZERO,
            )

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
            text="(consulta de novo e recarrega a fonte)",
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
            wraplength=930,
            font=("Segoe UI", FONTE + 1, "bold"),
            foreground=COR["corrigir"],
        )
        self.lbl_pendente.pack(fill="x")

        # faixa de chips: a contagem de cada situacao, na cor certa.
        # O resumo em texto divide a linha com ela, a direita.
        resumo = ttk.Frame(self, padding=(6, 1, 6, 3))
        resumo.pack(fill="x")
        self.chip = {}
        for chave in ("ok", "conferir", "corrigir", "bloqueado"):
            self.chip[chave] = self._criar_chip(resumo, chave)
        self.lbl_info = ttk.Label(
            resumo,
            text="Clique em 'Ler e verificar'.  F5 repete, Ctrl+Shift+C copia tudo.",
            style="Fraco.TLabel",
        )
        self.lbl_info.pack(side="left", padx=(8, 0))
        self._atualizar_chips({})

        meio = ttk.Frame(self, padding=(6, 0, 6, 0))
        meio.pack(fill="both", expand=True)
        colunas = (
            "papel",
            "doc",
            "uf",
            "ie_tela",
            "ie_certa",
            "simples",
            "situacao",
            "tipo",
        )
        titulos = (
            "PAPEL",
            "DOCUMENTO",
            "UF",
            "IE TELA",
            "IE CERTA",
            "SIMPLES",
            "SITUACAO",
            "TIPO ATIV.",
        )
        larguras = (74, 120, 28, 94, 94, 56, 150, 104)
        self.tabela = ttk.Treeview(meio, columns=colunas, show="headings", height=6)
        for col, titulo, largura in zip(colunas, titulos, larguras):
            self.tabela.heading(col, text=titulo)
            self.tabela.column(
                col,
                width=largura,
                minwidth=24,
                anchor="w" if col in ("situacao", "tipo") else "center",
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
        self.tabela.bind("<<TreeviewSelect>>", self._detalhar)

        # linha de detalhe: a atividade do CNPJ da linha selecionada.
        # Fica logo abaixo da tabela para o operador ler sem tirar o olho
        # da linha que esta conferindo.
        self.lbl_detalhe = tk.Label(
            self,
            text="Clique numa linha para ver a atividade economica do CNPJ.",
            anchor="w",
            justify="left",
            wraplength=930,
            background=tema.BRANCO,
            foreground=tema.TEXTO,
            padx=7,
            pady=3,
            borderwidth=1,
            relief="solid",
            font=("Segoe UI", FONTE, "bold"),
        )
        self.lbl_detalhe.pack(fill="x", padx=6, pady=(2, 0))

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
        """Consome a fila em lote.

        Antes cada linha de log ia para o Text com um see() proprio. Um run
        de 5 blocos enfileira ~20 linhas, e cada insert + see custa um
        redesenho. Acumular e inserir de uma vez corta esse custo sem mudar
        o que o operador ve.

        O insert e o see rodam depois do laco, e nao dentro dele: inserir
        durante o get_nowait forcaria um redesenho por linha mesmo assim.
        """
        linhas = []
        try:
            while True:
                tipo, dado, _ = self.fila.get_nowait()
                if tipo == "log":
                    linhas.append(str(dado).rstrip())
                    continue
                self.ocupado = False
                self._travar(False)
                if tipo == "erro":
                    linhas.append(str(dado).strip())
                    self.informar("falhou - veja o log")
                    messagebox.showerror("Falhou", "Veja o log abaixo.")
                else:
                    resultado, ao_terminar, gasto = dado
                    if ao_terminar:
                        try:
                            ao_terminar(resultado, gasto)
                        except Exception:
                            linhas.append(traceback.format_exc())
                            self.informar("erro ao atualizar a tela")
        except queue.Empty:
            pass

        if linhas:
            self.log.insert("end", "\n".join(linhas) + "\n")
            self.log.see("end")

        self.after(DRENAR_MS, self._drenar)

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
        """Uma instancia por fonte, reaproveitada entre cliques.

        Com "ignorar cache" marcado, renova a instancia E pede forcar=True a
        fonte. Sem isso o checkbox desligava apenas a camada de 30 dias do
        sintegra.py, e a de 7 dias do fonte_cache.py continuava respondendo -
        o log mostrava "cache da fonte" com "ignorando cache" aceso, e medir
        tempo nesse estado nao dizia nada sobre a rede.
        """
        forcar = bool(self.ignorar_cache.get())
        if renovar or forcar:
            self._sintegra.pop(modo, None)
        if modo not in self._sintegra:
            try:
                fonte = abrir_fonte(modo=modo, avisar=self.registrar, forcar=forcar)
            except TypeError:
                # fonte de assinatura antiga, sem o parametro forcar
                fonte = abrir_fonte(modo=modo, avisar=self.registrar)
                if forcar:
                    self.registrar(
                        "aviso: esta fonte nao aceita forcar; so a camada de "
                        "30 dias foi desligada"
                    )
            self._sintegra[modo] = Sintegra(fonte, avisar=self.registrar)
        sin = self._sintegra[modo]
        sin.usar_cache = not forcar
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

    def _consultar_simples(self, itens):
        """CNPJ repetido consultado uma vez.

        Aceita Bloco ou item de plano. O Simples depende so do CNPJ lido da
        tela, entao pode receber os blocos direto - e e isso que permite
        rodar em paralelo com o CCC.
        """
        from simples import consultar_simples

        alvos = {}
        for item in itens:
            b = item["bloco"] if isinstance(item, dict) else item
            if tipo_documento(b.cnpj) != "cnpj":
                continue
            alvos.setdefault(b.cnpj, []).append(b.papel)
        if not alvos:
            return {}

        resultado = {}

        def guardar(cnpj, resposta):
            for papel in alvos[cnpj]:
                resultado[papel] = resposta

        # PARALELO_SIMPLES = 1 de proposito: simples.py impoe
        # INTERVALO_MINIMO global entre chamadas, entao paralelizar aqui nao
        # encurta a espera - so trocaria espera por risco de bloqueio.
        for cnpj in alvos:
            try:
                guardar(cnpj, consultar_simples(cnpj, avisar=self.registrar))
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

        def trabalho():
            inicio_total = time.perf_counter()
            tempos = {}
            cronometro = {}
            relogio = [inicio_total]

            def marco(nome):
                agora = time.perf_counter()
                tempos[nome] = agora - relogio[0]
                relogio[0] = agora

            def medir(nome, funcao):
                """Executa a funcao sem argumento e cronometra.

                A assinatura e (nome, funcao) - dois argumentos, e o segundo
                ja e a chamada pronta. Passar a funcao e os argumentos soltos
                (medir, "x", fn, arg) levantava TypeError e derrubava o run
                inteiro antes de _pos_verificar.
                """
                inicio = time.perf_counter()
                try:
                    return funcao()
                finally:
                    cronometro[nome] = time.perf_counter() - inicio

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

            # --- CCC e Simples ao mesmo tempo ---------------------------
            # O Simples so depende do CNPJ lido da tela, nao do resultado do
            # CCC. Em serie o total era a soma dos dois; em paralelo passa a
            # ser o maior. Cada CNPJ sem cache custa ~1.5s em cada caminho,
            # entao num run de 5 a economia fica perto de 7s.
            #
            # Cada submit passa um lambda SEM argumento: medir(nome, funcao)
            # aceita exatamente dois parametros.
            simples_de = {}
            with ThreadPoolExecutor(max_workers=2) as pool:
                futuro_ccc = pool.submit(
                    medir, "ccc", lambda: plano_de(blocos, sin, paralelo=PARALELO_CCC)
                )
                futuro_simples = (
                    pool.submit(
                        medir, "simples", lambda: self._consultar_simples(blocos)
                    )
                    if com_simples
                    else None
                )
                try:
                    plano = futuro_ccc.result()
                finally:
                    # grava o cache do CCC mesmo se a consulta levantou
                    sin.descarregar()
                if futuro_simples is not None:
                    simples_de = futuro_simples.result()
            marco("consulta")

            sem_resposta = [
                i["bloco"].papel
                for i in plano
                if i["consulta"] is not None and not i["consulta"].respondida
            ]
            if sem_resposta:
                try:
                    from fonte_cache import alcancavel

                    ok, motivo = alcancavel(timeout=SONDA_TIMEOUT)
                    self.registrar(
                        "VPN/CCC: %s"
                        % ("alcancavel" if ok else "NAO ALCANCAVEL - " + motivo)
                    )
                except Exception:
                    pass
            marco("vpn")

            est = leitor.estatisticas()
            cache = sin.estatisticas()
            self.registrar(
                "consulta CCC: %d do cache, %d na rede   |   cache: %d registro(s), "
                "validade %d dias%s"
                % (
                    cache["do_cache"],
                    cache["rede"],
                    cache["total"],
                    cache["validade_dias"],
                    ""
                    if cache["mais_antigo"] is None
                    else ", mais antigo %dd" % cache["mais_antigo"],
                )
            )

            # --- medidor: onde o tempo foi -----------------------------
            # O total e medido, nao somado. ccc e simples rodam ao mesmo
            # tempo, entao somar os marcos contaria o mesmo intervalo duas
            # vezes e a porcentagem do gargalo sairia errada.
            total = time.perf_counter() - inicio_total
            etapas = [
                ("conectar", tempos.get("conectar", 0.0)),
                ("ler", tempos.get("ler", 0.0)),
                ("ccc", cronometro.get("ccc", 0.0)),
                ("simples", cronometro.get("simples", 0.0)),
                ("vpn", tempos.get("vpn", 0.0)),
            ]
            self.registrar(
                "=== total %.2fs ===  conectar %.2f | ler %.2f | ccc %.2f | "
                "simples %.2f | vpn %.2f"
                % (
                    total,
                    tempos.get("conectar", 0.0),
                    tempos.get("ler", 0.0),
                    cronometro.get("ccc", 0.0),
                    cronometro.get("simples", 0.0),
                    tempos.get("vpn", 0.0),
                )
            )
            gargalo, pior = max(etapas, key=lambda t: t[1])
            if total > 0 and pior > 0.05:
                self.registrar(
                    "gargalo: %s (%.2fs, %.0f%% do tempo)"
                    % (gargalo, pior, 100.0 * pior / total)
                )

            return plano, est["leituras"], simples_de

        self._rodar("Ler e verificar", trabalho, self._pos_verificar)

    def _pos_verificar(self, dados, gasto=0.0):
        plano, leituras, simples_de = dados
        self.plano = plano
        self.simples_de = simples_de
        self.corretas = {}
        self.duvidosos = []
        self.suspeitos_de = {}
        self.atividade_de = {}
        self.copiado_auto = ""
        self.copiado_lote = False
        self._limpar_tabela()

        contagem = {"ok": 0, "conferir": 0, "corrigir": 0, "bloqueado": 0}
        optantes, sem_simples = [], []
        tipo_a_decidir = 0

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
                reparos = _reparos(b.uf, certa)
                if reparos:
                    # candidato suspeito: nao entra na fila de copia.
                    # Copiar um numero que o app nao conferiu e pior do que
                    # nao copiar nada: I.E. errada no cadastro gera
                    # escrituracao divergente, o problema que o app resolve.
                    situacao = "NAO COPIAR: fonte diz %s, mas %s   (%s)" % (
                        certa,
                        reparos,
                        motivo,
                    )
                    curto = "CONFERIR I.E."
                    tag = "conferir"
                    self.suspeitos_de[str(indice)] = (certa, reparos)
                elif not _uf_conferivel(b.uf):
                    situacao = (
                        "CORRIGIR para %s   (%s)   digito NAO conferido: "
                        "%s sem regra no app" % (certa, motivo, b.uf or "?")
                    )
                    curto = "CORRIGIR (S/ DIGITO)"
                    tag = "corrigir"
                    self.corretas[str(indice)] = certa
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
                duvida = _aviso_de_digito(b.uf, b.ie)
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

            # --- atividade economica e Tipo Atividade -------------------
            simples = simples_de.get(b.papel)
            cnae = simples.cnae if simples is not None else ""
            cnae_desc = simples.cnae_descricao if simples is not None else ""
            situacao_cad = simples.situacao if simples is not None else ""
            abertura = simples.abertura if simples is not None else ""

            # A I.E. da propria tela prova contribuicao quando o CCC nao
            # responde: ninguem poe I.E. valida em documento por acaso.
            tem_ie_tela = bool(so_digitos(b.ie)) and not _aviso_de_digito(b.uf, b.ie)
            tipo_ok, nota_tipo = _escolher_tipo(cnae, c, tem_ie_tela)
            if nota_tipo:
                tipo_a_decidir += 1

            self.atividade_de[str(indice)] = {
                "papel": b.papel,
                "cnae": cnae,
                "cnae_descricao": cnae_desc,
                "situacao": situacao_cad,
                "abertura": abertura,
                "tipo_ok": tipo_ok,
                "nota": nota_tipo,
            }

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
                    _curto_do_tipo(tipo_ok),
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
            if cnae or nota_tipo:
                self.registrar(
                    "                atividade: %s %s"
                    % (_cnae_formatado(cnae), (cnae_desc or "(sem descricao)")[:56])
                )
                if tipo_ok:
                    self.registrar(
                        "                tipo atividade deve ser: %s"
                        % tipo_atividade.rotulo(tipo_ok)
                    )
                elif nota_tipo:
                    self.registrar("                tipo atividade: %s" % nota_tipo)

        # resumo e chips
        info = "%d leitura(s)   |   %.1fs" % (leituras, gasto)
        if simples_de:
            info += "   |   Simples: %d optante" % len(optantes)
            if sem_simples:
                info += ", %d sem resposta" % len(sem_simples)
        if tipo_a_decidir:
            info += "   |   tipo a decidir: %d" % tipo_a_decidir
        self.lbl_info.configure(text=info)
        self._atualizar_chips(contagem)

        # copiar primeiro, rotular depois: o rotulo descreve o clipboard
        self._copiar_automatico()
        self._atualizar_destaque()
        self._selecionar_inicial()

        self.informar(
            "%d correcao(oes) pendente(s) em %.1fs" % (contagem["corrigir"], gasto)
        )
        if sem_simples:
            self.registrar("\nSimples sem resposta: %s" % ", ".join(sem_simples))
            self.registrar("Rode: python simples.py --bruto <CNPJ>")

    # ------------------------------------------------- linha de detalhe --
    def _selecionar_inicial(self):
        """Deixa selecionada a linha mais informativa depois da leitura.

        Prioridade: bloco que precisa de correcao, depois bloco com atividade
        conhecida, depois o primeiro. Sem isso a linha de detalhe nasce
        vazia e o operador nao descobre que ela existe.
        """
        filhos = self.tabela.get_children()
        if not filhos:
            return
        alvo = None
        for iid in filhos:
            if iid in self.corretas:
                alvo = iid
                break
        if alvo is None:
            for iid in filhos:
                if (self.atividade_de.get(iid) or {}).get("cnae"):
                    alvo = iid
                    break
        if alvo is None:
            alvo = filhos[0]
        self.tabela.selection_set(alvo)
        self.tabela.focus(alvo)
        self._detalhar()

    def _detalhar(self, evento=None):
        """Atualiza a linha de detalhe com a atividade da linha selecionada."""
        iid = self._selecionado()
        if iid is None:
            self.lbl_detalhe.configure(
                text="Clique numa linha para ver a atividade economica do CNPJ.",
                foreground=tema.TEXTO_FRACO,
            )
            return

        dados = self.atividade_de.get(iid) or {}
        if not dados:
            self.lbl_detalhe.configure(
                text="Sem atividade para esta linha.",
                foreground=tema.TEXTO_FRACO,
            )
            return

        partes = [dados.get("papel", "").upper()]

        cnae = dados.get("cnae", "")
        if cnae:
            descricao = dados.get("cnae_descricao", "") or "(sem descricao)"
            partes.append("%s  %s" % (_cnae_formatado(cnae), descricao))
        else:
            partes.append("sem CNAE (marque Simples, ou rode simples.py --forcar)")

        situacao = dados.get("situacao", "")
        if situacao:
            desde = dados.get("abertura", "")
            partes.append(
                "%s%s" % (situacao, " desde " + _data_br(desde) if desde else "")
            )

        tipo_ok = dados.get("tipo_ok")
        nota = dados.get("nota", "")
        if tipo_ok:
            partes.append("TIPO ATIV. deve ser %s" % tipo_atividade.rotulo(tipo_ok))
            cor = COR["ok"]
        elif nota:
            partes.append("TIPO ATIV.: escolher a mao (%s)" % nota)
            cor = COR["corrigir"]
        else:
            cor = tema.TEXTO_FRACO

        self.lbl_detalhe.configure(text="   |   ".join(partes), foreground=cor)

    def _copiar_automatico(self):
        """Uma unica pendencia: copia sozinho, sem clique e sem popup.

        Junto com o valor vai a ressalva, quando existe. O operador descobre
        que o digito nao foi conferido no momento em que cola, e nao depois.
        """
        if not self.corretas:
            return
        iid = sorted(self.corretas, key=int)[0]
        valor = self.corretas[iid]
        b = self.plano[int(iid)]["bloco"]
        self._copiar(valor)
        self.copiado_auto = iid
        self.copiado_lote = False
        ressalva = ""
        reparos = _reparos(b.uf, valor)
        if reparos:
            ressalva = "   ATENCAO: %s" % reparos
        elif not _uf_conferivel(b.uf):
            ressalva = "   (digito NAO conferido: %s sem regra)" % (b.uf or "?")
        self.registrar(
            "\nCOPIADO: %s -> %s%s   (cole na pagina e salve)"
            % (b.papel, valor, ressalva)
        )

    def _atualizar_destaque(self):
        """O rotulo descreve o clipboard, nao a lista de pendencias."""
        if not self.corretas:
            if self.suspeitos_de:
                partes = []
                for iid, (certa, reparos) in sorted(
                    self.suspeitos_de.items(), key=lambda t: int(t[0])
                ):
                    papel = self.plano[int(iid)]["bloco"].papel
                    partes.append("%s diz %s: %s" % (papel, certa, reparos))
                self.lbl_pendente.configure(
                    text="NAO COPIADO: %s" % "   |   ".join(partes),
                    foreground=COR["bloqueado"],
                )
                return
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
        self.atividade_de = {}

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
            if iid in self.suspeitos_de:
                certa, reparos = self.suspeitos_de[iid]
                messagebox.showwarning(
                    "Nao copiado",
                    "A fonte devolveu %s, mas %s.\n\n"
                    "O valor NAO foi copiado de proposito. Confira a I.E. no "
                    "cadastro de contribuintes da SEFAZ antes de gravar."
                    % (certa, reparos),
                )
                return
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
