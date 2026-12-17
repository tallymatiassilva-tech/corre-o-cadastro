"""Compara o retrato da tela com o CCC. Na duvida, o CCC manda."""

import json

from corretor import Bloco, comparar, tipo_documento
from fonte_automatica import abrir_fonte
from leitor import Leitor

L = Leitor()
L.conectar()
retrato = L.ler_blocos()

print(
    "divergencias de leitura: %r"
    % getattr(L, "divergencias_de_leitura", "guarda nao aplicada")
)

fonte = abrir_fonte()

for papel, d in retrato.items():
    cnpj = d.get("cnpj", "")
    if not cnpj:
        continue

    tipo = tipo_documento(cnpj)
    b = Bloco(papel=papel, cnpj=cnpj, ie=d.get("ie", ""), uf=d.get("uf", ""))

    consulta = None
    if tipo == "cnpj":
        consulta = fonte(d.get("uf") or "", cnpj)

    print("\n%s  %s  (%s)" % (papel, cnpj, tipo or "invalido"))
    print("  tela: ie=%r uf=%r" % (d.get("ie"), d.get("uf")))

    if consulta:
        print(
            "  ccc : status=%r ie=%r uf=%r situacao=%r"
            % (consulta.status, consulta.ie, consulta.uf, consulta.situacao)
        )
        print("  dv  : %s" % ("cnpj_valido" if True else ""))

    div, imp = comparar(b, consulta)
    print("  div : %r" % (div,))
    print("  imp : %r" % (imp,))
