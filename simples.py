"""Consulta se o CNPJ e optante pelo Simples Nacional.

Fonte primaria: BrasilAPI / Minha Receita - APIs JSON que espelham os dados
abertos da Receita Federal.

Regra do campo, aprendida em teste real:
    opcao_pelo_simples preenchido (data ou true) -> OPTANTE
    opcao_pelo_simples vazio (null) em cadastro VALIDO -> NAO OPTANTE
    sem cadastro reconhecivel -> falha, nao chute

O vazio so vale como 'nao' quando a fonte devolveu um cadastro de verdade
(CNPJ + razao social/situacao). Sem isso, continua sendo falha.

MEI tambem e optante (SIMEI): opcao_pelo_mei true forca OPTANTE.

ATIVIDADE ECONOMICA (o que esta versao acrescenta)

    O JSON da fonte ja trazia a atividade do CNPJ e o interpretar() a
    descartava. Agora ela tambem vem:

        cnae           4679699
        cnae_descricao "Comercio atacadista de materiais de construcao..."
        secundarios    [(4619200, "..."), ...]
        situacao       "ATIVA"
        abertura       "2019-02-20"

    Serve ao Tipo Atividade da Cadastro Pessoa, que e classificacao do ERP e
    nao vem de consulta nenhuma: sem o CNAE, o app so teria a evidencia do
    CCC, que responde "e contribuinte?" mas nao "de que ramo?".

    A chave do cache continua sendo so o CNPJ, e esta certo: CNAE e situacao
    nao dependem de UF. Registro gravado por versao anterior nao tem esses
    campos e devolve vazio ate expirar - VALIDADE_PADRAO de 7 dias. Para
    adiantar um CNPJ especifico: python simples.py <CNPJ> --forcar

GRAVACAO ATOMICA (defeito corrigido)

    salvar_cache escrevia direto no arquivo. Um desligamento no meio da
    escrita truncava o JSON, o load falhava em silencio no except e TODO o
    cache se perdia. Agora escreve em .tmp e faz os.replace, como o
    sintegra.py ja fazia. Uma trava protege arquivo e dicionario.

    O CNAE tornou isso mais grave: perdido o cache, perde-se tambem a
    atividade de todos os CNPJ, e a sugestao de Tipo Atividade some ate cada
    um ser reconsultado.

DIAGNOSTICO
    python simples.py --teste 56899585000188
    python simples.py --bruto 56899585000188
    python simples.py 56899585000188
    python simples.py 56899585000188 --forcar
    python simples.py --cache
"""

import json
import os
import re
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

FONTES_JSON = [
    ("brasilapi", "https://brasilapi.com.br/api/cnpj/v1/%s"),
    ("minhareceita", "https://minhareceita.org/%s"),
]

PORTAL = (
    "https://www8.receita.fazenda.gov.br/SimplesNacional/"
    "aplicacoes/ATBHE/consultaoptantes.app"
)

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

CACHE = Path("dados") / "cache_simples.json"
VALIDADE_PADRAO = 7
INTERVALO_MINIMO = 1.5

# uma trava por processo: protege o dicionario e a escrita do arquivo
_TRAVA = threading.RLock()

CAMPOS_INTERESSE = (
    "cnpj",
    "razao_social",
    "nome_fantasia",
    "descricao_situacao_cadastral",
    "situacao_cadastral",
    "data_situacao_cadastral",
    "data_inicio_atividade",
    "cnae_fiscal",
    "cnae_fiscal_descricao",
    "cnaes_secundarios",
    "opcao_pelo_simples",
    "data_opcao_pelo_simples",
    "data_exclusao_do_simples",
    "opcao_pelo_mei",
)

_ultima_chamada = 0.0


def so_digitos(valor):
    """Digitos de um valor, aceitando texto OU numero.

    A fonte devolve cnae_fiscal como inteiro (4679699) e cnpj como texto
    ('32835031000159'). A versao anterior fazia re.sub() direto e levantava
    TypeError no primeiro inteiro. O float e convertido antes para nao virar
    '4679699.0' e depois '46796990'.
    """
    if valor is None or isinstance(valor, bool):
        return ""
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)
    return re.sub(r"\D", "", str(valor))


def sem_acento(valor):
    return unicodedata.normalize("NFKD", valor or "").encode("ascii", "ignore").decode()


