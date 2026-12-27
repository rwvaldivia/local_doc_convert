# Local Doc Convert

[English](README.md) · **Português**

> **Você não precisa mais entregar seus documentos a um servidor desconhecido. Faça tudo localmente.**

O Local Doc Convert é um pequeno aplicativo web, hospedado por você, que converte documentos, ebooks e planilhas. Solte um arquivo, escolha o formato e baixe o resultado. Os arquivos são processados na máquina em que o aplicativo está rodando e apagados assim que a conversão termina.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshot-pt-BR-dark.png">
  <img src="docs/screenshot-pt-BR.png" alt="Página do Local Doc Convert com um documento do Word pronto para ser convertido em PDF">
</picture>

- **Preserva a formatação.** Títulos, tabelas, imagens e destaques são mantidos entre documentos e ebooks.
- **Lê textos de qualquer lugar.** Detecta UTF-8 e codificações antigas, como Windows-1252, Shift JIS, GB18030, Big5 e Windows-1251, e aceita escritas da direita para a esquerda.
- **Fala a sua língua.** A interface acompanha o idioma do navegador: inglês, português ou espanhol.
- **Oferece só o que funciona.** O aplicativo verifica quais ferramentas estão instaladas e lista apenas as conversões possíveis.

## Por que converter localmente?

Conversores online são práticos, mas pedem que você envie seu arquivo para o computador de outra pessoa. A partir daí, você depende da palavra daquela empresa sobre quem pode ler o arquivo, por quanto tempo ele fica guardado e para que é usado. Isso pesa quando se trata de um contrato, um laudo médico, um holerite, a planilha de um cliente ou um livro que você ainda não publicou.

Com o Local Doc Convert, a conversão acontece no seu próprio computador:

