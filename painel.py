"""Verificador de I.E. em CT-e, com consulta do Simples Nacional.

Le a tela, consulta o CCC e informa a I.E. correta.
A referencia e o cadastro da SEFAZ, nunca o que a tela mostra.

Rapidez:
  * marque so os papeis que quer verificar antes de ler
  * uma unica divergencia ja vai copiada para a area de transferencia
  * a VPN so e sondada quando alguma consulta falha
  * a conexao e aquecida ao abrir, em segundo plano
  * o Simples tem cache proprio: repetir a consulta e instantaneo

NAO escreve nada. NAO clica em 'Editar Dados'. NAO salva.

Interface compacta: as constantes abaixo controlam o tamanho de tudo.
Para checar a VPN sem abrir o app: python fonte_cache.py --status
"""

import queue
import threading
import time
import tkinter as tk
import traceback
from tkinter import font as tkfont
from tkinter import messagebox, ttk

from corretor import Bloco, documento_formatado, plano_de, tipo_documento
from sintegra import Sintegra

PAPEIS = ("remetente", "destinatario", "tomador", "expedidor", "recebedor")
COR = {"corrigir": "#a15c00", "bloqueado": "#b00020", "ok": "#0b6b2f"}

# --- tamanho da interface: mexa so aqui ---
FONTE = 8
FONTE_MONO = 8
ALTURA_LINHA = 16
ALTURA_LOG = 4
JANELA = "820x470"
MINIMO = (740, 400)


