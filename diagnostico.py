# -*- coding: utf-8 -*-
"""
diagnostico.py - teste de rede e consulta por CNPJ.
Independente de Cadastro.exe, mapa.json, login e da tela do painel.

    python diagnostico.py                                 janela
    python diagnostico.py --cli 39674645000145 SP         console
    python diagnostico.py --host hnfe.sefaz.ba.gov.br     testa um host
    python diagnostico.py --diagnostico                   flag usada pelo painel

Caminho testado, e nao so o host:
    A primeira versao descobria a URL nos .py e jogava o path fora, testando
    sempre https://host/. A raiz do portal da SEFAZ-BA responde 503 por
    desenho, enquanto o formulario do CCC funciona. Resultado: o diagnostico
    anunciava o CCC como "respondeu" (requests nao levanta excecao em 5xx) e
    o rodape dizia "concluido sem falhas" num dia em que a home estava fora.
    Agora cada host e testado no caminho que o app usa de verdade.

Classificacao do HTTP:
    <400  ok
    4xx   alcancavel: o servidor respondeu, o caminho pode exigir parametro
    5xx   degradado: o servico esta indisponivel NESTE caminho
    sem resposta / certificado recusado = falha
"""

from __future__ import annotations

import importlib
import inspect
import os
import queue
import re
import socket
import ssl
import sys
import threading
import tkinter as tk
import traceback
from datetime import datetime
from pathlib import Path
from tkinter import ttk

import tema

# ------------------------------------------------------------------ AJUSTES
MODULO_CONSULTA = "sintegra"
CLASSE_CONSULTA = "Sintegra"
METODO_CONSULTA = "consultar"
TIMEOUT = 10
MASCARAR_CNPJ = True

# Segunda tela compacta: menor que a do painel, e limitada pela tela.
LARGURA, ALTURA = 700, 430
MIN_LARGURA, MIN_ALTURA = 560, 340
FONTE_ASSINATURA = 7

UFS = [
    "AC",
    "AL",
    "AP",
    "AM",
    "BA",
    "CE",
    "DF",
    "ES",
    "GO",
    "MA",
    "MT",
    "MS",
    "MG",
    "PA",
    "PB",
    "PR",
    "PE",
    "PI",
    "RJ",
    "RN",
    "RS",
    "RO",
    "RR",
    "SC",
    "SP",
    "SE",
    "TO",
]

NOMES_DOC = ("cnpj", "ie", "inscricao", "documento", "numero", "doc")
NOMES_UF = ("uf", "estado", "unidade_federativa", "sigla")
NOMES_CERT = ("ignor", "ssl", "cert", "verif", "insecure", "validate")
NOMES_FONTE = ("fonte", "provedor")

# classificacao do teste de HTTP
STATUS_OK = "ok"
STATUS_ALCANCAVEL = "alcancavel"
STATUS_DEGRADADO = "degradado"
STATUS_FORA = "fora"

UA = "VerificadorIE-diagnostico"

# Hosts conhecidos, usados quando nao ha .py para raspar (build congelado,
# por exemplo). O caminho do CCC e o do formulario, nao da home.
HOSTS_CONHECIDOS = [
    (
        "hnfe.sefaz.ba.gov.br",
        "/servicos/nfenc/Modulos/Geral/NFENC_consulta_cadastro_ccc.aspx",
    ),
    ("brasilapi.com.br", "/api/cnpj/v1/"),
    ("minhareceita.org", "/"),
    ("www8.receita.fazenda.gov.br", "/SimplesNacional/"),
]

# --------------------------------------------------- store do sistema (SSL)
# MUITO IMPORTANTE: isto roda antes de qualquer requests/urllib3.
# O Python ja le o store do Windows pelo modulo ssl; o requests nao, porque
# usa o certifi. O truststore alinha os dois. Sem ele, CAs brasileiras
# (ICP-Brasil) falham no requests mesmo com a rede perfeita.
_TRUSTSTORE = False
_TRUSTSTORE_ERRO = ""
try:
    import truststore

    truststore.inject_into_ssl()
    _TRUSTSTORE = True
except ImportError:
    _TRUSTSTORE_ERRO = "nao instalado (pip install truststore)"
