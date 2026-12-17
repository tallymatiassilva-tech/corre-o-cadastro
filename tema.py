# -*- coding: utf-8 -*-
"""tema.py - paleta e estilos do Verificador de I.E. em CT-e.

Cores inspiradas na pagina do CCC da SEFAZ-BA (faixa azul, corpo branco)
para o app nao parecer um formulario cinza do sistema.

Tudo centralizado aqui: para mudar a paleta, mexa so neste arquivo.
"""

import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

AZUL = "#0070A9"
AZUL_ESCURO = "#00547E"
AZUL_CLARO = "#E5F1F7"
CINZA_FUNDO = "#F2F5F7"
CINZA_CAMPO = "#FFFFFF"
BORDA = "#C3CDD5"
TEXTO = "#1F2933"
TEXTO_FRACO = "#5C6B77"
BRANCO = "#FFFFFF"

LINHA_PAR = "#FFFFFF"
LINHA_IMPAR = "#F5F9FB"

FONTE = 8
AUTORA = "Talita Matias"


def aplicar(janela, fonte=FONTE, altura_linha=17):
    """Instala a paleta e devolve o ttk.Style configurado."""
    for nome in ("TkDefaultFont", "TkTextFont", "TkMenuFont"):
        try:
            tkfont.nametofont(nome).configure(size=fonte)
        except Exception:
            pass
    try:
        tkfont.nametofont("TkHeadingFont").configure(size=fonte, weight="bold")
    except Exception:
        pass

    estilo = ttk.Style(janela)
    try:
        # clam respeita cor em botao, entry e treeview; vista ignora.
        estilo.theme_use("clam")
    except tk.TclError:
        pass

    try:
        janela.configure(background=CINZA_FUNDO)
    except tk.TclError:
        pass

    estilo.configure(
        ".", font=("Segoe UI", fonte), background=CINZA_FUNDO, foreground=TEXTO
    )

    estilo.configure("TFrame", background=CINZA_FUNDO)
    estilo.configure("Faixa.TFrame", background=AZUL)
    estilo.configure("Rodape.TFrame", background=CINZA_FUNDO)

    estilo.configure("TLabel", background=CINZA_FUNDO, foreground=TEXTO)
    estilo.configure("Fraco.TLabel", background=CINZA_FUNDO, foreground=TEXTO_FRACO)
    estilo.configure(
        "Faixa.TLabel",
        background=AZUL,
        foreground=BRANCO,
        font=("Segoe UI", fonte + 1, "bold"),
        padding=(10, 5),
    )
    estilo.configure(
        "FaixaFraco.TLabel",
        background=AZUL,
        foreground="#CFE6F2",
        font=("Segoe UI", fonte),
        padding=(10, 5),
    )
    estilo.configure(
        "Status.TLabel", background=CINZA_FUNDO, foreground=TEXTO_FRACO, padding=(8, 3)
    )
    estilo.configure(
        "Assinatura.TLabel",
        background=CINZA_FUNDO,
        foreground=TEXTO_FRACO,
        font=("Segoe UI", fonte, "italic"),
        padding=(8, 3),
    )

    estilo.configure(
        "TButton",
        background=CINZA_CAMPO,
        foreground=TEXTO,
        borderwidth=1,
        padding=(8, 3),
        focusthickness=0,
    )
    estilo.map(
        "TButton",
        background=[
            ("pressed", BORDA),
            ("active", AZUL_CLARO),
            ("disabled", "#EDEFF1"),
        ],
        foreground=[("disabled", "#9AA5AE")],
    )

    estilo.configure(
        "Principal.TButton",
        background=AZUL,
        foreground=BRANCO,
        borderwidth=0,
        padding=(10, 4),
    )
    estilo.map(
        "Principal.TButton",
        background=[
            ("pressed", AZUL_ESCURO),
            ("active", AZUL_ESCURO),
            ("disabled", "#A9B7C1"),
        ],
        foreground=[("disabled", "#EEF3F6")],
    )

    estilo.configure(
        "TEntry",
        fieldbackground=CINZA_CAMPO,
        bordercolor=BORDA,
        lightcolor=BORDA,
        darkcolor=BORDA,
        borderwidth=1,
        padding=3,
    )
    estilo.configure(
        "TCombobox",
        fieldbackground=CINZA_CAMPO,
        background=CINZA_CAMPO,
        bordercolor=BORDA,
        arrowcolor=TEXTO,
        padding=3,
    )
    estilo.map(
        "TCombobox",
        fieldbackground=[("readonly", CINZA_CAMPO)],
        selectbackground=[("readonly", CINZA_CAMPO)],
        selectforeground=[("readonly", TEXTO)],
    )

    estilo.configure(
        "TCheckbutton", background=CINZA_FUNDO, foreground=TEXTO, padding=(0, 0)
    )
    estilo.map(
        "TCheckbutton",
        background=[("active", CINZA_FUNDO)],
        indicatorcolor=[("selected", AZUL), ("!selected", CINZA_CAMPO)],
    )

    estilo.configure(
        "Treeview",
        background=BRANCO,
        fieldbackground=BRANCO,
        foreground=TEXTO,
        rowheight=altura_linha,
        borderwidth=1,
        bordercolor=BORDA,
    )
    estilo.configure(
        "Treeview.Heading",
        background=AZUL,
        foreground=BRANCO,
        font=("Segoe UI", fonte, "bold"),
        relief="flat",
        padding=(4, 4),
    )
    estilo.map("Treeview.Heading", background=[("active", AZUL_ESCURO)])
    estilo.map(
        "Treeview",
        background=[("selected", AZUL_CLARO)],
        foreground=[("selected", TEXTO)],
    )

    estilo.configure(
        "TLabelframe", background=CINZA_FUNDO, bordercolor=BORDA, borderwidth=1
    )
    estilo.configure(
        "TLabelframe.Label",
        background=CINZA_FUNDO,
        foreground=AZUL,
        font=("Segoe UI", fonte, "bold"),
    )

    estilo.configure(
        "TScrollbar",
        background=CINZA_FUNDO,
        troughcolor=CINZA_FUNDO,
        bordercolor=BORDA,
        arrowcolor=TEXTO_FRACO,
    )
    estilo.map("TScrollbar", background=[("active", BORDA)])

    return estilo


def medidas(janela, largura, altura, fracao=0.75):
    """Limita a janela a uma fracao da tela. Monitor grande nao estica."""
    try:
        janela.update_idletasks()
        largura = min(largura, int(janela.winfo_screenwidth() * fracao))
        altura = min(altura, int(janela.winfo_screenheight() * fracao))
    except tk.TclError:
        pass
    return largura, altura
