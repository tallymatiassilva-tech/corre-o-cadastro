"""Ajusta o rotulo de copia do painel.py.

Troca texto exato, nunca numero de linha. Se qualquer trecho esperado nao
for encontrado, NADA e escrito e o script sai com erro. Backup com data
antes de gravar. Preserva o BOM do arquivo original.
"""

import ast
import shutil
from datetime import datetime
from pathlib import Path

ARQ = Path("painel.py")

TROCAS = [
    (
        "_copiar: update_idletasks",
        r"""    def _copiar(self, texto):
        self.clipboard_clear()
        self.clipboard_append(texto)
        self.update()""",
        r"""    def _copiar(self, texto):
        self.clipboard_clear()
        self.clipboard_append(texto)
        self.update_idletasks()""",
    ),
    (
        "_copiar_automatico: marca lote como falso",
        r"""        self._copiar(valor)
        self.copiado_auto = iid
        self.registrar(""",
        r"""        self._copiar(valor)
        self.copiado_auto = iid
        self.copiado_lote = False
        self.registrar(""",
    ),
    (
        "copiar_ie: zera lote e atualiza rotulo",
        r"""        self._copiar(valor)
        self.copiado_auto = iid
        self.informar("copiado de %s: %s" % (papel, valor))""",
        r"""        self._copiar(valor)
        self.copiado_auto = iid
        self.copiado_lote = False
        self.informar("copiado de %s: %s" % (papel, valor))
        self._atualizar_destaque()""",
    ),
    (
        "copiar_todas: marca lote e atualiza rotulo",
        r"""        texto = "\n".join(linhas)
        self._copiar(texto)
        self.informar("%d I.E. copiada(s)" % len(linhas))""",
        r"""        texto = "\n".join(linhas)
        self._copiar(texto)
        self.copiado_lote = True
        self.informar("%d I.E. copiada(s)" % len(linhas))
        self._atualizar_destaque()""",
    ),
    (
        "ordem: copiar antes de rotular",
        r"""        self._atualizar_destaque()
        self._copiar_automatico()""",
        r"""        self._copiar_automatico()
        self._atualizar_destaque()""",
    ),
    (
        "_atualizar_destaque: rotulo derivado de copiado_auto",
        r"""    def _atualizar_destaque(self):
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
        self.lbl_pendente.configure(text=texto, foreground=COR["corrigir"])""",
        r'''    def _atualizar_destaque(self):
        """O rotulo descreve o clipboard, nao a lista de pendencias."""
        if not self.corretas:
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

        self.lbl_pendente.configure(text=texto, foreground=COR["corrigir"])''',
    ),
]


def main():
    bruto = ARQ.read_bytes()
    bom = bruto.startswith(b"\xef\xbb\xbf")
    texto = bruto.decode("utf-8-sig")

    if "copiado_lote" in texto:
        print("ja aplicado: 'copiado_lote' ja existe em painel.py")
        return 0

    faltando = []
    for nome, velho, novo in TROCAS:
        n = texto.count(velho)
        if n != 1:
            faltando.append("%s (ocorrencias: %d)" % (nome, n))

    if faltando:
        print("NADA FOI ESCRITO. trechos que nao casaram:")
        for f in faltando:
            print("  - " + f)
        print("\nO painel mudou desde a leitura. Mande o arquivo e eu refaco.")
        return 1

    # acrescenta copiado_lote nas duas inicializacoes
    alvo = '        self.copiado_auto = ""'
    if texto.count(alvo) != 2:
        print(
            "NADA FOI ESCRITO. 'self.copiado_auto = \"\"' aparece %d vezes "
            "(esperado 2)." % texto.count(alvo)
        )
        return 1
    texto = texto.replace(alvo, alvo + "\n        self.copiado_lote = False")

    for nome, velho, novo in TROCAS:
        texto = texto.replace(velho, novo, 1)

    try:
        ast.parse(texto)
    except SyntaxError as exc:
        print(
            "NADA FOI ESCRITO. resultado nao compila: %s linha %s"
            % (exc.msg, exc.lineno)
        )
        return 1

    carimbo = datetime.now().strftime("%Y%m%d_%H%M")
    backup = ARQ.with_name("painel_antes_da_copia_%s.py" % carimbo)
    shutil.copy2(ARQ, backup)

    ARQ.write_bytes((b"\xef\xbb\xbf" if bom else b"") + texto.encode("utf-8"))

    print("backup: %s" % backup.name)
    print("aplicado: %d trocas + 2 inicializacoes de copiado_lote" % len(TROCAS))
    print("compila: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