except Exception as e:
    _TRUSTSTORE_ERRO = "%s: %s" % (type(e).__name__, e)


# ------------------------------------------------------------------ pastas
def pasta_base():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def pasta_dados():
    """A pasta dados do app, nao uma paralela.

    Se caminhos.py existir, usa a dele: o app ancora o projeto por la, e uma
    segunda implementacao pode divergir (cwd diferente, app congelado), com o
    log indo para um lado e o cache para o outro. Sem caminhos.py, calcula a
    partir deste arquivo, que e o mais confiavel que existe aqui.
    """
    try:
        from caminhos import pasta_dados as pasta_do_app

        d = Path(pasta_do_app())
    except Exception:
        d = pasta_base() / "dados"
    try:
        d.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    return d


# --------------------------------------------------------------------- CNPJ
def normalizar_cnpj(texto):
    d = re.sub(r"\D", "", texto or "")
    if len(d) != 14:
        raise ValueError("CNPJ precisa ter 14 digitos.")
    if len(set(d)) == 1:
        raise ValueError("CNPJ invalido: todos os digitos iguais.")

    def dv(base, pesos):
        s = sum(int(a) * b for a, b in zip(base, pesos))
        r = s % 11
        return "0" if r < 2 else str(11 - r)

    if dv(d[:12], [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]) != d[12]:
        raise ValueError("CNPJ invalido: 1o digito verificador nao confere.")
    if dv(d[:13], [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]) != d[13]:
        raise ValueError("CNPJ invalido: 2o digito verificador nao confere.")
    return d


def formatar_cnpj(d):
    return "%s.%s.%s/%s-%s" % (d[:2], d[2:5], d[5:8], d[8:12], d[12:])


def mascarar(d):
    if MASCARAR_CNPJ:
        return "%s.%s.%s/****-%s" % (d[:2], d[2:5], d[5:8], d[12:])
    return formatar_cnpj(d)


# ------------------------------------------------------------------ sessao
def nova_sessao(ignorar_certificado=False):
    import requests

    s = requests.Session()
    s.trust_env = True
    s.headers["User-Agent"] = UA
    if ignorar_certificado:
        s.verify = False
        try:
            from urllib3.exceptions import InsecureRequestWarning

            requests.packages.urllib3.disable_warnings(InsecureRequestWarning)
        except Exception:
            pass
    elif not _TRUSTSTORE:
        try:
            import certifi

            s.verify = certifi.where()
        except Exception:
            pass
    return s


# ------------------------------------------------------------------- hosts
def arquivo_hosts():
    return pasta_dados() / "hosts_rede.txt"


def _host_de(texto):
    """Aceita 'host', 'host/caminho' ou 'https://host/caminho' e devolve o host."""
    t = re.sub(r"^https?://", "", (texto or "").strip(), flags=re.I)
    t = t.split("#")[0].split("?")[0].strip(".,;")
    return t.split("/")[0].split(":")[0].strip().lower()


def hosts_salvos():
    arq = arquivo_hosts()
    if not arq.exists():
        return []
    try:
        texto = arq.read_text(encoding="utf-8")
    except OSError:
        return []
    return [
        l.strip()
        for l in texto.splitlines()
        if l.strip() and not l.strip().startswith("#")
    ]


def salvar_hosts(hosts):
    try:
        arq = arquivo_hosts()
        atuais = {_host_de(h) for h in hosts_salvos()}
        novos = []
        for bruto in hosts:
            limpo = (bruto or "").strip()
            chave = _host_de(limpo)
            if chave and chave not in atuais:
                atuais.add(chave)
                novos.append(limpo)
        if not novos:
            return
        with open(arq, "a", encoding="utf-8") as f:
            if arq.stat().st_size == 0:
                f.write("# hosts testados pelo diagnostico de rede\n")
            for h in novos:
                f.write(h + "\n")
    except Exception:
        pass


