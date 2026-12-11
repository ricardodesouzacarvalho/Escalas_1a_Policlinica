---
name: nova-escala-mensal
description: Inclui no site de escalas da 1ª Policlínica a escala de um mês novo (Janeiro, Fevereiro, ...) a partir do Google Docs do mês — localiza o documento no Drive, confere o compartilhamento, gera a prévia no artefato e, depois de aprovado, publica e liga a sincronização automática do mês. Use quando o usuário pedir para adicionar/publicar/extrair a escala de um mês novo, mandar o link de um Google Docs de escala ainda não publicado, ou disser que a escala de um mês "já está no Drive".
---

# Nova escala mensal (Google Docs → site)

Cada mês tem o seu próprio Google Docs ("MM/AAAA - Escala para Publicação",
ex.: "12/2026 - Escala para Publicação"). Esta skill coloca um mês novo no
site sem mexer nos meses já publicados.

**Regra fixa do usuário:** "Sempre inicie no artefato, depois quando aprovado
implante no link público." Nunca publique no site (branch `main`) antes da
aprovação explícita da prévia.

**Privacidade:** o documento exportado traz o RG dos militares. Salve o `.md`
só no scratchpad, nunca no repositório — o site publica apenas os nomes.

## 1. Localizar o documento

- Se o usuário mandou um link, o ID é o trecho depois de `/document/d/`.
- Se não, procure no Google Drive (conector `Google_Drive`, `search_files`).
  Os documentos são criados pela SAd e compartilhados com o usuário; o título
  varia entre "Escala" e "Escalas" para Publicação, então busque assim:
  `title contains 'para Publicação' and title contains '01/2027'`
  (com `orderBy: "modifiedTime desc"`). Mais de um candidato, ou nenhum:
  pergunte ao usuário qual é (ou peça o link).
- Confira se o mês já está publicado: `data/escalas/AAAA-MM.json` existe e
  tem o mesmo `docId`? Então não é mês novo — basta sincronizar (disparar o
  workflow, passo 6).

## 2. Conferir o compartilhamento

A sincronização automática (GitHub Actions) baixa o documento pelo link
público de exportação. Com `get_file_permissions`, confirme que existe a
permissão "anyone with the link" com papel de leitor. Se não existir, peça ao
usuário: Compartilhar → Acesso geral → "Qualquer pessoa com o link" → Leitor.
Não altere a permissão por conta própria.

## 3. Baixar o documento em Markdown

Use o conector do Drive (`download_file_content` com
`exportMimeType: "text/markdown"`) e copie o arquivo salvo para uma pasta nova
no scratchpad (ex.: `<scratchpad>/mes_AAAA-MM/doc.md`). O acesso direto a
`docs.google.com` pode estar bloqueado pelo proxy deste ambiente; o conector
funciona.

## 4. Gerar e conferir a prévia

```bash
python3 scripts/novo_mes.py --doc-id <ID> --arquivo <scratchpad>/mes_AAAA-MM/doc.md \
        --saida <scratchpad>/mes_AAAA-MM/data_previa
```

O script roda o mesmo leitor da sincronização (`scripts/sync_escala.py`)
numa cópia de `data/` e imprime o relatório. Nada no repositório muda.

Leia o relatório e leve ao usuário, em linguagem simples:

- **Erro de leitura (saída 2):** o documento não foi reconhecido (seção
  faltando, data impossível como 39/12...). Diga exatamente o que corrigir no
  Docs e baixe de novo depois.
- **Escalas e dias:** as 6 seções (Assistencial, Oficial de Dia, SPA,
  Permanência, Administrativo, Enfermagem), o intervalo de datas e os dias
  "SEM NINGUÉM".
- **Avisos do documento:** dia da semana errado, data sem hífen, texto solto
  na coluna de data. Muitos avisos de dia da semana em sequência quase sempre
  significam que o documento foi copiado do mês anterior sem acertar os dias.
- **Auditoria:** feriados (o calendário oficial está em `scripts/feriados.py`
  — ex.: Janeiro tem 01/01 e 20/01 São Sebastião; Carnaval cai em fevereiro ou
  março), Oficial de Dia/Permanência descobertos, militar escalado de férias.
  Para dia sem expediente que não é feriado, o documento deve dizer
  "PONTO FACULTATIVO".