# ---------------------------------------------------------------- modelo --
@dataclass
class Simples:
    cnpj: str = ""
    status: str = "falha"  # optante | nao_optante | falha
    desde: str = ""
    excluido_em: str = ""
    mei: str = ""
    fonte: str = ""
    motivo: str = ""
    quando: str = ""

    # --- atividade economica ---
    razao: str = ""
    fantasia: str = ""
    cnae: str = ""
    cnae_descricao: str = ""
    secundarios: list = field(default_factory=list)
    situacao: str = ""
    abertura: str = ""

    @property
    def respondida(self):
        return self.status in ("optante", "nao_optante")

    @property
    def rotulo(self):
        return {"optante": "OPTANTE", "nao_optante": "NAO", "falha": "?"}.get(
            self.status, "?"
        )

    @property
    def detalhe(self):
        partes = []
        if self.desde:
            partes.append("desde %s" % self.desde)
        if self.excluido_em:
            partes.append("exclusao em %s" % self.excluido_em)
        if self.mei == "SIM":
            partes.append("MEI")
        if self.cnae:
            partes.append("CNAE %s" % self.cnae)
        if self.fonte:
            partes.append("fonte %s" % self.fonte)
        if self.motivo:
            partes.append(self.motivo[:90])
        return "; ".join(partes)

    @property
    def tem_atividade(self):
        """A fonte devolveu CNAE? Sem isso a sugestao de tipo nao existe."""
        return bool(so_digitos(self.cnae))


# ----------------------------------------------------- normalizacao ------
def _valor(dados, *nomes):
    mapa = {str(k).lower(): v for k, v in dados.items()}
    for nome in nomes:
        if nome.lower() in mapa:
            return mapa[nome.lower()]
    return None


def _texto(valor):
    if valor is None:
        return ""
    return str(valor).strip()


def _booleano(valor):
    if isinstance(valor, bool):
        return valor
    texto = sem_acento(_texto(valor)).upper()
    if texto in ("S", "SIM", "TRUE", "1", "OPTANTE"):
        return True
    if texto in ("N", "NAO", "FALSE", "0"):
        return False
    return None


def _dataish(valor):
    """Data em formato ISO ou brasileiro - a fonte usa data para 'optante'."""
    texto = _texto(valor)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", texto):
        return texto
    if re.fullmatch(r"\d{2}/\d{2}/\d{4}", texto):
        return texto
    return ""


def _secundarios(dados):
    """[(codigo, descricao)] do JSON. Tolerante a formato e a ausencia."""
    bruto = _valor(dados, "cnaes_secundarios", "atividades_secundarias")
    if not isinstance(bruto, list):
        return []
    saida = []
    for item in bruto:
        if not isinstance(item, dict):
            continue
        codigo = so_digitos(_valor(item, "codigo", "code", "cnae"))
        descricao = _texto(_valor(item, "descricao", "description", "text"))
        if codigo or descricao:
            saida.append((codigo, descricao))
    return saida


def tem_cadastro(dados):
    """Cadastro de verdade: identificacao + razao ou situacao."""
    if not isinstance(dados, dict):
        return False
    if not _valor(dados, "cnpj"):
        return False
    return bool(
        _valor(
            dados,
            "razao_social",
            "nome_fantasia",
            "descricao_situacao_cadastral",
            "situacao_cadastral",
        )
    )


