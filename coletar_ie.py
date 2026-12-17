"""Etapa 1. Roda SEM VPN: consulta o CCC e grava dados/ie_oficial.json."""
import json
import re
from datetime import datetime
from pathlib import Path

from ccc import CCC, escolher_inscricao

ENTRADA = Path("captura.json")
SAIDA = Path("dados") / "ie_oficial.json"


def main():
    if not ENTRADA.exists():
        print("%s nao encontrado" % ENTRADA)
        return 1

    dados = json.loads(ENTRADA.read_text(encoding="utf-8"))

    pares = []
    vistos = set()
    for papel, bloco in dados.get("blocos", {}).items():
        cnpj = re.sub(r"\D", "", bloco.get("cnpj") or "")
        uf = (bloco.get("uf") or "").upper()[:2]
        if len(cnpj) != 14 or not uf:
            print("pulado: %-13s sem CNPJ ou UF" % papel)
            continue
        chave = (uf, cnpj.zfill(14))
        if chave in vistos:
            print("repetido: %-12s %s ja coletado" % (papel, cnpj))
            continue
        vistos.add(chave)
        pares.append((papel, chave[0], chave[1]))

    if not pares:
        print("nada a consultar")
        return 1

    cliente = CCC(pausa=1.5)
    registros = []

    for papel, uf, cnpj in pares:
        print("consultando %s %s (%s)..." % (uf, cnpj, papel), end=" ")
        linhas = cliente.consultar(cnpj=cnpj, uf=uf)

        if not linhas:
            registros.append({
                "uf": uf, "cnpj": cnpj,
                "status": ("nao_cadastrado_na_uf"
                           if "sem registro" in cliente.motivo else "falha"),
                "motivo": cliente.motivo,
            })
            print("sem registro")
            continue

        registro, aviso = escolher_inscricao(linhas)
        if registro is None:
            registros.append({"uf": uf, "cnpj": cnpj,
                              "status": "ambiguo", "motivo": aviso})
            print("ambiguo")
            continue

        registros.append({
            "uf": (registro.get("uf") or uf).upper()[:2],
            "cnpj": cnpj,
            "status": "ok",
            "ie": re.sub(r"[^0-9A-Za-z]", "", registro.get("ie") or ""),
            "razao": " ".join((registro.get("razao") or "").split()),
            "situacao": " ".join((registro.get("situacao") or "").split()),
            "motivo": aviso,
        })
        print("IE %s" % registros[-1]["ie"])

    SAIDA.parent.mkdir(exist_ok=True)
    SAIDA.write_text(json.dumps({
        "gerado_em": datetime.now().astimezone().isoformat(timespec="seconds"),
        "fonte": "CCC SEFAZ-BA",
        "registros": registros,
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n%d registro(s) gravados em %s" % (len(registros), SAIDA))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())