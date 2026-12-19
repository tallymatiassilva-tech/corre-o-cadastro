"""Compara a tela com o cadastro e aponta a I.E. correta.
A referencia e o CCC (SEFAZ), nunca a tela. Se o cadastro devolve uma I.E.
definitiva e ela difere do que a tela mostra, a correta e a do cadastro -
mesmo que a da tela tenha formato plausivel para a UF.
Regras:
    CNPJ  -> consulta o CCC e compara a I.E.
    CPF   -> nao consulta; pessoa fisica nao tem I.E., deve ficar vazia,
             ISENTO ou NAO CONTRIBUINTE.
Este modulo nao grava nada: ele apenas decide qual e a I.E. correta.

Zeros a esquerda:
    O CCC devolve a I.E. sem os zeros nao significativos. A normalizacao e da
    SEFAZ, na validacao (regra G188 do MOC CT-e 3.00): "antes da validacao, a
    IE devera ser normalizada, na aplicacao da SEFAZ, com o acrescimo de zeros
    nao significativos previstos na definicao do formato da IE se necessario".
    Entao o valor copiado e sempre o que o CCC devolveu, sem completar nada.
    Mas a COMPARACAO com a tela ignora zeros: se a tela ja tem a forma
    completa, apontar divergencia faria o operador apagar um zero de um valor
    correto - o inverso do objetivo. Ver mesma_inscricao().

Desempenho em plano_de:
  * CNPJ+UF repetido entre blocos e consultado uma unica vez. Antes, remetente
    e destinatario com o mesmo documento gastavam duas idas ao CCC;
  * paralelo > 1 consulta varios CNPJ ao mesmo tempo. O cache do sintegra tem
    trava, entao a concorrencia ali e segura. O paralelismo so deve ser ligado
    quando a fonte (CCC) tolerar chamadas simultaneas - se a fonte mantiver
    sessao HTTP com estado ou automacao de janela, deixe em 1;
  * a decisao e identica nos dois modos: a ordem da saida segue a ordem dos
    blocos recebidos.
"""
import re
import unicodedata
from dataclasses import dataclass, field

from sintegra import Consulta, agora, so_digitos

try:
    import formatos_ie
except Exception:  # ausente: o app segue, sem a nota de comprimento
    formatos_ie = None

# Valores legitimos de I.E. que nunca podem ser trocados por numero.
# Sempre normalizados (sem acento, caixa alta).
VALORES_ESPECIAIS = ("", "ISENTO", "NAO CONTRIBUINTE")


@dataclass
class Bloco:
    papel: str
    cnpj: str = ""
    ie: str = ""
    razao: str = ""
    uf: str = ""
    extras: dict = field(default_factory=dict)


# ------------------------------------------------- documento ---------------
def tipo_documento(valor):
    """Retorna 'cnpj', 'cpf' ou ''."""
    digitos = so_digitos(valor)
    if len(digitos) == 14:
        return "cnpj"
    if len(digitos) == 11:
        return "cpf"
    return ""


def _dv_cnpj(digitos, pesos):
    soma = sum(int(d) * p for d, p in zip(digitos, pesos))
    resto = soma % 11
    return "0" if resto < 2 else str(11 - resto)


def cnpj_valido(valor):
    d = so_digitos(valor)
    if len(d) != 14 or len(set(d)) == 1:
        return False
    p1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    p2 = [6] + p1
    return d[12] == _dv_cnpj(d[:12], p1) and d[13] == _dv_cnpj(d[:13], p2)


def cpf_valido(valor):
    d = so_digitos(valor)
    if len(d) != 11 or len(set(d)) == 1:
        return False
    p1 = list(range(10, 1, -1))
    p2 = list(range(11, 1, -1))

    def dv(base, pesos):
        soma = sum(int(x) * p for x, p in zip(base, pesos))
        resto = soma % 11
        return "0" if resto < 2 else str(11 - resto)

    return d[9] == dv(d[:9], p1) and d[10] == dv(d[:10], p2)


def documento_valido(valor):
    tipo = tipo_documento(valor)
    if tipo == "cnpj":
        return cnpj_valido(valor)
    if tipo == "cpf":
        return cpf_valido(valor)
    return False


def documento_formatado(valor):
    d = so_digitos(valor)
    if len(d) == 14:
        return "%s.%s.%s/%s-%s" % (d[:2], d[2:5], d[5:8], d[8:12], d[12:])
    if len(d) == 11:
        return "%s.%s.%s-%s" % (d[:3], d[3:6], d[6:9], d[9:])
    return valor or ""


# ------------------------------------------------- normalizacao ------------
def texto(valor):
    sem = re.sub(r"[^A-Za-z0-9 ]", " ", valor or "")
    return re.sub(r"\s+", " ", sem).strip().upper()


def _sem_acento(valor):
    return unicodedata.normalize("NFKD", valor or "").encode("ascii", "ignore").decode()


