"""Consulta gratuita ao CCC - SEFAZ-BA. Base nacional, sem captcha.

Formulario confirmado por inspecao:
    txtCNPJ        CNPJ
    txtie          Inscricao Estadual
    CmdUF          UF
    CmdSituacao    Situacao
    CmdOrdenacao   Ordenacao
    AplicarFiltro  unico submit valido
    cpf_cnpj       radio (existe apenas rbt_cpf; ausente = CNPJ)

Regras aprendidas em teste real:
    - enviar os tres botoes de submit faz o ASP.NET disparar evento errado
    - um CNPJ pode ter varias I.E.; vale a habilitada

Pausa: aplicada ENTRE requisicoes, nunca antes da primeira, e apenas o
tempo que faltar para completar o intervalo. Uma consulta isolada nao
espera nada; consultas em sequencia continuam educadas com o servidor.

ZERO A ESQUERDA (o que esta versao corrige)

    A pagina do CCC perde o zero a esquerda ao renderizar a coluna de I.E.:
    o campo sai como numero no HTML. Caso real, CNPJ 02.097.677/0001-15:

        HTML do CCC .... '100218849'   (9 digitos)
        I.E. real ...... '0100218849'   (10 digitos, RS)

    Nada no nosso parser cortava. A string chegava com 9 caracteres porque
    o HTML tinha 9. O guardar_html/--html provou isso mostrando a celula
    crua antes de qualquer tratamento.

    Por isso a reconstrucao fica AQUI, na fonte, e nao no painel: e este
    modulo que sabe que o dado pode vir mutilado. Assim todo consumidor
    recebe o valor certo, e nao so a tela.

    A regra so age em valor puramente numerico mais curto que a largura
    da UF. ISENTO, NAO CONTRIBUINTE e produtor rural com prefixo P nunca
    sao tocados: nao ha digito a completar.

Mapeamento de colunas
    O laco que identifica as colunas usava elif, entao o primeiro padrao que
    casava vencia. Se o cabecalho trouxesse "CNPJ" e "Inscricao Estadual" na
    mesma celula, a coluna da I.E. nunca era registrada - e nada dava erro.
    Agora cada coluna e procurada de forma independente, e o indice so e
    gravado quando ainda nao existe.

--html
    Salva o HTML cru da resposta e imprime as celulas com repr(). Existe
    para responder uma pergunta so: o CCC devolve a I.E. com zero a esquerda
    e o parser corta, ou o CCC ja devolve o numero menor?
    O _guardar_amostra nao serve para isso: ele grava apenas quando o layout
    e desconhecido, e um resultado reconhecido nao gera amostra.

Uso:
    python ccc.py --inspecionar
    python ccc.py --html <UF> <CNPJ>
    python ccc.py <UF> <CNPJ>
"""
import re
import time
import unicodedata
import urllib.parse
import urllib.request
from html.parser import HTMLParser

URL = (
    "https://hnfe.sefaz.ba.gov.br/servicos/nfenc/Modulos/Geral/"
    "NFENC_consulta_cadastro_ccc.aspx"
)

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

# Textos que o CCC devolve quando a consulta concluiu e nao ha registro.
# Comparados sem acento e em minusculas.
MARCAS_VAZIO = (
    "nenhum registro",
    "nenhuma empresa",
    "nao encontrad",
    "nao existe",
    "nao retornou dados",
)

# Vocabulario de status_vazio:
#   "ok"                  encontrou I.E.
#   "nao_cadastrado_na_uf" consultou e nao ha registro para CNPJ+UF
#   "indeterminado"        respondeu algo que nao foi possivel interpretar
#   "falha"                nao concluiu (HTTP, DNS, timeout)
STATUS_OK = "ok"
STATUS_VAZIO = "nao_cadastrado_na_uf"
STATUS_INDETERMINADO = "indeterminado"
STATUS_FALHA = "falha"

