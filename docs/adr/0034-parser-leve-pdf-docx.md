# ADR-0034: Parser leve de PDF e DOCX sem modelos de layout

- Status: Aceito
- Data: 2026-11-30
- Relacionado: ADR-0010 (Docling), ADR-0001 (licenças), decisão D6 do `VLADE-RAG.md`

## Contexto

O ADR-0010 escolheu o Docling para PDF e DOCX. O Docling instala o PyTorch e roda modelos de layout e de OCR na própria máquina. Por isso, a imagem Docker não instala o extra `docling`.

Sem o Docling, a API recusa PDF e DOCX com `invalid_argument` ("No parser is configured"). Um usuário da imagem Docker não consegue enviar os formatos mais comuns de documento. A máquina de desenvolvimento tem 8 GB de memória, e o projeto não roda modelos locais nessa máquina.

## Decisão

1. O extra `lite-parsers` traz dois parsers sem modelos:
   - `PypdfParser` lê a camada de texto de cada página do PDF com o pypdf (BSD-3-Clause). Ele grava o início de cada página em `page_starts`, e a citação informa a página.
   - `DocxParser` lê o DOCX com o python-docx (MIT) e escreve Markdown na ordem do documento: títulos (`#`), itens de lista (`-`) e tabelas.
2. O Docling continua como o parser padrão de PDF e DOCX (decisão D6). O bootstrap usa os parsers leves só quando o Docling não está instalado.
3. O extra `lite-parsers` entra no extra `server` e na imagem Docker.
4. Um PDF sem camada de texto, por exemplo um documento digitalizado, recebe `invalid_argument`. A mensagem indica o extra `docling` para OCR. Um PDF protegido por senha também recebe `invalid_argument`.

## Alternativas avaliadas

- **Instalar o Docling na imagem:** preserva tabelas e colunas e faz OCR. Mas a imagem fica vários gigabytes maior, e a ingestão roda modelos locais.
- **PyMuPDF:** rápido e preciso, mas usa a licença AGPL-3.0. O ADR-0010 já recusou essa opção para a instalação padrão.
- **pdfminer.six:** licença MIT e boa extração. O pypdf não tem dependências e já basta para a camada de texto.
- **Manter só o Docling:** a imagem Docker continua sem PDF e DOCX.

## Consequências

- A imagem Docker aceita PDF e DOCX com texto. As dependências novas são o pypdf, o python-docx e o lxml. Todas usam licença permissiva.
- O parser leve não faz OCR e não reconstrói tabelas nem colunas de PDF. Um PDF com várias colunas pode ter as linhas misturadas. Para esses documentos, instale o extra `docling`.
- O parser de DOCX não informa páginas, porque o formato não guarda a paginação.
- Uma instalação com o Docling e com o `lite-parsers` usa o Docling. Para comparar os dois parsers no mesmo documento, use duas instalações.