def ie_normalizada(valor):
    bruto = (valor or "").strip()
    if not bruto:
        return ""
    limpo = _sem_acento(bruto)
    if re.search(r"ISENT", limpo, re.I):
        return "ISENTO"
    digitos = re.sub(r"\D", "", bruto)
    if digitos:
        return digitos
    return re.sub(r"\s+", " ", limpo.upper()).strip()


def mesma_inscricao(a, b):
    """Compara duas I.E. ignorando zeros a esquerda.

    O CCC devolve a I.E. sem os zeros nao significativos, e a normalizacao e
    da SEFAZ na validacao (regra G188 do MOC CT-e 3.00). Se a tela ja tem a
    forma completa, comparar o texto cru acusaria divergencia e o painel
    mandaria o operador APAGAR o zero, que e o inverso do que se quer.

    Zeros sao a unica diferenca tolerada: faltando qualquer outro digito, os
    valores continuam diferentes e a divergencia aparece.
    """
    a = (a or "").strip()
    b = (b or "").strip()
    if a == b:
        return True
    da = re.sub(r"\D", "", a)
    db = re.sub(r"\D", "", b)
    if not da or not db:
        return False
    return da.lstrip("0") == db.lstrip("0")


def _nota_de_comprimento(uf, ie):
    """Aviso sobre a forma da I.E., para o operador entender o tamanho curto.

    So informa: o valor copiado continua sendo o que o CCC devolveu. A SEFAZ
    completa os zeros na validacao.
    """
    if formatos_ie is None:
        return ""
    try:
        return formatos_ie.conferir(uf, ie)
    except Exception:
        return ""


# ------------------------------------------------- comparacao --------------
def comparar(bloco, consulta=None):
    """Devolve (divergencias, impedimento).

    A tela nao e referencia: o cadastro e. Se o CCC respondeu com uma I.E.
    definitiva, ela e a correta - mesmo que a da tela pareca valida.
    impedimento so aparece quando NAO existe resposta utilizavel.
    """
    if not so_digitos(bloco.cnpj):
        return [], ""
    tipo = tipo_documento(bloco.cnpj)
    if not tipo:
        return [], (
            "documento na tela tem %d digito(s): nao e CPF nem CNPJ"
            % len(so_digitos(bloco.cnpj))
        )
    if not documento_valido(bloco.cnpj):
        return [], (
            "documento %s com digito verificador invalido: revisar na "
            "origem" % documento_formatado(bloco.cnpj)
        )
    uf = (bloco.uf or "").strip().upper()
    atual = ie_normalizada(bloco.ie)
    # pessoa fisica: nao existe I.E. de CPF
    if tipo == "cpf":
        if atual in VALORES_ESPECIAIS:
            return [], ""
        return [], ("CPF com I.E. preenchida (%s): pessoa fisica nao tem I.E." % atual)
    if len(uf) != 2:
        return [], "UF ausente na tela"
    if consulta is None:
        return [], "sem consulta realizada"
    if not consulta.respondida:
        motivo = consulta.motivo or "erro"
        # "indisponivel" seria mentira quando o CCC respondeu algo ilegivel
        if consulta.status == "indeterminado":
            return [], motivo
        return [], "consulta indisponivel: %s" % motivo
    if consulta.status == "ambiguo":
        return [], consulta.motivo or "CNPJ com mais de uma inscricao: escolher"
    situacao = consulta.situacao_chave
    # sem registro na UF: nao ha I.E. ativa para copiar
    if consulta.status == "nao_cadastrado_na_uf":
        if atual in VALORES_ESPECIAIS:
            return [], ""
        return [
            ("ie", bloco.ie, "ISENTO", "sem registro no CCC em %s" % consulta.uf)
        ], ""
    oficial = (consulta.ie or "").strip()
    if not oficial:
        return [], (
            "cadastro em %s respondeu sem I.E. (situacao: %s)"
            % (consulta.uf, situacao or "vazia")
        )
    if mesma_inscricao(atual, ie_normalizada(oficial)):
        return [], ""
    motivo = "CCC %s, %s" % (consulta.uf, situacao or "sem situacao")
    nota = _nota_de_comprimento(consulta.uf, oficial)
    if nota:
        motivo += "; " + nota
    return [
        (
            "ie",
            bloco.ie,
            oficial,
            motivo,
        )
    ], ""


