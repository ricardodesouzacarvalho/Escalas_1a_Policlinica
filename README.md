# Escalas — 1ª Policlínica (CBMERJ)

Site público com as escalas de serviço da 1ª Policlínica do CBMERJ (Campinho):
Assistencial, Oficial de Dia, SPA, Permanência, Administrativo, Enfermagem e
Férias. Tem ainda duas páginas de apoio: **Correções do dia** (faltas,
substituições e permutas) e **Auditoria** (inconsistências encontradas
automaticamente).

**Site:** publicado via GitHub Pages a partir deste repositório (`index.html` na raiz).

## Como funciona

A administração **não edita nada neste repositório**. As fontes de dados são:

| Dado | Fonte | Quem edita |
|---|---|---|
| Escala mensal (6 tipos) | Um Google Docs por mês | Administração, como sempre |
| Férias | Quadro Trello "PLANO DE FÉRIAS 2.0" | Administração, como sempre |
| Correções do dia (falta/substituição/permuta) | Planilha Google Sheets "Correções Diárias" | Administração |
| Contatos/WhatsApp | `data/contatos.json` neste repositório | Administração, direto no GitHub |

Todas essas fontes precisam continuar compartilhadas como **"Qualquer pessoa
com o link pode visualizar"** — é assim que os scripts leem sem precisar de
senha/API key.

Um workflow do GitHub Actions (`.github/workflows/sync-escala.yml`) roda:

- automaticamente **a cada hora**, e
- manualmente quando alguém clicar em **Actions → Sincronizar escala (Google
  Docs) → Run workflow**, ou no botão "Forçar sincronização" no rodapé do
  site (leva direto para essa tela do GitHub).

Ele baixa as férias do Trello e o Google Docs de cada mês (exportado em
Markdown), converte as tabelas em `data/escalas/<AAAA-MM>.json`, roda a
auditoria (inclusive o cruzamento férias × escala) e publica tudo
automaticamente (commit direto na `main`, só quando algum dado mudou).