- **Militares novos:** ficam sem botão de WhatsApp. Confira se não é o mesmo
  militar grafado diferente; se for gente nova, peça o número (planilha
  "WhatsApp — Escalas 1ª Policlínica" no Drive) e preencha `whatsapp` em
  `data/contatos.json` no formato `55DDDNÚMERO`.

## 5. Publicar a prévia no artefato

Artefato de prévia do site: https://claude.ai/artifact/Nv42XPn7SWrGa8TRq6jzcs
(se a conversa não o publicou, leia-o antes com `action: "read"`).

1. Monte a pasta da prévia: copie `index.html`, `correcoes.html`,
   `auditoria.html` e `assets/` do repositório e a pasta `data_previa` como
   `data/`.
2. Publique com o Artifact tool: `file_path` = o `index.html` da prévia e,
   em `files`, os arquivos de `data/` que mudaram (`data/escalas/AAAA-MM.json`,
   `data/escalas/index.json`, `data/escalas.json`, `data/auditoria.json`,
   `data/contatos.json`).
3. Diga ao usuário como ver o mês: o chip do mês novo aparece na barra
   "Mês"; se o mês ainda não começou, o site continua abrindo no mês vigente.
   O download do calendário (.ics) não funciona dentro do artefato, só no
   site público.

Termine perguntando, em parágrafo próprio, se pode publicar o mês no site.

## 6. Depois da aprovação: publicar

```bash
python3 scripts/novo_mes.py --doc-id <ID> --arquivo <scratchpad>/mes_AAAA-MM/doc.md --aplicar
python3 -m py_compile scripts/*.py
git add data .github/workflows/sync-escala.yml
git commit -m "Publica a escala de <Mês>/<AAAA> a partir do Google Docs"
git push origin main
```

`--aplicar` grava o mês em `data/` e acrescenta o ID do documento na lista
`DOC_IDS` do workflow `.github/workflows/sync-escala.yml` — a partir daí
cada edição no Docs entra no site pela sincronização (tentada a cada 15 minutos, ou
quando o usuário pedir "sincronize").

Em seguida dispare a sincronização para confirmar que o GitHub consegue ler
o documento pelo link público, e acompanhe até terminar:

```bash
gh api -X POST repos/ricardodesouzacarvalho/Escalas_1a_Policlinica/actions/workflows/sync-escala.yml/dispatches -f ref=main
gh api "repos/ricardodesouzacarvalho/Escalas_1a_Policlinica/actions/workflows/sync-escala.yml/runs?per_page=1" \
   --jq '.workflow_runs[0] | {status, conclusion, created_at}'
```

Se a execução falhar no passo do Google Docs, quase sempre é o
compartilhamento (passo 2). Depois de `git pull`, confirme que o
"pages build and deployment" do último commit terminou com sucesso e avise o
usuário com o link do site:
https://ricardodesouzacarvalho.github.io/Escalas_1a_Policlinica/

## Formato esperado do documento

- Uma tabela por escala, com título `ESCALA ... - <MÊS>/<AAAA>.` (Assistencial,
  Oficial de Dia, SPA, Permanência, Administrativo, Enfermagem).
- Primeira coluna: `DD/MM/AAAA - dia-da-semana`; linhas seguintes do mesmo
  dia com a primeira coluna vazia.
- Assistencial e SPA: colunas de Manhã/Tarde marcadas com `X`. Oficial de Dia
  e Permanência: duas colunas (titular e sobreaviso), horário opcional antes
  do nome (`17H-07H 1° TEN ...`).
- Feriado ou ponto facultativo: `FERIADO ...` ou `PONTO FACULTATIVO` no lugar
  do nome. Escalas 24h (Oficial de Dia, Permanência) não param em feriado — a
  auditoria acusa feriado sem ninguém nelas.
- Prefixo de quadro antes do posto (`QOS/Méd/08 MAJ ...`) e `RG: ...` são
  removidos automaticamente. Tabelas de rascunho no fim do documento (datas
  `//AAAA`) são ignoradas.