def _separar_host_caminho(texto):
    """(host, caminho). O caminho e preservado: a raiz mente em varios portais."""
    limpo = re.sub(r"^https?://", "", (texto or "").strip(), flags=re.I)
    limpo = limpo.split("#")[0].split("?")[0].strip(".,;")
    if "/" in limpo:
        host, _, resto = limpo.partition("/")
        caminho = "/" + resto
    else:
        host, caminho = limpo, "/"
    host = host.split(":")[0].strip().lower()
    return host, caminho or "/"


def hosts_do_projeto(pasta):
    """[(host, caminho)] descobertos nos .py do projeto, mais os salvos.

    Antes devolvia so o host e o teste montava https://host/. O path que o app
    usa era jogado fora, e a raiz do portal da SEFAZ responde 503 por desenho.
    """
    alvos = {}

    def guardar(host, caminho):
        if not host or "localhost" in host or "127.0.0.1" in host:
            return
        if host not in alvos or len(caminho) > len(alvos[host]):
            alvos[host] = caminho

    for arq in Path(pasta).glob("*.py"):
        if arq.name == "diagnostico.py":
            continue
        try:
            texto = arq.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for url in re.findall(r"https?://[^\s\"'\)<>\]]+", texto):
            guardar(*_separar_host_caminho(url))

    for bruto in hosts_salvos():
        guardar(*_separar_host_caminho(bruto))

    # sem .py (build congelado), estes garantem o caminho certo do CCC
    for host, caminho in HOSTS_CONHECIDOS:
        guardar(host, caminho)

    return sorted(alvos.items())


def _proxy_do_windows():
    try:
        import winreg

        chave = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Internet Settings",
        )
        if not winreg.QueryValueEx(chave, "ProxyEnable")[0]:
            return None
        return winreg.QueryValueEx(chave, "ProxyServer")[0]
    except Exception:
        return None


# ------------------------------------------------------------------ testes
def testar_dns(host):
    try:
        return {"ip": socket.gethostbyname(host)}
    except OSError as e:
        return {"falha": "DNS nao resolveu (%s)" % (e.strerror or e)}


def testar_tcp(host, porta=443):
    try:
        with socket.create_connection((host, porta), timeout=TIMEOUT):
            return {"ok": True}
    except OSError as e:
        return {"falha": "porta %d nao respondeu (%s)" % (porta, e.strerror or e)}


def testar_tls(host):
    try:
        with socket.create_connection((host, 443), timeout=TIMEOUT) as sock:
            ctx = ssl.create_default_context()
            with ctx.wrap_socket(sock, server_hostname=host) as ss:
                cert = ss.getpeercert() or {}
                emissor = dict(x[0] for x in cert.get("issuer", ()))
                return {
                    "tls": ss.version(),
                    "emissor": emissor.get("organizationName", "desconhecido"),
                    "ate": cert.get("notAfter", "?"),
                }
    except ssl.SSLCertVerificationError as e:
        return {"falha": "certificado nao confiavel: %s" % e.verify_message}
    except ssl.SSLError as e:
        return {"falha": "TLS recusado: %s" % e}
    except OSError as e:
        return {"falha": "TLS falhou (%s)" % (e.strerror or e)}


def _classificar(codigo, certificado):
    """Codigo HTTP -> estado. 5xx e servico indisponivel, nao sucesso."""
    if 500 <= codigo < 600:
        estado = STATUS_DEGRADADO
    elif codigo >= 400:
        estado = STATUS_ALCANCAVEL
    else:
        estado = STATUS_OK
    return {"http": codigo, "certificado": certificado, "estado": estado}


def _http_urllib(url):
    import urllib.error
    import urllib.request

    pedido = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(pedido, timeout=TIMEOUT) as r:
            return _classificar(r.status, "validado (ssl do Python)")
    except urllib.error.HTTPError as exc:
        return _classificar(exc.code, "validado (ssl do Python)")
    except Exception as e:
        return {"falha": "%s: %s" % (type(e).__name__, str(e)[:150])}


