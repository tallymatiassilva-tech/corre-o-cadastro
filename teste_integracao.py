"""Teste de integracao sem Cadastro: corretor + sintegra, sem rede.

Exercita o que o painel usa de fato - plano_de chamando Sintegra, a
deduplicacao de CNPJ+UF repetido e o cache reaproveitado entre passadas -
com uma fonte falsa no lugar do CCC.

Redireciona o cache para pasta temporaria: nao encosta no
dados/sintegra_cache.json real.

Nao importa leitor.py e nao abre janela: nada aqui substitui o teste com
o Cadastro aberto.
"""

import tempfile
from pathlib import Path

import sintegra
from corretor import Bloco, plano_de
from sintegra import Consulta, Sintegra

# antes de instanciar: _carregar e _salvar leem este global
sintegra.CACHE = Path(tempfile.mkdtemp(prefix="teste_ie_")) / "sintegra_cache.json"

IE_OFICIAL = "127497290110"
chamadas = []
falhas = []


def fonte(uf, cnpj):
    """Substitui o CCC: devolve sempre a mesma I.E. oficial."""
    chamadas.append((uf, cnpj))
    return Consulta(uf=uf, cnpj=cnpj, status="ok", ie=IE_OFICIAL, situacao="HABILITADO")


def checar(rotulo, obtido, esperado):
    bom = obtido == esperado
    if not bom:
        falhas.append(rotulo)
    print(
        "%-42s obtido=%-6s esperado=%-6s %s"
        % (rotulo, obtido, esperado, "OK" if bom else "FALHOU")
    )


blocos = [
    Bloco(papel="remetente", cnpj="20704757000173", ie="999999999999", uf="SP"),
    Bloco(papel="destinatario", cnpj="03007331012158", ie="888888888888", uf="SP"),
    # mesmo CNPJ+UF do remetente: nao deve gastar outra consulta
    Bloco(papel="tomador", cnpj="20704757000173", ie="999999999999", uf="SP"),
    # sem CNPJ: nao gasta rede
    Bloco(papel="expedidor"),
]

sin = Sintegra(fonte, avisar=lambda t: print("   [sintegra] %s" % t))

print("=== 1a passada ===")
sin.zerar_contadores()
plano = plano_de(blocos, sin)
est = sin.estatisticas()

for item in plano:
    b, c = item["bloco"], item["consulta"]
    if item["impedimento"]:
        estado = "BLOQUEADO: " + item["impedimento"]
    elif item["divergencias"]:
        estado = "CORRIGIR -> %s" % item["divergencias"][0][2]
    elif c is None:
        estado = "sem consulta (nao gasta rede)"
    elif not c.respondida:
        estado = "sem resposta"
    else:
        estado = "OK"
    print(
        "  %-13s %-16s %-3s %-14s %s"
        % (b.papel, b.cnpj or "-", b.uf or "-", b.ie or "-", estado)
    )

print()
checar("fonte chamada na 1a passada", len(chamadas), 2)
checar("do_cache na 1a passada", est["do_cache"], 0)
checar("rede na 1a passada", est["rede"], 2)
checar(
    "remetente corrige para a I.E. do CCC",
    plano[0]["divergencias"][0][2] if plano[0]["divergencias"] else "-",
    IE_OFICIAL,
)
checar("expedidor sem CNPJ nao consulta", plano[3]["consulta"], None)

print()
print("=== 2a passada, mesmos blocos ===")
sin.zerar_contadores()
plano_de(blocos, sin)
est = sin.estatisticas()
checar("fonte chamada na 2a passada", len(chamadas), 2)
checar("do_cache na 2a passada", est["do_cache"], 2)
checar("rede na 2a passada", est["rede"], 0)

print()
print("=== cache em disco ===")
sin.descarregar()
checar("arquivo do cache existe", sintegra.CACHE.exists(), True)
outra = Sintegra(fonte)
checar("reabrindo, entradas no cache", outra.estatisticas()["total"], 2)
checar("reabrindo nao chama a fonte", len(chamadas), 2)

print()
if falhas:
    print("FALHOU em: %s" % ", ".join(falhas))
    raise SystemExit(1)
print("TUDO OK - corretor + sintegra integrados")