class Painel(tk.Tk):
    def __init__(self):
        super().__init__()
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
        self.simples_de = {}
        self.copiado_auto = ""

        self.marcados = {p: tk.BooleanVar(value=True) for p in PAPEIS}
        self.consultar_simples = tk.BooleanVar(value=True)

        self._montar()
        self.after(120, self._drenar)
        self.after(600, self._aquecer)
        self.protocol("WM_DELETE_WINDOW", self._fechar)

    # -------------------------------------------------------- visual --

    def _ajustar_fontes(self):
        for nome in ("TkDefaultFont", "TkTextFont", "TkMenuFont"):
            try:
                tkfont.nametofont(nome).configure(size=FONTE)
            except Exception:
                pass
        try:
            tkfont.nametofont("TkHeadingFont").configure(size=FONTE, weight="bold")
        except Exception:
            pass

        estilo = ttk.Style(self)
        try:
            estilo.theme_use("vista")
        except Exception:
            pass

        estilo.configure("Treeview", font=("Segoe UI", FONTE), rowheight=ALTURA_LINHA)
        estilo.configure("Treeview.Heading", font=("Segoe UI", FONTE, "bold"))
        estilo.configure("TButton", padding=(3, 1))
        estilo.configure("TCheckbutton", padding=(0, 0))
        estilo.configure("TLabelframe.Label", font=("Segoe UI", FONTE, "bold"))

    # ------------------------------------------------------ interface --

    def _montar(self):
        topo = ttk.Frame(self, padding=(6, 5, 6, 0))
        topo.pack(fill="x")

        self.botoes = {}
        for coluna, (rotulo, acao, largura) in enumerate(
            [
                ("Ler e verificar", self.verificar, 15),
                ("Copiar I.E.", self.copiar_ie, 11),
                ("Copiar todas", self.copiar_todas, 12),
            ]
        ):
            b = ttk.Button(topo, text=rotulo, command=acao, width=largura)
            b.grid(row=0, column=coluna, padx=(0, 4))
            self.botoes[rotulo] = b

        escolha = ttk.LabelFrame(self, text=" O que verificar ", padding=(6, 2))
        escolha.pack(fill="x", padx=6, pady=(4, 1))

        for papel in PAPEIS:
            ttk.Checkbutton(
                escolha, text=papel, variable=self.marcados[papel], command=self._contar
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

        self.lbl_escopo = ttk.Label(escolha, text="", foreground="#666")
        self.lbl_escopo.pack(side="right")

        self.lbl_pendente = ttk.Label(
            self,
            text="",
            padding=(6, 3, 6, 3),
            wraplength=790,
            font=("Segoe UI", FONTE + 1, "bold"),
            foreground=COR["corrigir"],
        )
        self.lbl_pendente.pack(fill="x")

        self.lbl_info = ttk.Label(
            self,
            text="Clique em 'Ler e verificar'.",
            padding=(6, 0, 6, 3),
            foreground="#444",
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
        larguras = (74, 120, 28, 94, 94, 56, 250)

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

        self.tabela.bind("<Double-1>", lambda e: self.copiar_ie())
        self.tabela.bind("<Control-c>", lambda e: self.copiar_ie())

        baixo = ttk.Frame(self, padding=(6, 3, 6, 5))
        baixo.pack(fill="both")

        self.log = tk.Text(
            baixo,
            height=ALTURA_LOG,
            wrap="word",
            font=("Consolas", FONTE_MONO),
            background="#fbfbfb",
            borderwidth=1,
            relief="solid",
        )
        self.log.pack(side="left", fill="both", expand=True)

        barra_log = ttk.Scrollbar(baixo, orient="vertical", command=self.log.yview)
        barra_log.pack(side="right", fill="y")
        self.log.configure(yscrollcommand=barra_log.set)

        self.status = ttk.Label(
            self, text="pronto", padding=(6, 1), relief="sunken", anchor="w"
        )
        self.status.pack(fill="x", side="bottom")

        self._contar()

    # ------------------------------------------------ thread e fila ----

    def registrar(self, texto):
        self.fila.put(("log", texto, None))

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
        self.destroy()

    def _copiar(self, texto):
        self.clipboard_clear()
        self.clipboard_append(texto)
        self.update()

    # ------------------------------------------------------ aquecimento --

    def _aquecer(self):
        """Conecta em segundo plano. Silencioso: se falhar, o erro real
        aparece no primeiro clique."""

        def alvo():
            try:
                from leitor import Leitor

                if self.leitor is None:
                    self.leitor = Leitor()
                self.leitor.conectar()
                self.registrar(
                    "aquecido: %r  |  %d de %d auto_id"
                    % (
                        self.leitor.janela.window_text() or "(sem titulo)",
                        self.leitor.acertos_do_mapa,
                        len(self.leitor._todos_auto_ids()),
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
            self.lbl_escopo.configure(text="os 5", foreground="#666")
            return
        self.lbl_escopo.configure(
            text="%d: %s" % (len(escolhidos), ", ".join(escolhidos)),
            foreground=COR["ok"],
        )

    # ---------------------------------------------------------- acoes --

    def verificar(self):
        escolhidos = self._selecionados() or list(PAPEIS)
        com_simples = self.consultar_simples.get()
        self.registrar(
            "=== lendo: %s%s ==="
            % (", ".join(escolhidos), "  |  Simples" if com_simples else "")
        )

        def trabalho():
            from fonte_cache import fonte_cache
            from leitor import Leitor

            if com_simples:
                try:
                    from simples import estado_cache as estado_simples

                    sim = estado_simples()
                    self.registrar(
                        "cache Simples: %d registro(s), "
                        "%d optante(s)" % (sim["total"], sim["optantes"])
                    )
                except Exception:
                    pass

            if self.leitor is None:
                self.leitor = Leitor()

            self.leitor.conectar()
            self.registrar(
                "janela: %r  |  %d de %d auto_id na tela"
                % (
                    self.leitor.janela.window_text() or "(sem titulo)",
                    self.leitor.acertos_do_mapa,
                    len(self.leitor._todos_auto_ids()),
                )
            )

            retrato = self.leitor.ler_blocos(papeis=escolhidos, avisar=self.registrar)

            blocos = []
            for papel in escolhidos:
                d = retrato.get(papel, {})
                blocos.append(
                    Bloco(
                        papel=papel,
                        cnpj=d.get("cnpj", ""),
                        ie=d.get("ie", ""),
                        razao="",
                        uf=d.get("uf", ""),
                    )
                )

            fonte = fonte_cache(avisar=self.registrar)
            plano = plano_de(blocos, Sintegra(fonte))

            sem_resposta = [
                i["bloco"].papel
                for i in plano
                if i["consulta"] is not None and not i["consulta"].respondida
            ]
            if sem_resposta:
                from fonte_cache import alcancavel

                ok, motivo = alcancavel()
                self.registrar(
                    "VPN/CCC: %s"
                    % ("alcancavel" if ok else "NAO ALCANCAVEL - " + motivo)
                )

            simples_de = {}
            if com_simples:
                from simples import consultar_simples

                for item in plano:
                    b = item["bloco"]
                    if tipo_documento(b.cnpj) != "cnpj":
                        continue
                    simples_de[b.papel] = consultar_simples(
                        b.cnpj, avisar=self.registrar
                    )

            return plano, self.leitor.leituras, simples_de

        self._rodar("Ler e verificar", trabalho, self._pos_verificar)

    def _pos_verificar(self, dados, gasto=0.0):
        plano, leituras, simples_de = dados
        self.plano = plano
        self.simples_de = simples_de
        self.corretas = {}
        self.copiado_auto = ""
        self._limpar_tabela()

        contagem = {"ok": 0, "corrigir": 0, "bloqueado": 0}
        optantes, sem_simples = [], []

        for indice, item in enumerate(plano):
            b, c = item["bloco"], item["consulta"]
            tipo = tipo_documento(b.cnpj)

            etiqueta = documento_formatado(b.cnpj) if b.cnpj else "-"
            if tipo == "cpf":
                etiqueta += " CPF"

            certa = "-"
            curto = ""

            if item["impedimento"]:
                situacao = "BLOQUEADO: " + item["impedimento"]
                curto = "BLOQUEADO"
                tag = "bloqueado"
            elif item["divergencias"]:
                _, _, certa, motivo = item["divergencias"][0]
                situacao = "CORRIGIR para %s   (%s)" % (certa, motivo)
                curto = "CORRIGIR"
                tag = "corrigir"
                self.corretas[str(indice)] = certa
            elif tipo == "cpf":
                situacao = "pessoa fisica, nada a corrigir"
                curto = "CPF, nada a fazer"
                tag = "ok"
            elif c is None or not c.respondida:
                situacao = "SEM CONSULTA: %s" % (
                    (c.motivo if c else "sem resposta") or "VPN ligada?"
                )
                curto = "SEM CONSULTA"
                tag = "bloqueado"
            else:
                certa = c.ie or (
                    "ISENTO" if c.status == "nao_cadastrado_na_uf" else "-"
                )
                situacao = "OK"
                curto = "OK"
                tag = "ok"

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
                tags=(tag,),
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
                    situacao[:40],
                )
            )

            if simples is not None and simples.detalhe:
                self.registrar("                simples: %s" % simples.detalhe)

        info = (
            "%d ok   |   %d corrigir   |   %d bloqueado   |   "
            "%d leituras   |   %.1fs"
            % (
                contagem["ok"],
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

        self._atualizar_destaque()
        self._copiar_automatico()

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
        self.registrar(
            "\nCOPIADO: %s -> %s   (cole na pagina e salve)" % (papel, valor)
        )

    def _atualizar_destaque(self):
        if not self.corretas:
            self.lbl_pendente.configure(
                text="Nada a corrigir nos papeis verificados.", foreground=COR["ok"]
            )
            return

        partes = []
        for iid, valor in sorted(self.corretas.items(), key=lambda t: int(t[0])):
            b = self.plano[int(iid)]["bloco"]
            partes.append("%s -> %s" % (b.papel, valor))

        if len(self.corretas) == 1:
            texto = "COPIADO: %s     cole na pagina e salve" % partes[0]
        else:
            texto = "%d correcoes:  %s     (a 1a ja esta copiada)" % (
                len(self.corretas),
                "   |   ".join(partes),
            )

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
        self.informar("copiado de %s: %s" % (papel, valor))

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
        self.informar("%d I.E. copiada(s)" % len(linhas))


if __name__ == "__main__":
    Painel().mainloop()