**A branch padrão do repositório precisa ser `main`** (Settings → General →
Default branch): o GitHub só roda workflows agendados na branch padrão. O botão **"🔄 Atualizar dados"**
no site é diferente: ele só recarrega, no navegador de quem clicar, os dados
já publicados (sem nenhuma credencial) — não dispara a sincronização de
verdade, por segurança (ver "Por que o botão de atualizar não sincroniza
direto" mais abaixo).

Se um documento tiver algum problema que impeça a leitura correta (seção
faltando, data inválida como "39/12"), **nada daquele mês é alterado** — o
site continua mostrando os últimos dados válidos dele até o documento ser
corrigido, e o workflow fica vermelho para a falha aparecer. Os outros meses
são atualizados normalmente.

### Vários meses (`data/escalas/`)

Cada mês fica num arquivo próprio (`data/escalas/2026-11.json`,
`data/escalas/2026-12.json`, …) listado em `data/escalas/index.json`. O site
abre no **mês vigente** (o mês de hoje, se já publicado) e tem chips de mês
para conferir os anteriores; o endereço guarda a seleção
(`index.html#mes=2026-11&escala=spa`), então dá para mandar o link de uma
escala específica. `data/escalas.json` continua existindo como cópia do mês
vigente.

Para publicar um mês novo, peça ao Claude "adicione a escala de <mês>": a
skill `.claude/skills/nova-escala-mensal` localiza o Google Docs do mês no
Drive, confere o compartilhamento, gera a prévia no artefato e, depois de
aprovada, publica e inclui o documento na sincronização automática. A parte
mecânica está em `scripts/novo_mes.py` (prévia numa cópia de `data/`; com
`--aplicar`, grava o mês e acrescenta o ID do documento na lista `DOC_IDS` do
workflow). A variável `ESCALA_DOC_IDS` do repositório, se criada, substitui
essa lista.

O leitor localiza as colunas pelo cabeçalho de cada tabela (o documento tem
colunas vazias extras, ex: na Assistencial entre PROFISSIONAL e MANHÃ),
ignora as listas de apoio no fim do documento e contorna pequenos erros de
digitação (data sem "-", texto solto na coluna de data) — cada um vira um
aviso na Auditoria para ser corrigido no Google Docs.

### Férias (`data/ferias.json`)

`scripts/sync_ferias.py` lê o quadro Trello de férias e gera
`data/ferias.json`. **As alterações de férias são feitas no quadro
"Cópia PLANO de Férias 2.0"** (id `6b180a908a37779b056d476e`), que é o padrão
do workflow; para usar outro quadro, crie a variável `TRELLO_BOARD_ID`. O
quadro é privado: para a leitura automática (a cada 15 minutos), crie os segredos
`TRELLO_KEY` e `TRELLO_TOKEN` de uma conta que seja membro do quadro
(https://trello.com/power-ups/admin → chave da API e token). Sem eles o passo
de férias só avisa e segue, e as férias são atualizadas sob demanda.
Convenção esperada do quadro:

- **Uma lista por mês/ano**, nomeada `<MÊS> <ANO>` (ex: "NOVEMBRO 2026"). Só
  essas listas são lidas. Outras listas (ex: "APROVAÇÃO DO DIRETOR" — período
  ainda não aprovado/datado; "LICENÇA ESPECIAL" — outro tipo de licença, não
  é férias) são ignoradas de propósito.
- **Datas do próprio cartão** (campos "Início"/"Data de vencimento" do
  Trello), não da lista em que ele está — um cartão pode estar fisicamente
  numa lista de mês diferente do período real. Cartão sem as duas datas é
  ignorado (ex: cartões de aviso fixados na lista, sem período nenhum).
- **Posto** vem das etiquetas do cartão (CORONEL, TEN CEL, MAJOR, CAPITÃO,
  TENENTE, SUBTENENTE, 1°/2°/3° SARGENTO); etiquetas de categoria (OFICIAL,
  PRAÇA, EXTRA QUADRO, ...) são ignoradas.
- **Nome** vem da linha "Nome de Guerra:" na descrição do cartão (seção
  "DADOS FUNCIONAIS"), resolvido contra `data/contatos.json` por
  correspondência de palavras para usar o nome completo (precisa ser o nome
  completo para o cruzamento com a escala funcionar — ver abaixo). Quando não
  encontra exatamente um cadastro correspondente, usa o nome de guerra mesmo
  e avisa no log do workflow, sem interromper a sincronização.

**Militar escalado de férias:** a escala **não é alterada** — o lançamento
continua no site, marcado com uma etiqueta vermelha **FÉRIAS** (nome riscado),
com um aviso no topo da página, contagem no Painel, a lista de conflitos na aba
Férias e um achado de severidade alta na Auditoria. Assim a administração
confere e corrige na fonte (Google Docs ou Trello); e um nome resolvido errado
nas férias nunca apaga ninguém da escala oficial.

A aba **Férias** mostra os períodos que tocam o mês selecionado (com opção de
ver todos), destacando primeiro quem está escalado durante as próprias férias.

### Correções do dia (`data/correcoes.json`)

Planilha Google Sheets própria (não é o mesmo documento da escala mensal),
criada para lançar falta/substituição/permuta sem precisar reabrir a escala
inteira. Colunas, nesta ordem: Data, Escala, Tipo (Falta/Substituição/Permuta),
Profissional original, Profissional substituto/novo, Observação.
`scripts/sync_correcoes.py` lê essa planilha e gera `data/correcoes.json`,
exibido na página `correcoes.html`.

### Auditoria (`data/auditoria.json`)

Regerada sempre que a escala ou as férias mudam (`scripts/auditoria.py`,
chamado por `sync_escala.py` e `sync_ferias.py`), para **todos os meses
publicados** — a página tem um seletor de mês. Verifica:

- **Escalado em férias** — militar lançado numa escala num dia em que está de
  férias segundo o Trello.
- **Dia sem profissional** — um dia da escala ficou sem ninguém.
- **Lacuna de cobertura 24h** — Oficial de Dia e Permanência precisam cobrir
  todo santo dia do mês; qualquer data faltando é sinalizada.
- **Possível nome duplicado** — dois nomes muito parecidos nas escalas
  (provável erro de digitação criando duas "pessoas" para o mesmo militar).
- **Feriado sem cobertura 24h** — Oficial de Dia/Permanência com o dia
  marcado como feriado e ninguém lançado (feriado não dispensa serviço 24h).
- **Feriados x calendário oficial** (`scripts/feriados.py`: nacionais,
  estaduais RJ e municipais Rio, com Páscoa/Carnaval calculados) — feriado
  marcado só em parte das escalas, dia marcado como feriado que não é feriado
  oficial (ex.: ponto facultativo — escreva "PONTO FACULTATIVO" na escala) e
  feriado oficial que nenhuma escala marcou.
- **Documento de origem** — pequenos erros contornados na leitura (data sem
  "-", texto solto na coluna de data, dia da semana trocado).

Exibida em `auditoria.html`, com um contador vermelho na navegação com os
achados de severidade alta do mês vigente.

### Funções (guia "FUNÇÕES" no fim do documento)

`sync_escala.py` também lê as tabelas de funções do fim do documento
("FUNÇÕES ASSISTENCIAIS", por dia da semana; "FUNÇÕES ENFERMAGEM",
administrativas e de farmácia, fixas) e grava em `funcoes` no arquivo do mês.
O site mostra a função embaixo do nome: na Assistencial, a especialidade do
dia da semana; na Enfermagem e no Administrativo, a função fixa.

### Alterações após a publicação (`alteracoes` em cada mês)

A cada sincronização, `scripts/alteracoes.py` compara o mês novo com o que
estava publicado e registra cada diferença (militar que entrou, saiu ou mudou
de turno/função num dia; dia que virou feriado). O site mostra:

- etiqueta roxa **NOVO/ALTERADO dd/mm** no militar e uma caixa "✎ Alterado
  em" no dia (alterações dos últimos 10 dias);
- no Painel, o histórico completo de alterações do mês;
- na "Minha escala", as alterações que afetaram aquele militar.
- ícone de **substituição** (⇄) em quem entrou no lugar de um militar da
  tabela original: passando o mouse (ou tocando, no celular) aparece quem
  saiu.

### Hoje e "Minha escala"

- **Hoje** (horário de Brasília): o cartão do dia fica destacado em dourado,
  as escalas abrem já rolando até ele (botão "📍 Ir para hoje" na legenda) e o
  Painel mostra quem está de serviço hoje em cada escala.
- **Minha escala**: clicar no nome de qualquer militar abre só os dias dele no
  mês (link pessoal `#mes=AAAA-MM&militar=nome`), com botões para copiar o
  link, enviar ao militar pelo WhatsApp, adicionar cada dia ao Google Agenda
  ou baixar todos num arquivo de calendário (.ics).

### Por que o botão de atualizar não sincroniza direto

O site é 100% estático (GitHub Pages, sem servidor). Um botão que de fato
buscasse o Google Docs/Sheets/Trello e commitasse no repositório precisaria de
credenciais com permissão de escrita — colocar isso no JavaScript de uma
página pública deixaria essas credenciais acessíveis a qualquer visitante.
Por isso o chip do site só recarrega o que já foi publicado, e a
sincronização de verdade continua restrita ao GitHub Actions (agendado ou
disparado manualmente por alguém com acesso ao repositório).

## Contatos / WhatsApp (`data/contatos.json`)

Cada militar que aparece em alguma escala ganha uma linha neste arquivo
(posto, nome e um campo `whatsapp` vazio). Quando a administração preenche o
campo `whatsapp` (formato internacional, só números — ex: `5521999998888`),
um botão de WhatsApp passa a aparecer ao lado do nome da pessoa no site
(inclusive na página de Férias).

**Atenção:** este repositório e o site são **públicos** — qualquer telefone
colocado em `data/contatos.json` fica visível para qualquer pessoa (no próprio
botão do site e no histórico do Git). Preencha apenas números que o militar
autorizou divulgar.

A sincronização automática **acrescenta** militares novos que aparecerem na
escala (com telefone em branco) mas **nunca apaga ou sobrescreve** um
telefone já preenchido manualmente.

## Estrutura

```
index.html                       escalas (Painel, Geral, Assistencial, ..., Férias)
correcoes.html                    página "Correções do dia"
auditoria.html                    página "Auditoria"
assets/site.css                   design system compartilhado pelas 3 páginas
data/escalas/index.json           meses publicados + mês vigente
data/escalas/AAAA-MM.json         escala de cada mês, gerada automaticamente
data/escalas.json                 cópia do mês vigente (compatibilidade)
data/ferias.json                  períodos de férias, gerado automaticamente
data/correcoes.json               faltas/substituições/permutas do dia a dia
data/auditoria.json               achados da auditoria automática
data/contatos.json                nome/posto/whatsapp, editado manualmente
scripts/sync_escala.py            Google Docs/Markdown → data/escalas/ (+ contatos + auditoria)
scripts/sync_correcoes.py         Google Sheets → correcoes.json
scripts/sync_ferias.py            Trello → ferias.json
scripts/auditoria.py              verificações de todos os meses (inclui férias × escala)
scripts/comum.py                  funções compartilhadas (nomes, postos, datas)
.github/workflows/sync-escala.yml agendamento + atualização automática
```

## Publicar o site (passo único, manual)

No GitHub: **Settings → Pages → Build and deployment → Source: "Deploy from a
branch"** → branch `main`, pasta `/ (root)`.

## Rodar/testar localmente

```bash
python3 scripts/sync_escala.py <DOC_ID> [<DOC_ID>...]  # Google Docs → data/escalas/ + auditoria
python3 scripts/sync_escala.py --arquivo escala.md     # idem, a partir de um .md baixado do Docs
python3 scripts/sync_correcoes.py <SPREADSHEET_ID>    # Google Sheets → data/correcoes.json
python3 scripts/sync_ferias.py <BOARD_ID_OU_URL>      # Trello → data/ferias.json
python3 -m http.server 8000                           # serve a pasta atual
# abrir http://localhost:8000/
```
