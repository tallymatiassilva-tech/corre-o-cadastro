"""Resolve a pasta do app. Funciona em dev e empacotado.

Sem isto, todo Path("dados") resolve contra o diretorio de onde o
atalho abriu, criando um dados\\ vazio e fingindo que o CCC parou.
"""

import os
import sys
from pathlib import Path


def pasta_base():
    """Pasta do .exe quando empacotado; pasta do projeto em dev."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def pasta_dados():
    d = pasta_base() / "dados"
    d.mkdir(exist_ok=True)
    return d


def ancorar():
    """Fixa o diretorio de trabalho na pasta do app.

    Depois desta chamada, todo Path("dados") do projeto aponta
    para o lugar certo, sem precisar editar os outros modulos.
    """
    base = pasta_base()
    os.chdir(str(base))
    (base / "dados").mkdir(exist_ok=True)
    return base
