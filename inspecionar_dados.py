"""inspecionar_dados.py - o que ha nos arquivos de dados/ que nao sao cache JSON.

Existe porque o verificar_pacote.py listou quatro arquivos em dados/ que nao
aparecem em nenhum modulo lido:

    cache.db                20.0 KB
    auditoria.db            12.0 KB
    controles_processo.csv  53.5 KB
    rede.log                12.1 KB

Se algum deles guardar Inscricao Estadual, ele NAO passa pelo __post_init__ da
Consulta - ou seja, o defeito do zero a esquerda continua vivo ali. Este
script responde sim ou nao, e diz qual coluna.

O que ele faz:
  * nos .db: lista tabelas, colunas e contagem de linhas pela AST do SQLite
    (sqlite_master + pragma table_info), sem sqlite3.Row nem ORM;
  * aponta coluna cujo nome sugira I.E. (ie, inscri, estadual);
  * mede o comprimento dos valores dessa coluna, que e o dado que interessa:
    I.E. de 9 onde o documentado e 10 e zero a esquerda perdido;
  * no .csv: cabecalho e a mesma checagem nas colunas;
  * no .log: conta linhas e mostra as tres primeiras, para dizer de que se
    trata.

Somente leitura: abre os bancos com mode=ro e nunca escreve nada.

Uso:
    python inspecionar_dados.py
"""
import csv
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

DADOS = Path("dados")

# nome de coluna que faz suspeitar de Inscricao Estadual
SUSPEITAS = ("ie", "inscri", "estadual", "cgc", "inscr")

# arquivos que o verificar_pacote ja marcou como NAO LEVAR
JA_MARCADOS = ("sintegra_cache.json", "cache_ccc.json")

# larguras documentadas, para dizer se o comprimento encontrado esta certo
LARGURAS = {
    "AC": (13,), "AL": (9,), "AM": (9,), "AP": (9,), "BA": (8, 9),
    "CE": (9,), "DF": (13,), "ES": (9,), "GO": (9,), "MA": (9,),
    "MG": (13,), "MS": (9,), "MT": (11,), "PA": (9,), "PB": (9,),
    "PE": (9, 14), "PI": (9,), "PR": (10,), "RJ": (8,), "RN": (9, 10),
    "RO": (9, 14), "RR": (9,), "RS": (10,), "SC": (9,), "SE": (9,),
    "SP": (12,), "TO": (9, 11),
}


def so_alnum(valor):
    return re.sub(r"[^0-9A-Za-z]", "", str(valor or ""))


def eh_suspeita(nome_coluna):
    baixo = str(nome_coluna or "").lower()
    return any(s in baixo for s in SUSPEITAS)


def resumo_comprimentos(valores):
    """Contagem por tamanho, so dos valores que parecem I.E.

    Filtra o que nao interessa: vazio, texto curto, texto com palavra.
    O que sobra e numero de 5 a 15 digitos, que e onde uma I.E. cabe.
    """
    contagem = Counter()
    exemplos = {}
    for v in valores:
        limpo = so_alnum(v)
        if not limpo.isdigit() or not (5 <= len(limpo) <= 15):
            continue
        contagem[len(limpo)] += 1
        exemplos.setdefault(len(limpo), limpo)
    return contagem, exemplos


def veredito(contagem, exemplos, uf=None):
    """Frase curta: o comprimento esta certo para a UF?"""
    if not contagem:
        return "nenhum valor com cara de I.E."
    partes = []
    for tamanho, quantos in sorted(contagem.items(), key=lambda t: -t[1]):
        marca = ""
        if uf:
            esperados = LARGURAS.get(str(uf).upper()[:2])
            if esperados and tamanho not in esperados:
                marca = "  <-- fora do documentado (%s)" % "/".join(
                    str(n) for n in esperados
                )
        partes.append("%d dig x%d%s  ex: %s" % (tamanho, quantos, marca, exemplos[tamanho]))
    return " | ".join(partes)