def testar_http(host, caminho="/"):
    """GET real, no caminho que o app usa. Diz se a falha e CA, interceptacao
    ou servico indisponivel."""
    url = "https://%s%s" % (host, caminho or "/")
    try:
        import requests
    except ImportError:
        return _http_urllib(url)
    try:
        r = nova_sessao().get(url, timeout=TIMEOUT)
        via = "store do Windows (truststore)" if _TRUSTSTORE else "certifi"
        return _classificar(r.status_code, "validado via " + via)
    except requests.exceptions.ProxyError as e:
        return {"falha": "proxy recusou: %s" % str(e)[:150]}
    except requests.exceptions.Timeout:
        return {"falha": "timeout no HTTP (%ds)" % TIMEOUT}
    except Exception as e:
        texto = str(e)
        if "SSL" not in texto and "certificate" not in texto.lower():
            return {"falha": "%s: %s" % (type(e).__name__, texto[:150])}
    try:
        nova_sessao(ignorar_certificado=True).get(url, timeout=TIMEOUT)
    except Exception:
        return {"falha": "nao respondeu nem sem verificacao - nao e o certificado"}
    # o requests recusou. o Python (ssl) confia? ele le o store do Windows.
    try:
        with socket.create_connection((host, 443), timeout=TIMEOUT) as sock:
            ctx = ssl.create_default_context()
            ctx.wrap_socket(sock, server_hostname=host)
        windows_confia = True
    except Exception:
        windows_confia = False
    if windows_confia:
        dica = (
            "truststore ja esta ativo - reinicie o terminal para valer"
            if _TRUSTSTORE
            else "corrija com: pip install truststore"
        )
        return {
            "falha": "CA AUSENTE NO CERTIFI: o store do Windows confia nesta "
            "cadeia, o certifi nao. NAO e interceptacao. " + dica
        }
    return {
        "falha": "CERTIFICADO INTERCEPTADO: o Windows tambem rejeita. Proxy de "
        "inspecao TLS ou CA da empresa fora do store do sistema."
    }


def testar_host(host, caminho, log):
    alvo = host if caminho in ("", "/") else "%s%s" % (host, caminho)
    log("== %s" % alvo)
    r = testar_dns(host)
    if "falha" in r:
        log("   DNS      FALHOU - %s" % r["falha"])
        log("            VPN desconectada, ou o host so existe na rede interna.")
        return False
    log("   DNS      %s" % r["ip"])
    r = testar_tcp(host)
    if "falha" in r:
        log("   TCP 443  FALHOU - %s" % r["falha"])
        log("            Firewall ou proxy corporativo. Precisa liberacao de TI.")
        return False
    log("   TCP 443  ok")
    r = testar_tls(host)
    if "falha" in r:
        log("   TLS      FALHOU - %s" % r["falha"])
    else:
        log("   TLS      %s | ate %s | emissor %s" % (r["tls"], r["ate"], r["emissor"]))
    r = testar_http(host, caminho)
    if "falha" in r:
        log("   HTTP     FALHOU - %s" % r["falha"])
        return False
    estado = r.get("estado", STATUS_OK)
    if estado == STATUS_DEGRADADO:
        log("   HTTP     %s - servico indisponivel NESTE caminho" % r["http"])
        log("            A pagina que o app usa respondeu 5xx. Nao e a VPN.")
        return False
    if estado == STATUS_ALCANCAVEL:
        log(
            "   HTTP     %s - respondeu, mas recusou o caminho (%s)"
            % (r["http"], r["certificado"])
        )
        log("            O servidor esta no ar. Pode faltar parametro na URL.")
        return True
    log("   HTTP     %s - respondeu (%s)" % (r["http"], r["certificado"]))
    return True


# ----------------------------------------------------------------- consulta
def _fonte_ccc():
    """A fonte que o app usa: fonte_cache() devolve consultar(uf, cnpj).
    forcar=True ignora o cache e vai ao CCC ao vivo, que e o que um
    diagnostico de rede precisa medir.
    """
    try:
        from fonte_cache import fonte_cache
    except Exception as exc:
        print("   [fonte] nao importou fonte_cache: %s: %s" % (type(exc).__name__, exc))
        return None
    try:
        return fonte_cache(forcar=True)
    except Exception as exc:
        print("   [fonte] fonte_cache() falhou: %s: %s" % (type(exc).__name__, exc))
        return None


