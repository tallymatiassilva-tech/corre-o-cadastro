# Verificador de I.E. em CT-e

Lê a tela "Consulta CT-e" do sistema de cadastro, consulta a Inscrição
Estadual no CCC/SEFAZ e informa qual é o valor correto. Também verifica se o
CNPJ é optante pelo Simples Nacional.

**Não escreve nada no sistema.** Não clica em "Editar Dados", não salva. A
correção é copiada para a área de transferência e aplicada pelo operador.

## O que faz

1. Lê CNPJ, I.E. e UF dos papéis do CT-e — só dos papéis marcados.
2. Compara a I.E. da tela com o cadastro da SEFAZ. **A referência é o
   cadastro**, não a tela.
3. Consulta se o CNPJ é optante pelo Simples Nacional.
4. Copia automaticamente a I.E. correta quando há uma única divergência.

## Requisitos

- Windows
- Python 3.9 ou superior
- `pip install -r requirements.txt`
- O sistema de cadastro aberto, com o CT-e na tela "Consulta CT-e"
- VPN ligada (o CCC só responde com ela)

## Preparação

O app depende de `mapa.json`, que descreve os `auto_id` da tela do sistema.
Esse arquivo **não é versionado**, por descrever a estrutura interna da tela.
Crie o seu a partir de `mapa.exemplo.json`:

```powershell
Copy-Item mapa.exemplo.json mapa.json