def inspecionar_db(caminho):
    """Tabelas, colunas e amostra das colunas suspeitas. Somente leitura."""
    print()
    print("=" * 66)
    print("BANCO %s  (%.1f KB)" % (caminho.name, caminho.stat().st_size / 1024))
    print("=" * 66)

    try:
        # mode=ro: nao cria, nao altera, nao trava escrita de outro processo
        con = sqlite3.connect("file:%s?mode=ro" % caminho.as_posix(), uri=True)
    except Exception as exc:
        print("  nao consegui abrir: %s" % exc)
        return []

    achados = []
    try:
        tabelas = [
            t[0]
            for t in con.execute(
                "select name from sqlite_master where type='table' order by name"
            ).fetchall()
        ]
        if not tabelas:
            print("  nenhuma tabela")
            return []

        for tabela in tabelas:
            print()
            try:
                total = con.execute('select count(*) from "%s"' % tabela).fetchone()[0]
            except Exception:
                total = "?"
            print("  tabela %s  (%s linha(s))" % (tabela, total))

            try:
                colunas = [
                    (c[1], c[2])  # nome, tipo
                    for c in con.execute('pragma table_info("%s")' % tabela).fetchall()
                ]
            except Exception as exc:
                print("     colunas ilegiveis: %s" % exc)
                continue

            for nome, tipo in colunas:
                marca = "   <-- pode ser I.E." if eh_suspeita(nome) else ""
                print("     %-24s %s%s" % (nome, tipo or "-", marca))

            # amostra das colunas suspeitas
            for nome, _tipo in colunas:
                if not eh_suspeita(nome):
                    continue
                try:
                    valores = [
                        r[0]
                        for r in con.execute(
                            'select "%s" from "%s" limit 300' % (nome, tabela)
                        ).fetchall()
                    ]
                except Exception:
                    continue
                contagem, exemplos = resumo_comprimentos(valores)
                if not contagem:
                    continue
                # tenta achar uma coluna de UF na mesma tabela para comparar
                uf = None
                for outro, _ in colunas:
                    if str(outro).lower() in ("uf", "estado", "sigla_uf"):
                        try:
                            linha = con.execute(
                                'select "%s" from "%s" where "%s" is not null limit 1'
                                % (outro, tabela, outro)
                            ).fetchone()
                            if linha:
                                uf = linha[0]
                        except Exception:
                            pass
                        break
                print()
                print("     >> %s.%s  %s" % (tabela, nome, veredito(contagem, exemplos, uf)))
                achados.append((tabela, nome, dict(contagem), uf))
    finally:
        con.close()
    return achados


def inspecionar_csv(caminho):
    print()
    print("=" * 66)
    print("CSV %s  (%.1f KB)" % (caminho.name, caminho.stat().st_size / 1024))
    print("=" * 66)

    achados = []
    try:
        with caminho.open(encoding="utf-8", errors="replace", newline="") as f:
            leitor = csv.reader(f, delimiter=";")
            linhas = list(leitor)
    except Exception as exc:
        print("  nao consegui ler: %s" % exc)
        return []

    if not linhas:
        print("  arquivo vazio")
        return []

    # o separador pode ser virgula: refaz se o cabecalho veio de uma coluna so
    if len(linhas[0]) == 1:
        try:
            with caminho.open(encoding="utf-8", errors="replace", newline="") as f:
                linhas = list(csv.reader(f, delimiter=","))
        except Exception:
            pass

    cabecalho = linhas[0]
    print("  %d linha(s), %d coluna(s)" % (len(linhas) - 1, len(cabecalho)))
    print()
    for i, nome in enumerate(cabecalho):
        marca = "   <-- pode ser I.E." if eh_suspeita(nome) else ""
        print("  [%2d] %s%s" % (i, nome, marca))

    for i, nome in enumerate(cabecalho):
        if not eh_suspeita(nome):
            continue
        valores = [linha[i] for linha in linhas[1:] if i < len(linha)]
        contagem, exemplos = resumo_comprimentos(valores)
        if contagem:
            print()
            print("  >> %s  %s" % (nome, veredito(contagem, exemplos)))
            achados.append((caminho.name, nome, dict(contagem), None))
    return achados


