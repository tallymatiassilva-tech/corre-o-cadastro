"""Testes do LeitorTela sem o Cadastro aberto. Roda a qualquer hora."""

from tela_falsa import Tela

from leitor_tela import LeitorTela

falhas = []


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


def novo(tela):
    L = LeitorTela(conectar=False)
    L.app = None
    L.janela = tela.janela_dona()
    L._indice = {}
    return L


print("1. leitura basica")
tela = Tela()
tela.carregar(
    {
        "remetente": {"cnpj": "36296764804", "ie": "ISENTO", "uf": "SP"},
        "destinatario": {"cnpj": "61993555000176", "ie": "ISENTO", "uf": "SP"},
    }
)
L = novo(tela)
r = {b.papel: b for b in L.todos()}
checar("CNPJ do remetente", r["remetente"].cnpj == "36296764804", r["remetente"].cnpj)
checar("IE do destinatario", r["destinatario"].ie == "ISENTO", r["destinatario"].ie)

print("\n2. troca de registro")
tela.proximo(
    {"remetente": {"cnpj": "25233813000152", "ie": "162659061110", "uf": "SP"}}
)
r = {b.papel: b for b in L.todos()}
checar("CNPJ novo", r["remetente"].cnpj == "25233813000152", r["remetente"].cnpj)
checar(
    "IE nova, sem herdar a anterior",
    r["remetente"].ie == "162659061110",
    r["remetente"].ie,
)

print("\n3. o mecanismo do defeito")
tela = Tela()
tela.carregar({"remetente": {"cnpj": "11111111111111", "ie": "111", "uf": "SP"}})
L2 = novo(tela)
L2.todos()
alvo_ie = tela.campos["remetente"]["ie"]
velho = L2._controle(alvo_ie)[1]
tela.proximo({"remetente": {"cnpj": "22222222222222", "ie": "222", "uf": "RJ"}})
checar(
    "wrapper velho devolve valor antigo", velho.get_value() == "111", velho.get_value()
)
checar(
    "wrapper velho se declara morto",
    not L2._vivo(velho, alvo_ie),
    L2._vivo(velho, alvo_ie),
)
r = {b.papel: b for b in L2.todos()}
checar(
    "leitura nova nao herda CNPJ",
    r["remetente"].cnpj == "22222222222222",
    r["remetente"].cnpj,
)
checar("leitura nova nao herda IE", r["remetente"].ie == "222", r["remetente"].ie)

print("\n4. guarda de leituras concordantes")
tela = Tela()
tela.carregar({"destinatario": {"cnpj": "61993555000176", "ie": "X", "uf": "SP"}})
tela.instaveis = {tela.campos["destinatario"]["ie"]}
tela.par = ("A", "B", "C")
L3 = novo(tela)
r = {b.papel: b for b in L3.todos()}
checar(
    "tres leituras diferentes: campo vazio",
    r["destinatario"].ie == "",
    r["destinatario"].ie,
)
checar(
    "divergencia contabilizada",
    L3.divergencias_de_leitura > 0,
    L3.divergencias_de_leitura,
)

tela = Tela()
tela.carregar({"destinatario": {"cnpj": "61993555000176", "ie": "X", "uf": "SP"}})
tela.instaveis = {tela.campos["destinatario"]["ie"]}
tela.par = ("162659061110", "ISENTO")
L4 = novo(tela)
r = {b.papel: b for b in L4.todos()}
checar(
    "repintura com maioria: valor confirmado",
    r["destinatario"].ie == "ISENTO",
    r["destinatario"].ie,
)
checar(
    "sem divergencia quando ha maioria",
    L4.divergencias_de_leitura == 0,
    L4.divergencias_de_leitura,
)

print("\n5. papel sem documento")
tela = Tela().secar()
r = {b.papel: b for b in novo(tela).todos()}
checar(
    "nao le IE de quem nao tem CNPJ",
    all(b.ie == "" for b in r.values()),
    [(b.papel, b.ie) for b in r.values()],
)

print("\n6. janela errada")
parcial = Tela()
todos_ids = parcial.auto_ids()
parcial.auto_ids = lambda: todos_ids[:11]


class _AppFalso:
    def __init__(self, janelas):
        self.janelas = janelas

    def windows(self):
        return self.janelas


L5 = LeitorTela(conectar=False)
L5.app = _AppFalso([parcial])
try:
    L5._janela_de_trabalho()
    checar(
        "janela com 11 de 40 ids e recusada",
        False,
        "guarda do minimo nao aplicada em _janela_de_trabalho",
    )
except RuntimeError:
    checar("janela com 11 de 40 ids e recusada", True)

print("-" * 62)
print("%d falha(s)" % len(falhas) if falhas else "tudo verde")
for nome in falhas:
    print("  -", nome)