def _kwargs_da_assinatura(funcao, cnpj, uf, ignorar, fonte=None):
    try:
        params = inspect.signature(funcao).parameters
    except (ValueError, TypeError):
        return None, []
    kwargs, faltando, tem_doc = {}, [], False
    for nome, p in params.items():
        if nome in ("self", "cls"):
            continue
        if p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD):
            continue
        baixo = nome.lower()
        eh_caminho = any(t in baixo for t in ("path", "arquivo", "caminho", "pem"))
        if any(n in baixo for n in NOMES_DOC):
            kwargs[nome] = cnpj
            tem_doc = True
        elif any(n in baixo for n in NOMES_UF):
            kwargs[nome] = uf
        elif any(n in baixo for n in NOMES_FONTE):
            if fonte is None:
                faltando.append(nome)
            else:
                kwargs[nome] = fonte
        elif not eh_caminho and any(t in baixo for t in NOMES_CERT):
            kwargs[nome] = ignorar
        elif p.default is p.empty:
            faltando.append(nome)
    return (kwargs or None), faltando


def _criar_instancia(classe, cnpj, uf, ignorar_certificado):
    nome = classe.__name__
    fonte = _fonte_ccc()
    if fonte is None:
        return None, (
            "fonte de consulta indisponivel: o diagnostico nao "
            "conseguiu criar a fonte via fonte_cache."
        )
    tentativas = [
        {"fonte": fonte, "usar_cache": False},
        {"fonte": fonte},
        {"cnpj": cnpj, "uf": uf},
        {"ie": cnpj, "uf": uf},
        {},
    ]
    for kw in tentativas:
        try:
            return classe(**kw), None
        except TypeError:
            continue
        except Exception as e:
            return None, "%s() falhou: %s: %s" % (nome, type(e).__name__, e)
    kwargs, faltando = _kwargs_da_assinatura(
        classe.__init__, cnpj, uf, ignorar_certificado, fonte
    )
    if faltando:
        return None, (
            "%s.__init__ exige parametro que o diagnostico nao sabe "
            "preencher: %s" % (nome, ", ".join(faltando))
        )
    if kwargs:
        try:
            return classe(**kwargs), None
        except Exception as e:
            return None, "%s(%s) falhou: %s: %s" % (
                nome,
                ", ".join(kwargs),
                type(e).__name__,
                e,
            )
    return None, "nao consegui instanciar %s com nenhuma assinatura conhecida" % nome


def consultar_pelo_codigo(cnpj, uf, ignorar_certificado=False):
    if ignorar_certificado and not _TRUSTSTORE:
        ssl._create_default_https_context = ssl._create_unverified_context
    try:
        mod = importlib.import_module(MODULO_CONSULTA)
    except Exception as e:
        return "nao importou %s: %s: %s" % (
            MODULO_CONSULTA,
            type(e).__name__,
            e,
        ), False
    classe = getattr(mod, CLASSE_CONSULTA, None)
    if classe is None:
        disponiveis = [n for n in dir(mod) if n[:1].isupper()]
        return (
            "%s nao existe em %s.py. Classes no modulo: %s. Ajuste o bloco AJUSTES."
            % (CLASSE_CONSULTA, MODULO_CONSULTA, ", ".join(disponiveis) or "nenhuma")
        ), False
    inst, erro = _criar_instancia(classe, cnpj, uf, ignorar_certificado)
    if inst is None:
        return erro, False
    metodo = getattr(inst, METODO_CONSULTA, None)
    if not callable(metodo):
        publicos = [
            n for n in dir(inst) if not n.startswith("_") and callable(getattr(inst, n))
        ]
        return (
            "metodo %s nao existe em %s. Metodos: %s"
            % (METODO_CONSULTA, CLASSE_CONSULTA, ", ".join(publicos[:12]) or "nenhum")
        ), False
    kwargs, faltando = _kwargs_da_assinatura(metodo, cnpj, uf, ignorar_certificado)
    if faltando:
        return (
            "%s.%s exige: %s" % (CLASSE_CONSULTA, METODO_CONSULTA, ", ".join(faltando))
        ), False
    try:
        if kwargs:
            res = metodo(**kwargs)
        else:
            res = metodo(cnpj, uf)
        return "respondeu -> %s" % str(res)[:500], True
    except Exception as e:
        return "erro na consulta: %s: %s" % (type(e).__name__, e), False


