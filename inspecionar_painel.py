import pathlib

p = pathlib.Path("painel.py")
bruto = p.read_bytes()

print("bytes:", len(bruto))
print("BOM:", bruto.startswith(b"\xef\xbb\xbf"))
print(
    "CRLF:",
    bruto.count(b"\r\n"),
    "| LF sozinho:",
    bruto.count(b"\n") - bruto.count(b"\r\n"),
    "| CR sozinho:",
    bruto.count(b"\r") - bruto.count(b"\r\n"),
)

texto = bruto.decode("utf-8-sig")
linhas = texto.splitlines()
print("linhas:", len(linhas))
print("linhas com tab na indentacao:", sum(1 for l in linhas if l.startswith("\t")))
print("linhas com espaco no fim:", sum(1 for l in linhas if l != l.rstrip()))

for alvo in (
    "def _copiar(",
    "def _copiar_automatico(",
    "def _atualizar_destaque(",
    "def copiar_ie(",
    "def copiar_todas(",
    "self.update()",
    "self._atualizar_destaque()",
):
    print("\n--- " + alvo)
    achou = False
    for i, l in enumerate(linhas):
        if alvo in l:
            achou = True
            print("%5d  %r" % (i + 1, l))
    if not achou:
        print("        NAO ENCONTRADO")