- **Seus documentos ficam com você.** O aplicativo não envia seus arquivos a nenhum serviço de conversão. As cópias temporárias que ele cria são apagadas ao final.
- **Sem cadastro.** Não há contas, rastreamento nem histórico de conversões.
- **Funciona sem internet.** Depois de instalado, converte mesmo sem conexão, em viagem ou em uma rede isolada.
- **Sem cotas.** Não há limite diário, marca-d'água nem plano pago. Converta quantos arquivos quiser, de até 100 MB cada.
- **Útil para toda a equipe.** Um único computador pode atender a rede de casa, da escola ou do escritório, e ninguém precisa recorrer a sites desconhecidos. Veja [Configuração](#configuração).
- **Aberto à inspeção.** O código é aberto: você pode conferir o que ele faz com seus arquivos e adaptá-lo às suas necessidades.

Um detalhe que vale conhecer: um arquivo HTML com imagens hospedadas na web pode fazer com que elas sejam baixadas durante a conversão.

## Como funciona

```mermaid
flowchart LR
    A([Seu arquivo]) --> B[Página web]
    B -->|envio| C{{Disponível aqui?}}
    C -->|não| E[Mensagem de erro clara]
    C -->|sim| D[Detecta a codificação]
    D --> F{Escolhe o melhor caminho}
    F --> G[LibreOffice]
    F --> H[Calibre]
    F --> I[Poppler]
    F --> J[Conversor interno]
    G & H & I & J --> K[Arquivo convertido]
    K --> L([Download])
    K -.-> M[Temporários apagados]
```

O aplicativo é um servidor Flask com uma página simples em HTML e JavaScript. O trabalho pesado fica com três programas consagrados:

| Ferramenta | Usada para |
| --- | --- |
| [LibreOffice](https://pt-br.libreoffice.org) | Documentos, planilhas e apresentações |
| [Calibre](https://calibre-ebook.com) | MOBI e AZW3, e a melhor qualidade em ebooks |
| [Poppler](https://poppler.freedesktop.org) | Leitura do texto de arquivos PDF |

Nenhum deles é obrigatório. Sem eles, o Local Doc Convert ainda converte DOCX e EPUB entre si, para HTML e para texto simples, com formatação reduzida.

## Conversões

```mermaid
flowchart LR
    PDF[PDF]
    subgraph Documentos
        W[DOCX · ODT · RTF · TXT · HTML]
    end
    subgraph Ebooks
        B[EPUB · MOBI · AZW3]
    end
    subgraph Planilhas
        S[XLSX · CSV]
    end
    subgraph Apresentações
        P[PPTX]
    end

    W <-->|mantém a formatação| B
    W -->|mantém a formatação| PDF
    B -->|mantém a formatação| PDF
    S -->|mantém a formatação| PDF
    P -->|mantém a formatação| PDF
    PDF -.->|só o texto| W
    PDF -.->|só o texto| B
```

Os formatos de um mesmo grupo também são convertidos entre si.

| De | Para |
| --- | --- |
| PDF | DOCX, ODT, RTF, TXT, HTML, EPUB, MOBI, AZW3 |
| DOCX, ODT, RTF, TXT, HTML | Entre si, PDF, EPUB, MOBI, AZW3 |
| EPUB, MOBI, AZW3 | Entre si, PDF, DOCX, ODT, RTF, TXT, HTML |
| XLSX, CSV | Entre si, PDF |
| PPTX | PDF |

## Primeiros passos

É necessário o Python 3.10 ou mais recente. Baixe ou clone este repositório e abra um terminal na pasta `local_doc_convert`.

### Ubuntu, Debian e macOS

```bash
make full-install
make start
```

O `make full-install` instala as ferramentas acima com `apt` ou [Homebrew](https://brew.sh), cria um ambiente virtual em `.venv` e copia `.env.example` para `.env`. No Linux, também instala as fontes Noto, para que os PDFs exibam a maioria das escritas do mundo.

### Windows

```powershell
winget install TheDocumentFoundation.LibreOffice
winget install calibre.calibre
winget install oschwartz10612.Poppler
py -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python app.py
```

### Outros sistemas

Instale o LibreOffice (Writer, Calc e Impress), o Calibre e o Poppler pelo gerenciador de pacotes e execute `make start`.

Com o aplicativo rodando, abra <http://127.0.0.1:5000>.

> O Local Doc Convert é desenvolvido e testado no Ubuntu. Se algo não funcionar no macOS ou no Windows, abra uma issue.

## Configuração

O `make start` lê estas opções do arquivo `.env`. Ao executar `app.py` diretamente, defina-as como variáveis de ambiente.

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `HOST` | `127.0.0.1` | Use `0.0.0.0` para permitir acesso pela rede local |
| `PORT` | `5000` | Porta HTTP |

O Local Doc Convert não tem contas de usuário e usa o servidor de desenvolvimento do Flask. Use-o assim no seu computador ou em uma rede de confiança. Para colocá-lo online, veja [Usar em um VPS](#usar-em-um-vps).

## Usar em um VPS

Obviamente, você também pode colocar o Local Doc Convert online em um VPS (um servidor virtual alugado). Faz sentido se você quer converter arquivos pelo celular, usar a ferramenta fora de casa ou compartilhá-la com uma equipe que trabalha em lugares diferentes. Também tira o trabalho pesado de um computador mais modesto.

**O que muda na privacidade.** Seus arquivos passam a viajar pela internet e a ser processados em uma máquina que pertence a um provedor de hospedagem. Ainda é um servidor que você escolheu e controla, sem uma empresa de conversão no meio, mas já não é o mesmo que nunca sair do seu computador. Para os documentos mais sensíveis, prefira a versão local.

**O que exige cuidado.** O Local Doc Convert não tem login, então qualquer pessoa que descobrisse o endereço poderia usar o seu servidor. Ele também abre arquivos enviados por terceiros em programas grandes, como o LibreOffice, e um arquivo HTML pode fazer o servidor acessar endereços da web ou da própria rede. Por isso, não o ofereça como um serviço público e aberto. Para uso privado:

1. **Mantenha-o fora da internet aberta.** Deixe-o escutando em `127.0.0.1` e não abra a porta dele no firewall.
2. **Use um servidor de produção** no lugar do servidor de desenvolvimento do Flask:

   ```bash
   .venv/bin/pip install gunicorn
   .venv/bin/gunicorn --workers 2 --timeout 600 --bind 127.0.0.1:5000 app:app
   ```

3. **Escolha como acessar.** Para uso pessoal, o túnel SSH é a opção mais simples. Execute no seu computador e abra <http://127.0.0.1:5000>:

   ```bash
   ssh -L 5000:127.0.0.1:5000 usuario@seu-servidor
   ```

   Para uma equipe, use uma VPN ou um proxy reverso, como Caddy ou Nginx, com **HTTPS e senha**. Configure o proxy para aceitar envios de 100 MB e esperar até 10 minutos pela resposta.

4. **Limite os danos.** Execute-o com um usuário sem privilégios de administrador, em um servidor que não guarde outros dados importantes, e mantenha o sistema, o LibreOffice e o Calibre atualizados.

Tenha pelo menos 2 GB de memória disponíveis, ou mais se várias pessoas forem converter arquivos grandes ao mesmo tempo.

## Limitações

- Os arquivos podem ter até 100 MB, e cada etapa da conversão, até 2 minutos.
- PDFs digitalizados precisam passar por OCR antes, pois contêm imagens em vez de texto.
- O PDF descreve páginas, não é um documento editável: ao converter **a partir de** PDF, o texto é mantido, mas não as imagens nem o layout.
- Ebooks protegidos por DRM e arquivos com senha não podem ser convertidos.
- A conversão de XLSX para CSV exporta apenas a primeira planilha.
- Documentos com fontes que não existem no servidor são exibidos com fontes parecidas.
- A detecção de codificação pode falhar em textos muito curtos. Salvar o arquivo em UTF-8 sempre funciona.

## Como contribuir

Execute os testes com `make test`. Os que dependem de uma ferramenta ausente são pulados.

Para adicionar um idioma, copie `locales/en.json` para `locales/<código>.json` e traduza os valores. Ele aparece no menu de idiomas automaticamente.

## Licença

O Local Doc Convert é distribuído sob a [Licença MIT](LICENSE). LibreOffice, Calibre e Poppler são programas separados, com licenças próprias. As fontes DM Sans e Manrope, incluídas no projeto, usam a [SIL Open Font License](static/fonts).