def testar_simples(cnpj, log):
    """Consulta o Simples de verdade.

    Os hosts acima provam que brasilapi e minhareceita respondem HTTP; isto
    prova que entregam o campo. Sem esta secao, uma falha de Simples nao
    tinha diagnostico nenhum aqui.
    """
    log("")
    log("== Simples Nacional (consulta real)")
    try:
        from simples import consultar_simples
    except Exception as exc:
        log("   nao importou simples: %s: %s" % (type(exc).__name__, exc))
        return False
    try:
        achado = consultar_simples(
            cnpj, forcar=True, avisar=lambda t: log("   " + str(t))
        )
    except Exception as exc:
        log("   consulta falhou: %s: %s" % (type(exc).__name__, exc))
        return False
    log("   status   %s" % achado.rotulo)
    if achado.detalhe:
        log("   detalhe  %s" % achado.detalhe)
    if achado.respondida:
        return True
    log("   motivo   %s" % (achado.motivo or "sem motivo"))
    log("            Rode: python simples.py --bruto %s" % cnpj)
    return False


# ---------------------------------------------------------------------- log
def gravar_log(texto, cnpj=""):
    """Grava o log. O CNPJ sem mascara fica so aqui: a tela pode ser
    compartilhada, o arquivo e local e serve para achar o caso depois."""
    try:
        caminho = pasta_dados() / "rede.log"
        with open(caminho, "a", encoding="utf-8") as f:
            f.write("\n" + "=" * 60 + "\n")
            f.write("%s\n" % datetime.now().strftime("%d/%m/%Y %H:%M:%S"))
            if cnpj and MASCARAR_CNPJ:
                f.write("cnpj sem mascara: %s\n" % formatar_cnpj(cnpj))
            f.write(texto + "\n")
        return str(caminho)
    except Exception:
        return None


