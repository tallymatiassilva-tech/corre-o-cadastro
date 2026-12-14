"""Consulta ao CCC com a VPN LIGADA, usando cache local.

A VPN ligada e o que da acesso ao CCC. Este modulo:
    1. responde do cache quando o registro e recente   (instantaneo)
    2. consulta ao vivo quando falta ou esta vencido   (precisa da VPN)
    3. grava o resultado no cache, para nao repetir a consulta
    4. lembra qual radio do CCC respondeu, para nao repetir a tentativa
       que falhou (cada tentativa errada custa a pausa inteira)

Uso:
    python fonte_cache.py --status
    python fonte_cache.py MG 56899585000188
    python fonte_cache.py MG 56899585000188 --forcar
"""
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

CACHE = Path("dados") / "cache_ccc.json"
URL_TESTE = "https://hnfe.sefaz.ba.gov.br/"
VALIDADE_PADRAO = 7


# ------------------------------------------------------------ cache ------

def _vazio():
    return {"gerado": "", "registros": {}}


def carregar_cache():
    if not CACHE.exists():
        return _vazio()
    try:
        dados = json.loads(CACHE.read_text(encoding="utf-8"))
    except Exception:
        return _vazio()
    if not isinstance(dados.get("registros"), dict):
        dados["registros"] = {}
    return dados


def salvar_cache(dados):
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    dados["gerado"] = datetime.now().isoformat(timespec="seconds")
    CACHE.write_text(json.dumps(dados, ensure_ascii=False, indent=2),
                     encoding="utf-8")


def chave(uf, cnpj):
    from sintegra import so_digitos
    return "%s|%s" % ((uf or "").upper()[:2], so_digitos(cnpj).zfill(14))


def estado_cache():
    dados = carregar_cache()
    registros = dados["registros"]
    return {
        "gerado": dados.get("gerado") or "",
        "total": len(registros),
        "arquivo": str(CACHE),
        "ok": sum(1 for r in registros.values() if r.get("status") == "ok"),
    }


# ------------------------------------------------------ conectividade ----

def alcancavel(url=URL_TESTE, timeout=8):
    """(True, motivo) se o CCC respondeu; (False, motivo) se nao."""
    try:
        urllib.request.urlopen(url, timeout=timeout)
        return True, ""
    except urllib.error.HTTPError as exc:
        return True, "servidor respondeu HTTP %s (alcancavel)" % exc.code
    except Exception as exc:
        return False, "%s: %s" % (type(exc).__name__, exc)


# --------------------------------------------------------------- fonte ---

def _data(valor):
    try:
        return datetime.fromisoformat(valor)
    except Exception:
        return None


def fonte_cache(validade_dias=VALIDADE_PADRAO, forcar=False,
                somente_cache=False, avisar=None):
    """Devolve consultar(uf, cnpj) usando cache + consulta ao vivo."""
    from ccc import fonte_ccc
    from sintegra import Consulta, so_digitos

    vivo = fonte_ccc()
    dados = carregar_cache()

    # reaproveita o radio que ja respondeu (quando o ccc.py expoe o cliente)
    cliente = getattr(vivo, "cliente", None)
    if cliente is not None and dados.get("radio_ok"):
        try:
            cliente.radio_ok = dados["radio_ok"]
        except Exception:
            pass

    def consultar(uf, cnpj):
        uf = (uf or "").strip().upper()[:2]
        k = chave(uf, cnpj)
        registro = dados["registros"].get(k)

        if registro and not forcar:
            quando = _data(registro.get("quando", ""))
            if quando and datetime.now() - quando < timedelta(days=validade_dias):
                if avisar:
                    avisar("cache: %s %s (de %s)"
                           % (uf, so_digitos(cnpj), registro.get("quando")))
                return Consulta(
                    uf=registro.get("uf") or uf,
                    cnpj=so_digitos(cnpj).zfill(14),
                    status=registro.get("status") or "falha",
                    ie=registro.get("ie", ""),
                    razao=registro.get("razao", ""),
                    situacao=registro.get("situacao", ""),
                    motivo="cache de %s" % (registro.get("quando") or "?"),
                )

        if somente_cache:
            if avisar:
                avisar("sem cache: %s %s" % (uf, so_digitos(cnpj)))
            return Consulta(uf=uf, cnpj=so_digitos(cnpj).zfill(14),
                            status="falha",
                            motivo="sem cache valido (modo --so-cache)")

        resultado = vivo(uf, cnpj)

        if avisar:
            avisar("ao vivo: %s %s -> %s"
                   % (uf, so_digitos(cnpj), resultado.status))

        if resultado.status in ("ok", "nao_cadastrado_na_uf"):
            dados["registros"][k] = {
                "uf": resultado.uf,
                "cnpj": so_digitos(cnpj).zfill(14),
                "status": resultado.status,
                "ie": resultado.ie,
                "razao": resultado.razao,
                "situacao": resultado.situacao,
                "quando": datetime.now().isoformat(timespec="seconds"),
            }
            radio = getattr(getattr(vivo, "cliente", None), "radio_ok", None)
            if radio:
                dados["radio_ok"] = radio
            salvar_cache(dados)

        return resultado

    return consultar


# ------------------------------------------------------------------ cli --

def main():
    if "--status" in sys.argv:
        est = estado_cache()
        ok, motivo = alcancavel()

        print("cache:  %s" % est["arquivo"])
        print("total:  %d registro(s), %d com I.E." % (est["total"], est["ok"]))
        print("gerado: %s" % (est["gerado"] or "nunca"))
        print("CCC:    %s" % ("ALCANCAVEL" if ok else "NAO ALCANCAVEL"))
        if motivo:
            print("motivo: %s" % motivo)
        print()
        if ok:
            print("Pode consultar. A VPN esta ligada.")
        else:
            print("LIGUE A VPN. Sem ela o CCC nao responde.")
            print("O cache continua utilizavel para o que ja foi consultado.")
        return

    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) < 2:
        print("uso: python fonte_cache.py --status")
        print("     python fonte_cache.py <UF> <CNPJ> [--forcar]")
        return

    forcar = "--forcar" in sys.argv
    consultar = fonte_cache(forcar=forcar, avisar=print)
    c = consultar(args[0], args[1])

    print()
    print("status:   %s" % c.status)
    print("ie:       %s" % (c.ie or "-"))
    print("razao:    %s" % (c.razao or "-"))
    print("situacao: %s" % (c.situacao or "-"))
    print("uf:       %s" % (c.uf or "-"))
    if c.motivo:
        print("motivo:   %s" % c.motivo)


if __name__ == "__main__":
    main()