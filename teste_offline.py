"""Testa o corretor a partir de um retrato da tela, sem abrir o sistema.

A VPN precisa estar LIGADA para consultar o CCC.

Fontes:
    padrao      cache local + consulta ao vivo quando falta ou expirou
    --so-cache  nunca consulta ao vivo
    --ccc       ignora o cache e consulta ao vivo
    --sem-rede  apenas validacao local, nenhuma consulta
"""
import argparse
import json
import sys
from pathlib import Path

from corretor import (Bloco, cnpj_valido, cpf_valido, documento_formatado,
                      imprimir, plano_de, tipo_documento)
from sintegra import Sintegra

EXTRAS = ("endereco", "cep", "cidade", "bairro")


def carregar(caminho):
    arquivo = Path(caminho)
    if not arquivo.exists():
        print("arquivo nao encontrado: %s" % arquivo)
        print("arquivos .json nesta pasta:")
        for item in Path(".").glob("*.json"):
            print("  %s" % item.name)
        sys.exit(1)

    dados = json.loads(arquivo.read_text(encoding="utf-8"))
    blocos = []
    for papel, d in dados.get("blocos", {}).items():
        blocos.append(Bloco(
            papel=papel,
            cnpj=d.get("cnpj", ""),
            ie=d.get("ie", ""),
            razao=d.get("razao", ""),
            uf=d.get("uf", ""),
            extras={k: d.get(k, "") for k in EXTRAS},
        ))
    return dados.get("chave_cte", ""), blocos


def validacao_local(blocos):
    print("%-13s %-22s %-4s %-17s %s"
          % ("BLOCO", "DOCUMENTO", "UF", "IE NA TELA", "VALIDACAO"))
    print("-" * 84)

    for b in blocos:
        tipo = tipo_documento(b.cnpj)
        if not tipo:
            estado = "sem documento"
            etiqueta = "-"
        else:
            valido = (cnpj_valido(b.cnpj) if tipo == "cnpj"
                      else cpf_valido(b.cnpj))
            etiqueta = (documento_formatado(b.cnpj)
                        + (" CPF" if tipo == "cpf" else ""))
            estado = "valido" if valido else "DIGITO INVALIDO"

        print("%-13s %-22s %-4s %-17s %s"
              % (b.papel[:13], etiqueta[:22], b.uf or "-",
                 (b.ie or "-")[:17], estado))
    print("-" * 84)


def preparar_fonte(modo):
    from fonte_cache import alcancavel, estado_cache, fonte_cache

    ok, motivo = alcancavel()
    est = estado_cache()

    print("VPN/CCC: %s" % ("alcancavel" if ok else "NAO ALCANCAVEL"))
    if motivo:
        print("         %s" % motivo)
    print("cache:   %d registro(s), gerado em %s"
          % (est["total"], est["gerado"] or "nunca"))

    if modo == "ao-vivo" and not ok:
        print("\nLIGUE A VPN: --ccc exige consulta ao vivo.")
        sys.exit(1)

    if modo == "so-cache":
        print("modo --so-cache: nenhuma consulta ao vivo\n")
        return fonte_cache(validade_dias=9999, somente_cache=True,
                           avisar=print)

    if modo == "ao-vivo":
        print("modo --ccc: ignorando o cache, consultando ao vivo\n")
        return fonte_cache(forcar=True, avisar=print)

    print()
    return fonte_cache(avisar=print)


def main():
    p = argparse.ArgumentParser(
        description="Testa o corretor sem abrir o sistema de cadastro.")
    p.add_argument("captura", nargs="?", default="captura.json",
                   help="retrato da tela (padrao: captura.json)")
    p.add_argument("--sem-rede", action="store_true",
                   help="apenas validacao local, sem consultar nada")
    p.add_argument("--so-cache", action="store_true",
                   help="nunca consulta ao vivo, so o cache")
    p.add_argument("--ccc", action="store_true",
                   help="ignora o cache e consulta ao vivo (VPN ligada)")
    args = p.parse_args()

    chave, blocos = carregar(args.captura)
    print("captura: %s" % args.captura)
    print("chave CT-e: %s" % (chave or "nao informada"))
    print("blocos: %d\n" % len(blocos))

    if args.sem_rede:
        validacao_local(blocos)
        print("\nmodo --sem-rede: nenhuma consulta foi feita.")
        return

    fonte = preparar_fonte("ao-vivo" if args.ccc
                           else "so-cache" if args.so_cache
                           else "padrao")

    itens = plano_de(blocos, Sintegra(fonte))
    print()
    imprimir(itens)


if __name__ == "__main__":
    main()