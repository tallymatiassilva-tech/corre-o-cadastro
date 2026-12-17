"""Prova, sem Cadastro aberto, que a escrita sobrevive aos cenarios."""

import escrita_segura as es
from tela_falsa import SUFIXO_EDICAO, Tela

falhas = []
ISENTO = "ISENTO"
IE_SP = "162659061110"


def checar(nome, condicao, detalhe=""):
    print(
        "%-54s %s%s"
        % (
            nome,
            "ok" if condicao else "FALHA",
            "" if condicao else "   " + str(detalhe),
        )
    )
    if not condicao:
        falhas.append(nome)


class Duble:
    """Preenchedor de mentira com a interface usada pelo fluxo."""

    def __init__(self, tela):
        self.tela = tela
        self.campos = tela.campos
        self.janela = tela.janela_dona()
        self._indice = {}
        self._em_edicao = False

    def realinhar(self):
        self.janela = self.tela.janela_dona()

    def _indexar(self, procurados=None):
        indice = {}
        for c in self.janela.descendants(control_type="Edit"):
            a = c.element_info.automation_id
            if a and a not in indice:
                indice[a] = c
            if procurados and procurados <= indice.keys():
                break
        if procurados:
            self._indice.update(indice)
        else:
            self._indice = indice
        return self._indice

    def _valor_bruto(self, auto_id):
        c = self._indice.get(auto_id)
        if c is None:
            self._indexar({auto_id})
            c = self._indice.get(auto_id)
        return c.get_value() if c else ""

    def _botao_mais_proximo(self, auto_id):
        return self.tela.botao


def cenario(modo, timeout=8.0):
    tela = Tela(modo=modo).carregar(
        {"destinatario": {"cnpj": "61993555000176", "ie": ISENTO, "uf": "SP"}}
    )
    p = Duble(tela)
    try:
        antes, depois = es.preencher_seguro(p, "destinatario", IE_SP, timeout=timeout)
        return tela, antes, depois, None
    except Exception as exc:
        return tela, None, None, exc


print("1. comparacao por conteudo")
checar("pontos e espacos nao contam", es.mesma_ie("162.659.061.110", IE_SP))
checar("ISENTO difere de numero", not es.mesma_ie(ISENTO, IE_SP))

for modo in ("normal", "corrida", "modal"):
    print("\n2. escrita em modo %s" % modo)
    tela, antes, depois, erro = cenario(modo)
    checar("leu o valor anterior", antes == ISENTO, antes)
    checar("gravou a I.E. nova", depois == IE_SP, (depois, erro))
    checar(
        "registro da tela atualizado",
        tela.registro[tela.campos["destinatario"]["ie"]] == IE_SP,
        tela.registro[tela.campos["destinatario"]["ie"]],
    )

print("\n3. escrita em modo ids_novos (esperado falhar)")
tela, antes, depois, erro = cenario("ids_novos", timeout=1.0)
checar(
    "falha com mensagem clara",
    isinstance(erro, RuntimeError) and "nao apareceu" in str(erro),
    erro,
)
checar(
    "nada foi gravado",
    tela.registro[tela.campos["destinatario"]["ie"]] == ISENTO,
    tela.registro[tela.campos["destinatario"]["ie"]],
)

ig = (
    [a for a in tela.auto_ids() if a.endswith(SUFIXO_EDICAO)]
    if hasattr(tela, "auto_ids")
    else []
)
print("   (no modo ids_novos seria preciso um mapa com os ids de edicao)")

print("\n4. modo corrida: prova de que a espera resolve")
tela = Tela(modo="corrida").carregar(
    {"destinatario": {"cnpj": "61993555000176", "ie": ISENTO, "uf": "SP"}}
)
p = Duble(tela)
p._em_edicao = True
p.tela.entrar_em_edicao()
try:
    p._indexar()
    achou = tela.campos["destinatario"]["ie"] in p._indice
except Exception:
    achou = False
checar("varredura unica falha no modo corrida", not achou)

tela = Tela(modo="corrida").carregar(
    {"destinatario": {"cnpj": "61993555000176", "ie": ISENTO, "uf": "SP"}}
)
p = Duble(tela)
p._em_edicao = True
p.tela.entrar_em_edicao()
try:
    c = es.esperar_campo(p, tela.campos["destinatario"]["ie"], timeout=3.0)
    achou = c is not None
except Exception as exc:
    achou, c = False, exc
checar("polling acha o campo no modo corrida", achou, c)

print("-" * 64)
print("%d falha(s)" % len(falhas) if falhas else "tudo verde")
for nome in falhas:
    print("  -", nome)