def conferencias(bloco, consulta):
    """Divergencias que NAO devem ser gravadas: o CT-e segue o XML autorizado."""
    if consulta is None or consulta.status != "ok":
        return []
    pares = {
        "razao": (texto(bloco.razao), texto(getattr(consulta, "razao", ""))),
        "endereco": (
            texto(bloco.extras.get("endereco")),
            texto(getattr(consulta, "endereco", "")),
        ),
        "cep": (
            so_digitos(bloco.extras.get("cep")),
            so_digitos(getattr(consulta, "cep", "")),
        ),
        "cidade": (
            texto(bloco.extras.get("cidade")),
            texto(getattr(consulta, "cidade", "")),
        ),
        "bairro": (
            texto(bloco.extras.get("bairro")),
            texto(getattr(consulta, "bairro", "")),
        ),
        "uf": (texto(bloco.uf), texto(getattr(consulta, "uf", ""))),
    }
    return [
        (campo, na_tela, oficial)
        for campo, (na_tela, oficial) in pares.items()
        if oficial and na_tela and na_tela != oficial
    ]


# ------------------------------------------------- plano -------------------
def _chave_consulta(bloco):
    """Chave de consulta do bloco, ou None quando ele nem deve gastar rede."""
    uf = (bloco.uf or "").strip().upper()[:2]
    if (
        tipo_documento(bloco.cnpj) == "cnpj"
        and documento_valido(bloco.cnpj)
        and len(uf) == 2
    ):
        return (uf, so_digitos(bloco.cnpj))
    return None


def plano_de(blocos, sintegra, paralelo=1):
    """Consulta apenas CNPJ valido e com UF. CPF e bloco sem UF nao gastam rede.
    CNPJ+UF repetido e consultado uma vez. Com paralelo > 1 as consultas
    simultaneas acontecem, mas a ordem da saida e sempre a ordem dos blocos.
    """
    chave_de = {}
    pendentes = {}
    for indice, bloco in enumerate(blocos):
        chave = _chave_consulta(bloco)
        if chave is None:
            continue
        chave_de[indice] = chave
        pendentes.setdefault(chave, None)
    alvos = list(pendentes)
    if alvos:
        if paralelo > 1 and len(alvos) > 1:
            from concurrent.futures import ThreadPoolExecutor, as_completed

            with ThreadPoolExecutor(max_workers=min(paralelo, len(alvos))) as pool:
                futuros = {
                    pool.submit(sintegra.consultar, uf, cnpj): (uf, cnpj)
                    for uf, cnpj in alvos
                }
                for futuro in as_completed(futuros):
                    chave = futuros[futuro]
                    try:
                        pendentes[chave] = futuro.result()
                    except Exception as exc:
                        pendentes[chave] = Consulta(
                            uf=chave[0],
                            cnpj=chave[1],
                            status="falha",
                            motivo=str(exc) or "erro na consulta",
                            consultado_em=agora(),
                        )
        else:
            for uf, cnpj in alvos:
                try:
                    pendentes[(uf, cnpj)] = sintegra.consultar(uf, cnpj)
                except Exception as exc:
                    pendentes[(uf, cnpj)] = Consulta(
                        uf=uf,
                        cnpj=cnpj,
                        status="falha",
                        motivo=str(exc) or "erro na consulta",
                        consultado_em=agora(),
                    )
    saida = []
    for indice, bloco in enumerate(blocos):
        chave = chave_de.get(indice)
        consulta = pendentes.get(chave) if chave else None
        divergencias, impedimento = comparar(bloco, consulta)
        saida.append(
            {
                "bloco": bloco,
                "consulta": consulta,
                "divergencias": divergencias,
                "impedimento": impedimento,
                "conferir": conferencias(bloco, consulta),
            }
        )
    return saida


def imprimir(plano):
    print(
        "%-13s %-22s %-4s %-16s %-16s %s"
        % ("PAPEL", "DOCUMENTO", "UF", "IE NA TELA", "IE CORRETA", "SITUACAO")
    )
    print("-" * 128)
    for item in plano:
        b, c = item["bloco"], item["consulta"]
        tipo = tipo_documento(b.cnpj)
        etiqueta = documento_formatado(b.cnpj) if b.cnpj else "-"
        if tipo == "cpf":
            etiqueta += " CPF"
        correta = "-"
        if item["impedimento"]:
            situacao = "BLOQUEADO: " + item["impedimento"]
        elif item["divergencias"]:
            correta = item["divergencias"][0][2]
            situacao = "CORRIGIR"
        elif tipo == "cpf":
            situacao = "pessoa fisica, nada a corrigir"
        elif c is None or not c.respondida:
            situacao = "sem consulta"
        else:
            correta = c.ie or ("ISENTO" if c.status == "nao_cadastrado_na_uf" else "-")
            situacao = "OK"
        print(
            "%-13s %-22s %-4s %-16s %-16s %s"
            % (
                b.papel[:13],
                etiqueta[:22],
                b.uf or "-",
                (b.ie or "-")[:16],
                (correta or "-")[:16],
                situacao,
            )
        )
        for campo, na_tela, oficial_campo in item["conferir"]:
            print(
                "    conferir %-9s tela=%-24s ccc=%s"
                % (campo, (na_tela or "-")[:24], (oficial_campo or "-")[:24])
            )
    print("-" * 128)