# Largura conhecida da I.E. por UF, para reconstruir zero a esquerda perdido
# na renderizacao da pagina.
#
# Comeca so com RS, unica UF confirmada em teste real (CNPJ
# 02.097.677/0001-15: HTML traz 9 digitos, a I.E. e 0100218849). Acrescente
# outra UF apenas com um caso concreto conferido: largura chutada inventa
# digito, e digito inventado em cadastro fiscal e pior que digito faltando.
LARGURA_IE = {
    "RS": 10,
}


def sem_acento(valor):
    return unicodedata.normalize("NFKD", valor or "").encode("ascii", "ignore").decode()


def so_ie(valor):
    """So os caracteres uteis de uma I.E.: digitos e letras, sem pontuacao.

    Preserva zero a esquerda de proposito: "0" pertence a 0-9.
    """
    return re.sub(r"[^0-9A-Za-z]", "", valor or "")


def largura_da_ie(uf, ie):
    """Reconstroi o zero a esquerda quando a largura da UF e conhecida.

    So age em valor puramente numerico mais curto que a largura esperada.
    ISENTO, NAO CONTRIBUINTE e produtor rural com prefixo P passam intactos:
    nao ha digito a completar, e preencher ali seria inventar dado.

    Valor MAIOR que a largura tambem passa intacto: e dado estranho, e
    truncar seria pior que mostrar.
    """
    texto = so_ie(ie)
    if not texto or not texto.isdigit():
        return texto
    largura = LARGURA_IE.get((uf or "").strip().upper()[:2])
    if largura and len(texto) < largura:
        return texto.zfill(largura)
    return texto