# ------------------------------------------------------------------- janela
class JanelaDiagnostico(tk.Toplevel):
    def __init__(self, pai=None):
        super().__init__(pai)
        # assinatura so no rodape: o titulo aparece na barra de tarefas
        self.title("Diagnostico de rede")
        self.geometry("%dx%d" % (LARGURA, ALTURA))
        self.minsize(MIN_LARGURA, MIN_ALTURA)
        tema.aplicar(self)
        self.fila = queue.Queue()
        self.linhas = []
        self._montar()
        self.bind("<Escape>", lambda _e: self.destroy())
        self.after(60, self._posicionar)
        self.after(120, self._drenar)

    def _posicionar(self):
        largura, altura = tema.medidas(self, LARGURA, ALTURA)
        try:
            self.update_idletasks()
            if self.master is not None and self.master.winfo_viewable():
                x = (
                    self.master.winfo_rootx()
                    + (self.master.winfo_width() - largura) // 2
                )
                y = (
                    self.master.winfo_rooty()
                    + (self.master.winfo_height() - altura) // 2
                )
            else:
                raise RuntimeError
        except Exception:
            x = (self.winfo_screenwidth() - largura) // 2
            y = (self.winfo_screenheight() - altura) // 2
        self.geometry("%dx%d+%d+%d" % (largura, altura, max(0, x), max(0, y)))

    def _montar(self):
        faixa = ttk.Frame(self, style="Faixa.TFrame")
        faixa.pack(fill="x", side="top")
        ttk.Label(
            faixa, text="Diagnostico de rede por CNPJ", style="Faixa.TLabel"
        ).pack(side="left")

        rodape = ttk.Frame(self, style="Rodape.TFrame")
        rodape.pack(fill="x", side="bottom")
        ttk.Label(rodape, text=tema.AUTORA, style="Assinatura.TLabel").pack(side="left")
        ttk.Button(
            rodape, text="Fechar", style="Principal.TButton", command=self.destroy
        ).pack(side="right", padx=8, pady=6)

        topo = ttk.Frame(self, padding=(10, 8, 10, 4))
        topo.pack(fill="x")
        ttk.Label(topo, text="CNPJ").grid(row=0, column=0, sticky="w")
        self.entrada = ttk.Entry(topo, width=20)
        self.entrada.grid(row=0, column=1, padx=(6, 12))
        self.entrada.bind("<Return>", lambda _e: self.iniciar())

        ttk.Label(topo, text="UF").grid(row=0, column=2, sticky="w")
        self.uf = ttk.Combobox(topo, values=UFS, width=4, state="readonly")
        self.uf.set("SP")
        self.uf.grid(row=0, column=3, padx=(6, 12))

        self.btn_colar = ttk.Button(topo, text="Colar", width=8, command=self.colar)
        self.btn_colar.grid(row=0, column=4, padx=(0, 6))
        self.btn_testar = ttk.Button(
            topo,
            text="Testar",
            width=10,
            style="Principal.TButton",
            command=self.iniciar,
        )
        self.btn_testar.grid(row=0, column=5)

        ttk.Label(topo, text="Host extra").grid(
            row=1, column=0, sticky="w", pady=(8, 0)
        )
        self.extra = ttk.Entry(topo, width=42)
        self.extra.grid(
            row=1, column=1, columnspan=4, padx=(6, 12), pady=(8, 0), sticky="we"
        )
        self.btn_copiar = ttk.Button(topo, text="Copiar", width=10, command=self.copiar)
        self.btn_copiar.grid(row=1, column=5, pady=(8, 0))

        self.ignorar = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            topo, text="ignorar certificado do servidor", variable=self.ignorar
        ).grid(row=2, column=1, columnspan=4, sticky="w", pady=(8, 0))

        self.status = ttk.Label(
            self, text="informe um CNPJ e clique em Testar", style="Status.TLabel"
        )
        self.status.pack(fill="x")

        quadro = ttk.Frame(self, padding=(10, 0, 10, 6))
        quadro.pack(fill="both", expand=True)
        self.saida = tk.Text(
            quadro,
            wrap="word",
            font=("Consolas", 9),
            background=tema.BRANCO,
            foreground=tema.TEXTO,
            insertbackground=tema.TEXTO,
            borderwidth=1,
            relief="solid",
            padx=6,
            pady=4,
        )
        rolagem = ttk.Scrollbar(quadro, command=self.saida.yview)
        self.saida.configure(yscrollcommand=rolagem.set)
        self.saida.pack(side="left", fill="both", expand=True)
        rolagem.pack(side="right", fill="y")

    def log(self, texto):
        self.fila.put(str(texto))

    def colar(self):
        try:
            self.entrada.delete(0, "end")
            self.entrada.insert(0, self.clipboard_get().strip())
            self.status.configure(text="CNPJ colado - clique em Testar")
        except tk.TclError:
            self.status.configure(text="nao havia texto na area de transferencia")

    def copiar(self):
        texto = self.saida.get("1.0", "end").strip()
        if not texto:
            return
        self.clipboard_clear()
        self.clipboard_append(texto)
        self.status.configure(text="resultado copiado")

    def _drenar(self):
        try:
            while True:
                item = self.fila.get_nowait()
                if isinstance(item, tuple):
                    if item[0] == "fim":
                        self.btn_testar.configure(state="normal")
                        self.btn_colar.configure(state="normal")
                        self.status.configure(text=item[1])
                    continue
                self.linhas.append(item)
                self.saida.insert("end", item + "\n")
                self.saida.see("end")
        except queue.Empty:
            pass
        self.after(120, self._drenar)

    def iniciar(self):
        try:
            cnpj = normalizar_cnpj(self.entrada.get())
        except ValueError as e:
            self.status.configure(text=str(e))
            return
        uf = (self.uf.get() or "SP").strip().upper()
        extra = self.extra.get().strip()
        ignorar = self.ignorar.get()
        self.btn_testar.configure(state="disabled")
        self.btn_colar.configure(state="disabled")
        self.saida.delete("1.0", "end")
        self.linhas = []
        self.status.configure(text="testando... aguarde")
        threading.Thread(
            target=self._rodar, args=(cnpj, uf, extra, ignorar), daemon=True
        ).start()

    def _rodar(self, cnpj, uf, extra, ignorar_certificado):
        falhou = False
        try:
            if extra:
                novos = [h for h in re.split(r"[,\s]+", extra) if h]
                salvar_hosts(novos)
            self.log("CNPJ " + mascarar(cnpj) + "   UF " + uf)
            self.log("pasta " + str(pasta_base()))
            self.log("")
            self.log("== ambiente")
            if _TRUSTSTORE:
                self.log("   ssl               store do Windows via truststore")
            else:
                self.log("   ssl               certifi (%s)" % _TRUSTSTORE_ERRO)
            proxy = _proxy_do_windows()
            self.log("   proxy do Windows  " + (str(proxy) if proxy else "nenhum"))
            for var in ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY"):
                self.log("   %-17s %s" % (var, os.environ.get(var, "-")))
            try:
                import certifi

                self.log("   certifi           " + certifi.where())
            except Exception:
                self.log("   certifi           NAO INSTALADO")
            self.log(
                "   ignorar cert.     " + ("sim" if ignorar_certificado else "nao")
            )
            self.log("")
            hosts = hosts_do_projeto(pasta_base())
            if not hosts:
                self.log("nenhum host conhecido.")
                self.log("preencha o campo Host extra com o endereco do CCC.")
                falhou = True
            for host, caminho in hosts:
                if not testar_host(host, caminho, self.log):
                    falhou = True
            self.log("")
            self.log("== consulta pelo proprio codigo")
            resultado, ok = consultar_pelo_codigo(cnpj, uf, ignorar_certificado)
            self.log("   " + resultado)
            if not ok:
                falhou = True
            if not testar_simples(cnpj, self.log):
                falhou = True
        except Exception as e:
            falhou = True
            self.log("ERRO: %s" % e)
            self.log(traceback.format_exc())
        finally:
            caminho = gravar_log("\n".join(self.linhas), cnpj)
            if caminho:
                self.log("")
                self.log("log salvo em " + caminho)
            self.fila.put(
                ("fim", "concluido COM FALHAS" if falhou else "concluido sem falhas")
            )


