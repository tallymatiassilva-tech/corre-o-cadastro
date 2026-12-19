"""Consulta ao CCC com a VPN LIGADA, usando cache local.

A VPN ligada e o que da acesso ao CCC. Este modulo:
    1. responde do cache quando o registro e recente   (instantaneo)
    2. consulta ao vivo quando falta ou esta vencido   (precisa da VPN)
    3. grava o resultado no cache, para nao repetir a consulta
    4. lembra qual radio do CCC respondeu, para nao repetir a tentativa
       que falhou (cada tentativa errada custa a pausa inteira)

GRAVACAO ATOMICA (o que esta versao acrescenta)

    salvar_cache escrevia direto no arquivo com write_text. Um desligamento
    no meio da escrita truncava o JSON, o carregar_cache falhava em silencio
    no except e TODO o cache se perdia.

    O sintegra.py ja tinha sido corrigido; esta camada nao. E o prejuizo
    aqui e maior, porque este arquivo guarda a I.E. de cada CNPJ ja
    consultado - o dado mais caro de recuperar, que depende de VPN ligada e
    do CCC no ar.

    Agora escreve em .tmp, faz os.replace, e uma trava por processo protege
    arquivo e dicionario.

Sonda (por que ela mudou):
    Uma sonda so vale se fizer a MESMA requisicao que o app faz. A antiga
    batia na home do portal, que devolve 5xx com frequencia, e se
    apresentava como Python-urllib, enquanto o ccc.py usa User-Agent de
    navegador. Resultado: anunciava "servico indisponivel" um segundo antes
    de tres consultas responderem com sucesso.

Camadas de cache, e por que isso importa:
    Este modulo e a camada de BAIXO (dados/cache_ccc.json, 7 dias).
    sintegra.py tem a camada de CIMA (dados/sintegra_cache.json, 30 dias)
    e so chama a fonte quando a dele vence. Consequencia pratica: na
    operacao normal a validade efetiva e a de CIMA, 30 dias; a de baixo
    so e exercitada quando a de cima vence ou e descartada.
    Por isso a coluna SITUACAO pode mostrar dado de semanas mesmo com
    "ignorar cache" marcado no painel - o checkbox desliga so a camada de
    cima. Para forcar de verdade:
        python fonte_cache.py <UF> <CNPJ> --forcar

Origem do dado (campo Consulta.origem):
    "rede"        consultou o CCC agora
    "cache_fonte" respondeu do cache deste modulo
    O sintegra.py usa isso para carimbar consultado_em so quando houve
    rede de verdade, e para separar os contadores.

Distincao que o --status faz:
    HTTP 5xx = servidor respondeu, mas esta indisponivel. VPN ligada nao
    resolve. HTTP 4xx = alcancavel. Sem resposta = VPN provavelmente
    desligada.

Uso:
    python fonte_cache.py --status
    python fonte_cache.py --sonda
    python fonte_cache.py MG 56899585000188
    python fonte_cache.py MG 56899585000188 --forcar
"""

import json
import os
import sys
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

CACHE = Path("dados") / "cache_ccc.json"

URL_HOME = "https://hnfe.sefaz.ba.gov.br/"
URL_FORMULARIO = (
    "https://hnfe.sefaz.ba.gov.br/servicos/nfenc/Modulos/Geral/"
    "NFENC_consulta_cadastro_ccc.aspx"
)
URL_TESTE = URL_FORMULARIO  # nome antigo, mantido por compatibilidade

# O mesmo UA do ccc.py. WAF de Sefaz costuma tratar biblioteca de forma
# diferente de navegador, e a sonda precisa se apresentar como o app.
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

VALIDADE_PADRAO = 7

# vocabulario de origem, lido pelo sintegra.py
ORIGEM_REDE = "rede"
ORIGEM_CACHE = "cache_fonte"

# vocabulario de alcancavel_detalhado()
STATUS_DISPONIVEL = "disponivel"
STATUS_DEGRADADO = "degradado"
STATUS_FORA = "fora"

# uma trava por processo: protege o dicionario e a escrita do arquivo
_TRAVA = threading.RLock()


# ------------------------------------------------------------ cache ------
def _vazio():
    return {"gerado": "", "registros": {}}