def inspecionar_log(caminho):
    print()
    print("=" * 66)
    print("LOG %s  (%.1f KB)" % (caminho.name, caminho.stat().st_size / 1024))
    print("=" * 66)
    try:
        texto = caminho.read_text(encoding="utf-8", errors="replace")
    except Exception as exc:
        print("  nao consegui ler: %s" % exc)
        return
    linhas = [l for l in texto.splitlines() if l.strip()]
    print("  %d linha(s)" % len(linhas))
    if not linhas:
        return
    print()
    print("  primeiras 3:")
    for linha in linhas[:3]:
        print("    %s" % linha[:120])
    print()
    print("  ultimas 3:")
    for linha in linhas[-3:]:
        print("    %s" % linha[:120])

    # o log pode conter I.E. em texto: vale saber se tem numero longo
    numeros = Counter()
    for linha in linhas:
        for bruto in re.findall(r"\b\d{8,14}\b", linha):
            numeros[len(bruto)] += 1
    if numeros:
        print()
        print("  numeros de 8 a 14 digitos no texto: %s"
              % ", ".join("%d dig x%d" % (k, v) for k, v in sorted(numeros.items())))
        print("  (se for I.E., o arquivo tambem nao pode viajar)")


def main():
    if not DADOS.is_dir():
        print("pasta dados/ nao existe em %s" % Path.cwd())
        return 1

    arquivos = sorted(p for p in DADOS.iterdir() if p.is_file())
    if not arquivos:
        print("dados/ esta vazio")
        return 0

    print("pasta: %s" % DADOS.resolve())
    print("arquivos: %s" % ", ".join(p.name for p in arquivos))

    nao_levar = list(JA_MARCADOS)
    achados_ie = []

    for arquivo in arquivos:
        if arquivo.suffix.lower() == ".db":
            achados = inspecionar_db(arquivo)
            if achados:
                achados_ie.append((arquivo.name, achados))
                nao_levar.append(arquivo.name)
        elif arquivo.suffix.lower() == ".csv":
            achados = inspecionar_csv(arquivo)
            if achados:
                achados_ie.append((arquivo.name, achados))
                nao_levar.append(arquivo.name)
        elif arquivo.suffix.lower() == ".log":
            inspecionar_log(arquivo)

    # ------------------------------------------------ veredito final --
    print()
    print("=" * 66)
    print("VEREDITO")
    print("=" * 66)

    if achados_ie:
        print("Estes arquivos guardam algo com cara de Inscricao Estadual:")
        for nome, achados in achados_ie:
            print()
            print("  %s" % nome)
            for tabela, coluna, contagem, uf in achados:
                print(
                    "     %s.%s: %s"
                    % (tabela, coluna, ", ".join("%d dig x%d" % (k, v)
                                                 for k, v in sorted(contagem.items())))
                )
        print()
        print("Nao leve esses arquivos para a outra maquina. Se algum tiver I.E.")
        print("de 9 onde o documentado e 10, e o mesmo defeito do zero a esquerda")
        print("dos caches JSON - e ele NAO passa pelo __post_init__ da Consulta.")
    else:
        print("Nenhum arquivo de dados/ guarda Inscricao Estadual.")
        print("cache.db e auditoria.db podem ser copiados sem risco de dado")
        print("truncado - mas nao ha motivo para leva-los: o app recria o que")
        print("precisa.")

    print()
    print("para o ZIP, ficam de fora (por seguranca):")
    for nome in sorted(set(nao_levar)):
        print("  dados/%s" % nome)

    print()
    print("O fazer_pacote.ps1 ja exclui esses nomes. O que este script")
    print("acrescenta e a certeza de que nao ha I.E. escondida em outro lugar.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())