def interpretar(dados, cnpj, fonte):
    """Le o JSON e devolve Simples. None = resposta em formato inesperado."""
    if not isinstance(dados, dict):
        return None

    valido = tem_cadastro(dados)
    mensagem = _valor(dados, "message", "erro", "error")
    if mensagem and not valido:
        return Simples(
            cnpj=cnpj,
            status="falha",
            fonte=fonte,
            motivo="fonte respondeu: %s" % _texto(mensagem)[:100],
        )

    bruto = _valor(
        dados, "opcao_pelo_simples", "optanteSimples", "optante_simples", "simples"
    )
    desde = _texto(
        _valor(dados, "data_opcao_pelo_simples", "data_opcao_simples", "dataOpcao")
    )
    excluido = _texto(
        _valor(
            dados, "data_exclusao_do_simples", "data_exclusao_simples", "dataExclusao"
        )
    )
    mei = _booleano(_valor(dados, "opcao_pelo_mei", "optanteMei", "optante_mei"))

    if not desde:
        desde = _dataish(bruto)

    # --- atividade: vinha no JSON e era descartada ---
    razao = _texto(_valor(dados, "razao_social"))
    fantasia = _texto(_valor(dados, "nome_fantasia"))
    cnae = so_digitos(_valor(dados, "cnae_fiscal", "cnae_fiscal_principal", "cnae"))
    cnae_descricao = _texto(
        _valor(dados, "cnae_fiscal_descricao", "cnae_descricao", "atividade_principal")
    )
    situacao = _texto(
        _valor(dados, "descricao_situacao_cadastral", "situacao_cadastral")
    )
    abertura = _texto(
        _valor(dados, "data_inicio_atividade", "data_abertura", "abertura")
    )
    secundarios = _secundarios(dados)

    marca = _booleano(bruto)
    if marca is None and desde:
        marca = True
    if marca is None and mei:
        marca = True

    anotacao = ""
    if marca is None:
        if valido:
            # cadastro lido, campo vazio: a fonte so preenche quando optante
            marca = False
            anotacao = "campo opcao_pelo_simples vazio na fonte"
        else:
            return Simples(
                cnpj=cnpj,
                status="falha",
                fonte=fonte,
                motivo="JSON sem cadastro nem indicador de Simples",
            )

    return Simples(
        cnpj=cnpj,
        status="optante" if marca else "nao_optante",
        desde=desde if marca else "",
        excluido_em=excluido,
        mei="SIM" if mei else ("NAO" if mei is False else ""),
        fonte=fonte,
        motivo=anotacao,
        razao=razao,
        fantasia=fantasia,
        cnae=cnae,
        cnae_descricao=cnae_descricao,
        secundarios=secundarios,
        situacao=situacao,
        abertura=abertura,
    )


# ------------------------------------------------------------- http ------
def _http(url, dados=None, timeout=20):
    """Devolve (texto, codigo, erro). erro vazio = sucesso."""
    base = {
        "User-Agent": UA,
        "Accept": "application/json, text/html, */*",
        "Accept-Language": "pt-BR,pt;q=0.9",
    }
    if dados is not None:
        base["Content-Type"] = "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=dados, headers=base)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", "replace"), resp.status, ""
    except urllib.error.HTTPError as exc:
        corpo = ""
        try:
            corpo = exc.read().decode("utf-8", "replace")[:600]
        except Exception:
            pass
        return corpo, exc.code, "HTTP %s" % exc.code
    except urllib.error.URLError as exc:
        return "", 0, "rede: %s" % (exc.reason,)
    except Exception as exc:
        return "", 0, "%s: %s" % (type(exc).__name__, exc)


def _esperar():
    global _ultima_chamada
    if _ultima_chamada:
        falta = INTERVALO_MINIMO - (time.monotonic() - _ultima_chamada)
        if falta > 0:
            time.sleep(falta)
    _ultima_chamada = time.monotonic()


def _dica(codigo):
    if codigo == 404:
        return "CNPJ nao encontrado na fonte"
    if codigo == 429:
        return "limite de requisicoes (429) - aguarde um minuto"
    if codigo in (401, 403):
        return "fonte exigiu autenticacao ou bloqueou (%s)" % codigo
    if codigo >= 500:
        return "fonte fora do ar (%s)" % codigo
    return ""


def _baixar(nome, modelo, cnpj, timeout):
    """Devolve (Simples ou None, texto_bruto ou '', descricao)."""
    url = modelo % cnpj
    _esperar()
    texto, codigo, erro = _http(url, timeout=timeout)
    if erro:
        dica = _dica(codigo) or erro
        return None, "", "%s: %s" % (nome, dica)
    try:
        dados = json.loads(texto)
    except Exception:
        return (
            None,
            texto,
            "%s: resposta nao e JSON (%d caractere(s))" % (nome, len(texto)),
        )
    achado = interpretar(dados, cnpj, nome)
    if achado is None:
        return None, texto, "%s: JSON em formato nao reconhecido" % nome
    estado = achado.rotulo if achado.respondida else "sem informacao"
    if not achado.tem_atividade:
        estado += ", sem CNAE"
    return achado, texto, "%s: %s" % (nome, estado)


# ---------------------------------------------------------------- cache --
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
        if not isinstance(dados, dict):
            return _vazio()
        if not isinstance(dados.get("registros"), dict):
            dados["registros"] = {}
        return dados