def abrir_diagnostico(pai=None):
    j = JanelaDiagnostico(pai)
    if pai is not None:
        j.transient(pai)
        j.attributes("-topmost", True)
        j.after(600, lambda: j.attributes("-topmost", False))
    j.lift()
    j.focus_force()
    return j


def rodar_standalone():
    raiz = tk.Tk()
    raiz.withdraw()
    janela = abrir_diagnostico(None)
    janela.protocol("WM_DELETE_WINDOW", raiz.destroy)
    raiz.mainloop()


# ------------------------------------------------------------------ console
def _cli():
    args = [a for a in sys.argv[2:] if not a.startswith("--")]
    hosts_arg = []
    for i, a in enumerate(sys.argv):
        if a == "--host" and i + 1 < len(sys.argv):
            hosts_arg.append(sys.argv[i + 1])
    if hosts_arg:
        salvar_hosts(hosts_arg)
        print("hosts a testar: %s\n" % ", ".join(hosts_arg))
    if args:
        cnpj = normalizar_cnpj(args[0])
        uf = args[1].strip().upper() if len(args) > 1 else "SP"
    else:
        cnpj = normalizar_cnpj(input("CNPJ: "))
        uf = (input("UF: ") or "SP").strip().upper()
    print("CNPJ %s  UF %s" % (mascarar(cnpj), uf))
    print(
        "ssl: %s\n"
        % (
            "store do Windows (truststore)"
            if _TRUSTSTORE
            else "certifi (%s)" % _TRUSTSTORE_ERRO
        )
    )
    falhou = False
    for host, caminho in hosts_do_projeto(pasta_base()):
        if not testar_host(host, caminho, lambda t: print(t)):
            falhou = True
    print("\nconsulta:")
    msg, ok = consultar_pelo_codigo(cnpj, uf)
    print("   " + msg)
    if not ok:
        falhou = True
    if not testar_simples(cnpj, lambda t: print(t)):
        falhou = True
    print("\n%s" % ("COM FALHAS" if falhou else "sem falhas"))


if __name__ == "__main__":
    if "--cli" in sys.argv:
        _cli()
    else:
        rodar_standalone()
