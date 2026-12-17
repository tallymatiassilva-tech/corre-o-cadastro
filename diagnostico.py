# -*- coding: utf-8 -*-
"""
diagnostico.py - teste de rede e consulta por CNPJ.

Independente de Cadastro.exe, mapa.json, login e da tela do painel.

    python diagnostico.py                                 janela
    python diagnostico.py --cli 39674645000145 SP         console
    python diagnostico.py --host hnfe.sefaz.ba.gov.br     testa um host
    python diagnostico.py --diagnostico                   flag usada pelo painel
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
    d = pasta_base() / "dados"
    d.mkdir(exist_ok=True)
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
    s.headers["User-Agent"] = "VerificadorIE-diagnostico"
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
        atuais = hosts_salvos()
        novos = [h for h in hosts if h and h not in atuais]
        if not novos:
            return
        with open(arq, "a", encoding="utf-8") as f:
            if arq.stat().st_size == 0:
                f.write("# hosts testados pelo diagnostico de rede\n")
            for h in novos:
                f.write(h + "\n")
    except Exception:
        pass


def hosts_do_projeto(pasta):
    hosts = set()
    for arq in Path(pasta).glob("*.py"):
        if arq.name == "diagnostico.py":
            continue
        try:
            texto = arq.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for url in re.findall(r"https?://[^\s\"'\)<>\]]+", texto):
            host = re.sub(r"^https?://", "", url)
            host = host.split("/")[0].split(":")[0].strip(".,;")
            if host and "localhost" not in host and "127.0.0.1" not in host:
                hosts.add(host)
    hosts.update(hosts_salvos())
    return sorted(hosts)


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


def _http_urllib(url):
    import urllib.request

    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT) as r:
            return {"http": r.status, "certificado": "validado"}
    except Exception as e:
        return {"falha": "%s: %s" % (type(e).__name__, str(e)[:150])}


def testar_http(host):
    """GET real. Diz se a falha e CA ausente ou interceptacao de verdade."""
    url = "https://%s/" % host
    try:
        import requests
    except ImportError:
        return _http_urllib(url)

    try:
        r = nova_sessao().get(url, timeout=TIMEOUT)
        via = "store do Windows (truststore)" if _TRUSTSTORE else "certifi"
        return {"http": r.status_code, "certificado": "validado via " + via}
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


def testar_host(host, log):
    log("== %s" % host)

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

    r = testar_http(host)
    if "falha" in r:
        log("   HTTP     FALHOU - %s" % r["falha"])
        return False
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


# ---------------------------------------------------------------------- log
def gravar_log(texto):
    try:
        caminho = pasta_dados() / "rede.log"
        with open(caminho, "a", encoding="utf-8") as f:
            f.write("\n" + "=" * 60 + "\n")
            f.write("%s\n" % datetime.now().strftime("%d/%m/%Y %H:%M:%S"))
            f.write(texto + "\n")
        return str(caminho)
    except Exception:
        return None


# ------------------------------------------------------------------- janela
class JanelaDiagnostico(tk.Toplevel):
    def __init__(self, pai=None):
        super().__init__(pai)
        self.title("Diagnostico de rede  |  " + tema.AUTORA)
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
            for host in hosts:
                if not testar_host(host, self.log):
                    falhou = True

            self.log("")
            self.log("== consulta pelo proprio codigo")
            resultado, ok = consultar_pelo_codigo(cnpj, uf, ignorar_certificado)
            self.log("   " + resultado)
            if not ok:
                falhou = True

        except Exception as e:
            falhou = True
            self.log("ERRO: %s" % e)
            self.log(traceback.format_exc())
        finally:
            caminho = gravar_log("\n".join(self.linhas))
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

    for host in hosts_do_projeto(pasta_base()):
        testar_host(host, lambda t: print(t))

    print("\nconsulta:")
    msg, _ = consultar_pelo_codigo(cnpj, uf)
    print("   " + msg)


if __name__ == "__main__":
    if "--cli" in sys.argv:
        _cli()
    else:
        rodar_standalone()
