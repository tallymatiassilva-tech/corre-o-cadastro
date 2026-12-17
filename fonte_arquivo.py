"""Etapa 2. Fonte offline: le dados/ie_oficial.json em vez de ir ao CCC."""
import json
import re
from pathlib import Path

ARQUIVO = Path("dados") / "ie_oficial.json"


def carregar(caminho=None):
    caminho = Path(caminho or ARQUIVO)
    if not caminho.exists():
        raise RuntimeError(
            "%s nao existe. Rode coletar_ie.py com a VPN desligada." % caminho)

    dados = json.loads(caminho.read_text(encoding="utf-8"))
    indice = {}
    for item in dados.get("registros", []):
        uf = (item.get("uf") or "").upper()[:2]
        cnpj = re.sub(r"\D", "", item.get("cnpj") or "").zfill(14)
        indice[(uf, cnpj)] = item
    return indice, dados.get("gerado_em", "?")


def fonte_arquivo(caminho=None):
    from sintegra import Consulta

    indice, gerado = carregar(caminho)

    def consultar(uf, cnpj):
        uf = (uf or "").strip().upper()[:2]
        cnpj = re.sub(r"\D", "", cnpj or "").zfill(14)
        item = indice.get((uf, cnpj))

        if item is None:
            return Consulta(uf=uf, cnpj=cnpj, status="falha",
                            motivo="nao coletado (snapshot de %s)" % gerado)

        return Consulta(
            uf=uf,
            cnpj=cnpj,
            status=item.get("status", "falha"),
            ie=item.get("ie", ""),
            razao=item.get("razao", ""),
            situacao=item.get("situacao", ""),
            motivo=item.get("motivo", ""),
        )

    return consultar


def resumo(caminho=None):
    indice, gerado = carregar(caminho)
    print("snapshot: %s" % gerado)
    print("registros: %d" % len(indice))
    for (uf, cnpj), item in sorted(indice.items()):
        print("  %s %s  %-22s %s"
              % (uf, cnpj, item.get("status", "-"),
                 item.get("ie") or item.get("motivo", "")))


if __name__ == "__main__":
    resumo()