def carregar_cache():
    with _TRAVA:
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
    """Gravacao atomica: escreve em .tmp e faz os.replace.

    Antes era CACHE.write_text() direto. Um desligamento no meio da escrita
    truncava o JSON, o load falhava em silencio no except e TODO o cache se
    perdia - inclusive a I.E. de cada CNPJ ja consultado, que e o dado mais
    caro de recuperar (depende de VPN e do CCC no ar).
    """
    with _TRAVA:
        dados["gerado"] = datetime.now().isoformat(timespec="seconds")
        temporario = CACHE.with_suffix(".tmp")
        try:
            CACHE.parent.mkdir(parents=True, exist_ok=True)
            temporario.write_text(
                json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            os.replace(temporario, CACHE)
        except Exception as exc:
            try:
                temporario.unlink()
            except Exception:
                pass
            raise RuntimeError("nao consegui gravar o cache: %s" % exc)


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
def url_de_sondagem():
    """A URL que o app realmente consulta, lida do ccc.py.

    O import fica aqui, e nao no topo, para nao criar acoplamento de
    import entre os dois modulos. Sem o ccc.py, cai no formulario.
    """
    try:
        from ccc import URL as url_ccc

        if url_ccc:
            return url_ccc
    except Exception:
        pass
    return URL_FORMULARIO


def _abrir_sonda(url, timeout, com_ua=True):
    """(codigo, erro). codigo e o HTTP status, ou None quando nao houve."""
    cabecalhos = {"User-Agent": UA} if com_ua else {}
    req = urllib.request.Request(url, headers=cabecalhos)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, ""
    except urllib.error.HTTPError as exc:
        return exc.code, ""
    except Exception as exc:
        return None, "%s: %s" % (type(exc).__name__, exc)


def alcancavel_detalhado(url=None, timeout=8):
    """(estado, motivo). estado em STATUS_DISPONIVEL/DEGRADADO/FORA.

    Separa "a rede chegou ao servidor" de "o servico esta no ar":
    um 503 prova a primeira e nega a segunda. Quem so quer saber se a
    VPN esta ligada deve olhar apenas FORA.
    """
    url = url or url_de_sondagem()
    codigo, erro = _abrir_sonda(url, timeout, com_ua=True)
    if codigo is None:
        return STATUS_FORA, erro
    if 500 <= codigo < 600:
        return (
            STATUS_DEGRADADO,
            "formulario respondeu HTTP %s (servico indisponivel)" % codigo,
        )
    return STATUS_DISPONIVEL, "formulario respondeu HTTP %s" % codigo


def alcancavel(url=None, timeout=8):
    """(True, motivo) quando a rede chegou ao CCC; (False, motivo) quando nao.

    Mantida com a assinatura antiga: DEGRADADO continua sendo alcancavel,
    porque a pergunta original era sobre a VPN, nao sobre o servico.
    Use alcancavel_detalhado() quando a diferenca importar.
    """
    estado, motivo = alcancavel_detalhado(url, timeout)
    return estado != STATUS_FORA, motivo


def sondar(timeout=15):
    """As quatro combinacoes de URL e User-Agent, lado a lado.

    Separa dois defeitos que davam o mesmo sintoma: URL errada e UA de
    biblioteca. Sem isso, o operador nao sabe o que corrigir.
    """
    combinacoes = [
        ("home", URL_HOME, "sem UA", False),
        ("home", URL_HOME, "UA Chrome", True),
        ("form", URL_FORMULARIO, "sem UA", False),
        ("form", URL_FORMULARIO, "UA Chrome", True),
    ]
    print("%-6s %-11s %s" % ("URL", "CABECALHO", "RESPOSTA"))
    print("-" * 50)
    for nome, url, rotulo, com_ua in combinacoes:
        codigo, erro = _abrir_sonda(url, timeout, com_ua=com_ua)
        estado = ("HTTP %s" % codigo) if codigo is not None else erro
        print("%-6s %-11s %s" % (nome, rotulo, estado))
    print()
    print("Leitura: o que importa e a linha 'form / UA Chrome'. Se ela der")
    print("200, a sonda antiga estava medindo a coisa errada.")


# --------------------------------------------------------------- fonte ---
def _data(valor):
    try:
        return datetime.fromisoformat(valor)
    except Exception:
        return None


def _idade(quando):
    """Texto curto para o log: agora, ha 12min, ha 3h, ha 14d."""
    d = _data(quando)
    if not d:
        return "?"
    segundos = (datetime.now() - d).total_seconds()
    if segundos < 0:
        return "?"
    minutos = int(segundos // 60)
    if minutos < 1:
        return "agora"
    if minutos < 60:
        return "ha %dmin" % minutos
    horas = minutos // 60
    if horas < 24:
        return "ha %dh" % horas
    return "ha %dd" % (horas // 24)


def fonte_cache(
    validade_dias=VALIDADE_PADRAO, forcar=False, somente_cache=False, avisar=None
):
    """Devolve consultar(uf, cnpj) usando cache + consulta ao vivo.

    forcar=True ignora o cache deste modulo e vai ao CCC. Use quando o
    operador quer dado novo de verdade: assim o resultado volta com
    origem "rede" e o sintegra.py carimba a hora certa.
    """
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
        numero = so_digitos(cnpj).zfill(14)
        k = chave(uf, cnpj)
        registro = dados["registros"].get(k)

        if registro and not forcar:
            quando = _data(registro.get("quando", ""))
            if quando and datetime.now() - quando < timedelta(days=validade_dias):
                if avisar:
                    avisar(
                        "cache da fonte: %s %s (de %s, %s)"
                        % (
                            uf,
                            numero,
                            registro.get("quando"),
                            _idade(registro.get("quando")),
                        )
                    )
                return Consulta(
                    uf=registro.get("uf") or uf,
                    cnpj=numero,
                    status=registro.get("status") or "falha",
                    ie=registro.get("ie", ""),
                    razao=registro.get("razao", ""),
                    situacao=registro.get("situacao", ""),
                    motivo="cache da fonte de %s" % (registro.get("quando") or "?"),
                    consultado_em=registro.get("quando", ""),
                    origem=ORIGEM_CACHE,
                )

        if forcar and registro:
            if avisar:
                avisar(
                    "ignorando o cache da fonte: %s %s (era de %s, %s)"
                    % (
                        uf,
                        numero,
                        registro.get("quando"),
                        _idade(registro.get("quando")),
                    )
                )

        if somente_cache:
            if avisar:
                avisar("sem cache: %s %s" % (uf, numero))
            return Consulta(
                uf=uf,
                cnpj=numero,
                status="falha",
                motivo="sem cache valido (modo --so-cache)",
            )

        resultado = vivo(uf, cnpj)
        resultado.origem = ORIGEM_REDE
        resultado.consultado_em = ""
        if avisar:
            avisar("ao vivo: %s %s -> %s" % (uf, numero, resultado.status))

        if resultado.status in ("ok", "nao_cadastrado_na_uf"):
            dados["registros"][k] = {
                "uf": resultado.uf,
                "cnpj": numero,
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
ROTULO_CCC = {
    STATUS_DISPONIVEL: "DISPONIVEL",
    STATUS_DEGRADADO: "INDISPONIVEL",
    STATUS_FORA: "INACESSIVEL",
}


def main():
    if "--sonda" in sys.argv:
        sondar()
        return

    if "--status" in sys.argv:
        est = estado_cache()
        estado, motivo = alcancavel_detalhado()
        print("cache:  %s" % est["arquivo"])
        print("total:  %d registro(s), %d com I.E." % (est["total"], est["ok"]))
        print("gerado: %s" % (est["gerado"] or "nunca"))
        print("sonda:  %s" % url_de_sondagem())
        print("CCC:    %s" % ROTULO_CCC.get(estado, estado))
        if motivo:
            print("motivo: %s" % motivo)
        print()
        if estado == STATUS_DISPONIVEL:
            print("Pode consultar. A VPN esta ligada.")
        elif estado == STATUS_DEGRADADO:
            print("O formulario respondeu 5xx: o servico esta indisponivel.")
            print("Consultar ao vivo tende a falhar. O cache continua valendo.")
        else:
            print("LIGUE A VPN. Sem ela o CCC nao responde.")
            print("O cache continua utilizavel para o que ja foi consultado.")
        return

    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) < 2:
        print("uso: python fonte_cache.py --status")
        print("     python fonte_cache.py --sonda")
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
    print("origem:   %s" % (c.origem or "-"))
    if c.motivo:
        print("motivo:   %s" % c.motivo)


if __name__ == "__main__":
    main()