def salvar_cache(dados):
    """Gravacao atomica: escreve em .tmp e faz os.replace.

    Antes era CACHE.write_text() direto. Um desligamento no meio da escrita
    truncava o JSON, o load falhava em silencio no except e TODO o cache se
    perdia - inclusive o CNAE, que agora mora aqui.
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


def estado_cache():
    dados = carregar_cache()
    registros = dados["registros"]
    return {
        "gerado": dados.get("gerado") or "",
        "total": len(registros),
        "optantes": sum(1 for r in registros.values() if r.get("status") == "optante"),
        "com_cnae": sum(1 for r in registros.values() if r.get("cnae")),
        "arquivo": str(CACHE),
    }


# ----------------------------------------------------------------- api ----
def _do_registro(cnpj, registro):
    """Simples a partir de uma linha do cache. Campo ausente -> ''.

    Registro gravado por versao anterior nao tem cnae nem situacao. Isso
    devolve vazio, e nao erro: quem chamar ve tem_atividade False e nao
    sugere nada, ate o registro expirar (7 dias) ou ser forcado com --forcar.
    """
    secundarios = []
    for item in registro.get("secundarios") or []:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            secundarios.append((_texto(item[0]), _texto(item[1])))
    return Simples(
        cnpj=cnpj,
        status=registro.get("status", "falha"),
        desde=registro.get("desde", ""),
        excluido_em=registro.get("excluido_em", ""),
        mei=registro.get("mei", ""),
        fonte=registro.get("fonte", "cache"),
        motivo="cache de %s" % registro.get("quando", ""),
        quando=registro.get("quando", ""),
        razao=registro.get("razao", ""),
        fantasia=registro.get("fantasia", ""),
        cnae=registro.get("cnae", ""),
        cnae_descricao=registro.get("cnae_descricao", ""),
        secundarios=secundarios,
        situacao=registro.get("situacao", ""),
        abertura=registro.get("abertura", ""),
    )


def consultar_simples(
    cnpj, validade_dias=VALIDADE_PADRAO, forcar=False, timeout=20, avisar=None
):
    """Consulta se o CNPJ e optante. Cache de 7 dias; falha nao e cacheada."""
    alvo = so_digitos(cnpj).zfill(14)
    if len(alvo) != 14:
        return Simples(cnpj=alvo, status="falha", motivo="CNPJ fora do formato")

    dados = carregar_cache()
    registro = dados["registros"].get(alvo)

    if registro and not forcar:
        quando = registro.get("quando", "")
        try:
            recente = datetime.now() - datetime.fromisoformat(quando) < timedelta(
                days=validade_dias
            )
        except Exception:
            recente = False
        if recente and registro.get("status") in ("optante", "nao_optante"):
            if avisar:
                avisar("simples: %s do cache (%s)" % (alvo, quando))
            return _do_registro(alvo, registro)

    obtido = None
    tentativas = []
    for nome, modelo in FONTES_JSON:
        achado, _, descricao = _baixar(nome, modelo, alvo, timeout)
        tentativas.append(descricao)
        if achado is not None and achado.respondida:
            obtido = achado
            break

    if avisar:
        for linha in tentativas:
            avisar("  " + linha)

    quando = datetime.now().isoformat(timespec="seconds")

    if obtido is None:
        if avisar:
            avisar("simples: %s sem resposta das %d fonte(s)" % (alvo, len(tentativas)))
        return Simples(
            cnpj=alvo,
            status="falha",
            quando=quando,
            motivo="nenhuma fonte respondeu - veja o log",
        )

    obtido.quando = quando
    if avisar:
        avisar("simples: %s -> %s (%s)" % (alvo, obtido.rotulo, obtido.detalhe or "-"))

    dados["registros"][alvo] = {
        "status": obtido.status,
        "desde": obtido.desde,
        "excluido_em": obtido.excluido_em,
        "mei": obtido.mei,
        "fonte": obtido.fonte,
        "quando": quando,
        # --- atividade: sem isto o Tipo Atividade do painel nao tem sugestao ---
        "razao": obtido.razao,
        "fantasia": obtido.fantasia,
        "cnae": obtido.cnae,
        "cnae_descricao": obtido.cnae_descricao,
        "secundarios": obtido.secundarios,
        "situacao": obtido.situacao,
        "abertura": obtido.abertura,
    }
    salvar_cache(dados)
    return obtido


def atividade(cnpj, **kwargs):
    """Atalho: so o que o Tipo Atividade precisa. (cnae, descricao, situacao, obj)

    Devolve o proprio Simples para quem quiser conferir cache e fonte.
    """
    achado = consultar_simples(cnpj, **kwargs)
    return achado.cnae, achado.cnae_descricao, achado.situacao, achado


# ------------------------------------------------------------------ cli --
def _teste(cnpj):
    alvo = so_digitos(cnpj).zfill(14)
    print("CNPJ: %s\n" % alvo)
    print("%-14s %-9s %s" % ("FONTE", "STATUS", "DETALHE"))
    print("-" * 80)
    vencedor = None
    for nome, modelo in FONTES_JSON:
        achado, bruto, descricao = _baixar(nome, modelo, alvo, 20)
        if achado is None:
            print("%-14s %-9s %s" % (nome, "-", descricao))
            print("               bruto: %s" % (bruto[:120] or "(vazio)"))
            continue
        print("%-14s %-9s %s" % (nome, achado.rotulo, achado.detalhe or "-"))
        if achado.respondida and vencedor is None:
            vencedor = achado
    print("-" * 80)
    if vencedor is None:
        print("\nAS FONTES NAO ENTREGARAM O CAMPO.")
        print("Rode --bruto para ver os campos crus:")
        print("  python simples.py --bruto %s" % alvo)
        return
    print("\nRESULTADO")
    print("  optante Simples: %s" % vencedor.rotulo)
    print("  desde:           %s" % (vencedor.desde or "-"))
    print("  exclusao:        %s" % (vencedor.excluido_em or "-"))
    print("  MEI:             %s" % (vencedor.mei or "-"))
    print("  CNPJ:            %s  %s" % (vencedor.cnae or "-", vencedor.cnae_descricao))
    print(
        "  situacao:        %s  desde %s"
        % (vencedor.situacao or "-", vencedor.abertura or "-")
    )
    print("  fonte:           %s" % vencedor.fonte)
    if vencedor.secundarios:
        print("  secundarios:     %d" % len(vencedor.secundarios))
        for codigo, descricao in vencedor.secundarios[:6]:
            print("                   %-9s %s" % (codigo, descricao))


def _bruto(cnpj):
    """Mostra so os campos de interesse, como a fonte devolveu."""
    alvo = so_digitos(cnpj).zfill(14)
    print("CNPJ: %s\n" % alvo)
    for nome, modelo in FONTES_JSON:
        print("=== %s ===" % nome)
        texto, codigo, erro = _http(modelo % alvo, timeout=20)
        if erro:
            print("  erro: %s\n" % erro)
            continue
        try:
            dados = json.loads(texto)
        except Exception:
            print("  nao e JSON: %s\n" % texto[:150])
            continue
        mapa = {str(k).lower(): v for k, v in dados.items()}
        for campo in CAMPOS_INTERESSE:
            if campo in mapa:
                print("  %-32s %r" % (campo, mapa[campo]))
        print("  (chaves no JSON: %d)" % len(mapa))
        print()


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]

    if "--cache" in sys.argv:
        est = estado_cache()
        print("arquivo:   %s" % est["arquivo"])
        print(
            "registros: %d (%d optantes, %d com CNAE)"
            % (est["total"], est["optantes"], est["com_cnae"])
        )
        print("gerado:    %s" % (est["gerado"] or "nunca"))
        return

    if not args:
        print("uso: python simples.py --cache")
        print("     python simples.py --teste <CNPJ>")
        print("     python simples.py --bruto <CNPJ>")
        print("     python simples.py <CNPJ> [--forcar]")
        return

    if "--teste" in sys.argv:
        _teste(args[0])
        return

    if "--bruto" in sys.argv:
        _bruto(args[0])
        return

    achado = consultar_simples(args[0], forcar="--forcar" in sys.argv, avisar=print)
    print()
    print("cnpj:       %s" % achado.cnpj)
    print("status:     %s" % achado.rotulo)
    print("desde:      %s" % (achado.desde or "-"))
    print("exclusao:   %s" % (achado.excluido_em or "-"))
    print("mei:        %s" % (achado.mei or "-"))
    print("razao:      %s" % (achado.razao or "-"))
    print("cnae:       %s" % (achado.cnae or "-"))
    print("atividade:  %s" % (achado.cnae_descricao or "-"))
    print("situacao:   %s" % (achado.situacao or "-"))
    print("abertura:   %s" % (achado.abertura or "-"))
    if achado.secundarios:
        print("secundarios: %d" % len(achado.secundarios))
        for codigo, descricao in achado.secundarios:
            print("             %-9s %s" % (codigo, descricao))
    print("fonte:      %s" % (achado.fonte or "-"))
    if achado.motivo:
        print("motivo:     %s" % achado.motivo)


if __name__ == "__main__":
    main()