class _Tabelas(HTMLParser):
    """Extrai todas as tabelas, inclusive as aninhadas, com pilha."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tabelas = []
        self._pilha = []

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t == "table":
            self._pilha.append([])
        elif t == "tr" and self._pilha:
            self._pilha[-1].append([])
        elif t in ("td", "th") and self._pilha and self._pilha[-1]:
            self._pilha[-1][-1].append("")

    def handle_data(self, data):
        if not self._pilha:
            return
        linhas = self._pilha[-1]
        if not linhas or not linhas[-1]:
            return
        linhas[-1][-1] += data

    def handle_endtag(self, tag):
        if tag.lower() == "table" and self._pilha:
            self.tabelas.append(self._pilha.pop())


def _attr(tag, nome):
    for padrao in ('%s="([^"]*)"' % nome, "%s='([^']*)'" % nome):
        achado = re.search(padrao, tag, re.I)
        if achado:
            return achado.group(1)
    return ""


def _limpo(valor):
    return " ".join((valor or "").split())


def campos_do_form(html):
    ocultos, visiveis = {}, {}
    for tag in re.findall(r"<input[^>]*>", html, re.I):
        nome = _attr(tag, "name")
        if not nome:
            continue
        tipo = (_attr(tag, "type") or "text").lower()
        if tipo == "hidden":
            ocultos[nome] = _attr(tag, "value")
        else:
            visiveis[nome] = {
                "tipo": tipo,
                "id": _attr(tag, "id"),
                "valor": _attr(tag, "value"),
                "marcado": bool(re.search(r"\bchecked\b", tag, re.I)),
            }
    return ocultos, visiveis


def selects_do_form(html):
    saida = {}
    for bloco in re.findall(r"<select[^>]*>.*?</select>", html, re.I | re.S):
        abertura = bloco.split(">", 1)[0]
        nome = _attr(abertura, "name")
        if not nome:
            continue
        opcoes = []
        for opt in re.findall(r"<option[^>]*>.*?</option>", bloco, re.I | re.S):
            cabeca = opt.split(">", 1)[0]
            corpo = opt.split(">", 1)[1] if ">" in opt else ""
            opcoes.append(
                {
                    "valor": _attr(cabeca, "value"),
                    "texto": _limpo(re.sub(r"<[^>]+>", " ", corpo)),
                    "selecionado": bool(re.search(r"\bselected\b", cabeca, re.I)),
                }
            )
        escolhido = next(
            (o["valor"] for o in opcoes if o["selecionado"]),
            opcoes[0]["valor"] if opcoes else "",
        )
        saida[nome] = {
            "id": _attr(abertura, "id"),
            "opcoes": opcoes,
            "selecionado": escolhido,
        }
    return saida


def valor_opcao(selects, nome, alvo):
    info = selects.get(nome)
    if not info or not alvo:
        return None
    alvo_n = _limpo(alvo).upper()
    for o in info["opcoes"]:
        if _limpo(o["texto"]).upper() == alvo_n:
            return o["valor"]
    for o in info["opcoes"]:
        if alvo_n in _limpo(o["texto"]).upper():
            return o["valor"]
    return None


def ler_resultado(html, cnpj=None, uf=None):
    parser = _Tabelas()
    parser.feed(html)
    alvo = re.sub(r"\D", "", cnpj or "").zfill(14) if cnpj else ""
    achados = []

    for tabela in parser.tabelas:
        colunas = None
        for linha in tabela:
            celulas = [_limpo(c) for c in linha]
            baixo = [c.lower() for c in celulas]
            junto = " ".join(baixo)

            if "cnpj" in junto and "inscri" in junto:
                colunas = {}
                # Cada coluna e procurada de forma independente, e o indice
                # so e gravado quando ainda nao existe. O elif anterior fazia
                # o primeiro padrao vencer, e uma celula "CNPJ Inscricao
                # Estadual" registrava so o CNPJ - a I.E. sumia em silencio.
                for i, c in enumerate(baixo):
                    if "cnpj" in c and "cnpj" not in colunas:
                        colunas["cnpj"] = i
                    if "inscri" in c and "ie" not in colunas:
                        colunas["ie"] = i
                    if "raz" in c and "razao" not in colunas:
                        colunas["razao"] = i
                    if re.search(r"\buf\b", c) and "uf" not in colunas:
                        colunas["uf"] = i
                    if "situa" in c and "situacao" not in colunas:
                        colunas["situacao"] = i
                continue

            if not colunas:
                continue

            registro = {
                campo: (celulas[i] if i < len(celulas) else "")
                for campo, i in colunas.items()
            }
            if not any(registro.values()):
                continue
            cnpj_linha = re.sub(r"\D", "", registro.get("cnpj", ""))
            if alvo and cnpj_linha and cnpj_linha != alvo:
                continue
            if uf and registro.get("uf"):
                if registro["uf"].upper()[:2] != uf.upper()[:2]:
                    continue
            achados.append(registro)
    return achados


class CCC:
    def __init__(self, pausa=1.5, timeout=45):
        self.pausa = pausa
        self.timeout = timeout
        self.cookies = {}
        self.motivo = ""
        self.status_vazio = STATUS_FALHA
        self.ultima_requisicao = 0.0

    # ------------------------------------------------------- pausa --
    def _esperar(self):
        """Espera so o que falta para completar o intervalo.

        A primeira consulta nao espera nada. Se a consulta anterior ja
        levou mais que self.pausa, tambem nao espera. Continua educado
        com o servidor, sem penalizar a primeira chamada.
        """
        if not self.ultima_requisicao:
            return
        falta = self.pausa - (time.monotonic() - self.ultima_requisicao)
        if falta > 0:
            time.sleep(falta)

    def _marcar(self):
        self.ultima_requisicao = time.monotonic()

    # -------------------------------------------------------- http --
    def _abrir(self, url, dados=None):
        req = urllib.request.Request(
            url,
            data=dados,
            headers={
                "User-Agent": UA,
                "Accept": "text/html,application/xhtml+xml",
                "Content-Type": "application/x-www-form-urlencoded",
                "Cookie": "; ".join("%s=%s" % kv for kv in self.cookies.items()),
            },
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            for bruto in resp.headers.get_all("Set-Cookie") or []:
                par = bruto.split(";")[0]
                if "=" in par:
                    nome, valor = par.split("=", 1)
                    self.cookies[nome.strip()] = valor.strip()
            return resp.read().decode("utf-8", "replace")

    def html_formulario(self):
        return self._abrir(URL)

    def _dados(self, html, cnpj, ie, uf, situacao):
        """POST com um unico submit. Varios botoes quebram o ASP.NET."""
        ocultos, _ = campos_do_form(html)
        selects = selects_do_form(html)
        dados = dict(ocultos)
        dados["__EVENTTARGET"] = ""
        dados["__EVENTARGUMENT"] = ""
        dados["txtie"] = so_ie(ie)
        dados["txtCNPJ"] = re.sub(r"\D", "", cnpj or "")
        if uf:
            valor = valor_opcao(selects, "CmdUF", uf)
            if valor is not None:
                dados["CmdUF"] = valor
        if situacao:
            valor = valor_opcao(selects, "CmdSituacao", situacao)
            if valor is not None:
                dados["CmdSituacao"] = valor
        if "CmdOrdenacao" in selects:
            dados["CmdOrdenacao"] = selects["CmdOrdenacao"]["selecionado"]
        dados["AplicarFiltro"] = "Aplicar Filtro"
        return dados

    # --------------------------------------------------- evidencia --
    def _guardar_amostra(self, html, cnpj, uf):
        """Guarda o HTML de layout desconhecido, uma vez por variante.

        Serve para descobrir o texto real que o CCC usa quando nao ha
        registro. Nunca pode derrubar a consulta.
        """
        try:
            import datetime
            import hashlib
            from pathlib import Path

            try:
                from caminhos import pasta_dados

                base = pasta_dados() / "amostras_ccc"
            except Exception:
                base = Path.cwd() / "amostras_ccc"
            base.mkdir(parents=True, exist_ok=True)
            marca = hashlib.sha1(html[:4000].encode("utf-8", "ignore")).hexdigest()[:10]
            destino = base / ("%s_%s_%s.html" % (marca, uf or "XX", (cnpj or "")[-6:]))
            if destino.exists():
                return
            cabecalho = "<!-- %s %s/%s -->\n" % (
                datetime.datetime.now().isoformat(timespec="seconds"),
                uf,
                cnpj,
            )
            destino.write_text(cabecalho + html, encoding="utf-8", errors="replace")
        except Exception:
            pass

    # ---------------------------------------------------- consulta --
    def consultar(self, cnpj=None, ie=None, uf=None, situacao="Todas"):
        if not cnpj and not ie:
            raise ValueError("informe cnpj ou ie")
        # o cliente e unico por sessao: nao herdar estado da chamada anterior
        self.motivo = ""
        self.status_vazio = STATUS_FALHA
        self._esperar()
        try:
            html = self.html_formulario()
            dados = self._dados(html, cnpj, ie, uf, situacao)
            resposta = self._abrir(URL, urllib.parse.urlencode(dados).encode("utf-8"))
        except Exception as exc:
            self.motivo = "erro HTTP: %s" % exc
            self.status_vazio = STATUS_FALHA
            self._marcar()
            return []
        self._marcar()

        linhas = ler_resultado(resposta, cnpj, uf)
        if linhas:
            self.motivo = ""
            self.status_vazio = STATUS_OK
            return linhas

        texto = sem_acento(re.sub(r"<[^>]+>", " ", resposta)).lower()
        if any(sem_acento(m) in texto for m in MARCAS_VAZIO):
            self.motivo = "CCC sem registro para os dados informados"
            self.status_vazio = STATUS_VAZIO
        else:
            self.motivo = "CCC respondeu sem grade de resultado reconhecivel"
            self.status_vazio = STATUS_INDETERMINADO
            self._guardar_amostra(resposta, cnpj, uf)
        return []


def _chave_situacao(texto_situacao):
    from sintegra import Consulta

    return Consulta(uf="", cnpj="", situacao=texto_situacao).situacao_chave


def escolher_inscricao(linhas):
    """Escolhe a I.E. que a SEFAZ aceita.

    Um CNPJ pode ter varias inscricoes no CCC. Vale a habilitada.
    Devolve (registro, aviso). registro None = ambiguidade.
    """
    if not linhas:
        return None, ""
    if len(linhas) == 1:
        return linhas[0], ""
    habilitadas = [
        l for l in linhas if _chave_situacao(l.get("situacao")) == "habilitado"
    ]
    if len(habilitadas) == 1:
        return habilitadas[0], (
            "CNPJ com %d inscricoes no CCC; usada a habilitada" % len(linhas)
        )
    if len(habilitadas) > 1:
        return None, (
            "CNPJ com %d inscricoes habilitadas: conferir qual usar"
            % len(habilitadas)
        )
    return None, ("CNPJ com %d inscricoes e nenhuma habilitada: conferir" % len(linhas))


def fonte_ccc(pausa=1.5):
    """Fonte gratuita: (uf, cnpj) -> Consulta."""
    from sintegra import Consulta

    cliente = CCC(pausa=pausa)

    def consultar(uf, cnpj):
        uf = (uf or "").strip().upper()[:2]
        try:
            linhas = cliente.consultar(cnpj=cnpj, uf=uf)
        except Exception as exc:
            return Consulta(
                uf=uf,
                cnpj=cnpj,
                status=STATUS_FALHA,
                motivo="CCC indisponivel: %s" % exc,
            )
        if not linhas:
            # estado vem do cliente, nao de busca em texto de mensagem
            return Consulta(
                uf=uf,
                cnpj=cnpj,
                status=cliente.status_vazio,
                motivo=cliente.motivo,
            )
        registro, aviso = escolher_inscricao(linhas)
        if registro is None:
            return Consulta(uf=uf, cnpj=cnpj, status="ambiguo", motivo=aviso)

        # A UF do registro manda, porque a I.E. pertence ao estabelecimento.
        uf_registro = (registro.get("uf") or uf).strip().upper()[:2]
        bruta = registro.get("ie") or ""
        pronta = largura_da_ie(uf_registro, bruta)
        if pronta != so_ie(bruta):
            # O CCC perde o zero a esquerda na renderizacao. Registrar no
            # motivo deixa rastro de que o valor foi reconstruido, e nao lido.
            extra = "zero a esquerda reconstruido (%s -> %s, %s)" % (
                so_ie(bruta),
                pronta,
                uf_registro,
            )
            aviso = "%s; %s" % (aviso, extra) if aviso else extra

        return Consulta(
            uf=uf_registro,
            cnpj=re.sub(r"\D", "", registro.get("cnpj") or cnpj).zfill(14),
            status=STATUS_OK,
            ie=pronta,
            razao=_limpo(registro.get("razao")),
            situacao=_limpo(registro.get("situacao")),
            motivo=aviso,
        )

    # expoe o cliente: permite reaproveitar sessao/cookies e inspecionar
    # o estado. Inofensivo quando nada externo le esse atributo.
    consultar.cliente = cliente
    return consultar


def guardar_html(uf, cnpj, destino=None):
    """Salva o HTML cru da resposta e mostra as celulas como vieram.

    Existe para responder uma pergunta so: o CCC devolve a I.E. com zero a
    esquerda e o parser corta, ou o CCC ja devolve o numero menor?

    O _guardar_amostra nao serve para isso: ele grava apenas quando o layout
    e desconhecido, e um resultado reconhecido nao gera amostra.

    O repr e o ponto central: print de string nao mostra espaco nem zero a
    esquerda, e e exatamente isso que se quer ver.
    """
    from pathlib import Path

    cliente = CCC()
    html = cliente.html_formulario()
    dados = cliente._dados(html, cnpj, None, uf, "Todas")
    resposta = cliente._abrir(URL, urllib.parse.urlencode(dados).encode("utf-8"))

    alvo = Path(destino or ("resposta_ccc_%s_%s.html" % (uf, cnpj)))
    alvo.write_text(resposta, encoding="utf-8", errors="replace")
    print("html salvo: %s (%d bytes)" % (alvo, len(resposta)))

    parser = _Tabelas()
    parser.feed(resposta)
    print("\ncelulas cruas, com repr:")
    for n, tabela in enumerate(parser.tabelas):
        print("\ntabela %d: %d linha(s)" % (n, len(tabela)))
        for linha in tabela:
            print("   %r" % [_limpo(c) for c in linha])

    print()
    print("O que o parser entrega, por linha:")
    for reg in ler_resultado(resposta, cnpj, uf):
        bruta = so_ie(reg.get("ie"))
        pronta = largura_da_ie(reg.get("uf") or uf, reg.get("ie"))
        print(
            "   CNPJ %-18s IE bruta %-12r -> entregue %r"
            % (reg.get("cnpj", "-"), bruta, pronta)
        )

    print()
    print("Leitura:")
    print("  IE bruta com 10 digitos e a versao final igual -> nada a reconstruir")
    print("  IE bruta com 9 digitos e entregue com 10       -> zero reconstruido")
    print("  IE bruta com razao social                     -> coluna desalinhada")
    print()
    print("Larguras conhecidas hoje: %s" % (LARGURA_IE or "(nenhuma)"))


def inspecionar():
    cliente = CCC()
    html = cliente.html_formulario()
    ocultos, visiveis = campos_do_form(html)
    selects = selects_do_form(html)
    print("URL: %s\n" % URL)
    print("ocultos: %s\n" % ", ".join(sorted(ocultos)))
    print("campos visiveis:")
    for nome, info in visiveis.items():
        print(
            "  %-18s id=%-18s tipo=%-8s valor=%-14s %s"
            % (
                nome,
                info["id"],
                info["tipo"],
                info["valor"][:14],
                "(marcado)" if info["marcado"] else "",
            )
        )
    print("\nselects:")
    for nome, info in selects.items():
        print("  %s  (selecionado=%r)" % (nome, info["selecionado"]))
        for o in info["opcoes"][:30]:
            print("     value=%-8r %s" % (o["valor"], o["texto"]))


def main():
    import sys

    if len(sys.argv) > 1 and sys.argv[1] == "--inspecionar":
        inspecionar()
        return
    if len(sys.argv) > 3 and sys.argv[1] == "--html":
        guardar_html(sys.argv[2], sys.argv[3])
        return
    if len(sys.argv) < 3:
        print("uso: python ccc.py --inspecionar")
        print("     python ccc.py --html <UF> <CNPJ>")
        print("     python ccc.py <UF> <CNPJ>")
        return

    uf, cnpj = sys.argv[1], sys.argv[2]
    cliente = CCC()
    linhas = cliente.consultar(cnpj=cnpj, uf=uf)
    if not linhas:
        print("sem resultado [%s]: %s" % (cliente.status_vazio, cliente.motivo))
        return

    # mostra a celula crua e o valor reconstruido, lado a lado
    for reg in linhas:
        bruta = so_ie(reg.get("ie"))
        pronta = largura_da_ie(reg.get("uf") or uf, reg.get("ie"))
        marca = "" if pronta == bruta else "   <- zero reconstruido"
        print(
            "CNPJ %s | IE %s -> %s | %s | %s | %s%s"
            % (
                reg.get("cnpj", "-"),
                repr(bruta),
                repr(pronta),
                reg.get("uf", "-"),
                reg.get("razao", "-"),
                reg.get("situacao", "-"),
                marca,
            )
        )

    registro, aviso = escolher_inscricao(linhas)
    print()
    if registro is None:
        print("AMBIGUO: %s" % aviso)
    else:
        final = largura_da_ie(
            registro.get("uf") or uf, registro.get("ie")
        )
        print("escolhida: IE %s (%s)" % (repr(final), registro.get("situacao", "-")))
        if aviso:
            print("aviso: %s" % aviso)


if __name__ == "__main__":
    main()