#!/usr/bin/env python3
"""
Sincroniza data/ferias.json a partir do quadro Trello "PLANO DE FÉRIAS 2.0"
(ou uma cópia dele), compartilhado como "Qualquer pessoa com o link pode
visualizar" -- igual aos outros quadros, sem credenciais no repositório.

Convenção do quadro (descoberta inspecionando o quadro real via o conector
MCP do Trello):

  - Uma lista por mês/ano, nomeada "<MÊS> <ANO>" (ex: "NOVEMBRO 2026"). Só
    essas listas são lidas -- outras listas (ex: "APROVAÇÃO DO DIRETOR",
    "LICENÇA ESPECIAL") são ignoradas de propósito: a primeira ainda não tem
    período aprovado/datado, e a segunda é um tipo de licença diferente de
    férias.
  - Cada cartão dentro de uma lista de mês é um período de férias. As datas
    de início/fim vêm dos campos "start" e "due" do PRÓPRIO cartão (não do
    nome da lista -- um cartão pode estar fisicamente numa lista de mês
    diferente do período real, isso foi observado no quadro real). Cartão
    sem "start" ou sem "due" é ignorado (ex: cartões de instrução/aviso
    fixados na lista, sem período nenhum).
  - O posto vem das etiquetas do cartão (CORONEL, TEN CEL, MAJOR, CAPITÃO,
    TENENTE, SUBTENENTE, 1°/2°/3° SARGENTO). Etiquetas que não são posto
    (OFICIAL, PRAÇA, EXTRA QUADRO, ...) são ignoradas.
  - O nome vem da linha "Nome de Guerra:" na descrição do cartão (campo
    "DADOS FUNCIONAIS"); se não houver, usa o título do cartão.

Esse nome de guerra é então resolvido contra data/contatos.json (contém o
nome completo usado nas escalas) por correspondência de palavras -- é o
nome completo que precisa aparecer em ferias.json para o cruzamento com a
escala funcionar (scripts/sync_escala.py remove da escala quem estiver de
férias comparando pelo nome, sem abreviação). Quando não há exatamente um
candidato em contatos.json, usa o nome de guerra mesmo (sem resolver) e
avisa -- não é motivo para a sincronização toda falhar.

Uso:
    python3 scripts/sync_ferias.py <BOARD_ID_OU_URL> [caminho_json_local]

BOARD_ID_OU_URL pode ser o link completo do quadro (https://trello.com/b/
<id>/...) ou só o id/shortLink. Quadro privado: defina TRELLO_KEY e
TRELLO_TOKEN no ambiente (no GitHub Actions, como segredos do repositório).

Ao final, regera data/auditoria.json (cruzamento férias x escalas).
"""
import json
import os
import re
import sys
import unicodedata
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import auditoria  # noqa: E402
from comum import gravar_se_mudou  # noqa: E402

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

TZ_BR = ZoneInfo("America/Sao_Paulo") if ZoneInfo else None

MONTH_LIST_RE = re.compile(
    r'^(JANEIRO|FEVEREIRO|MARÇO|ABRIL|MAIO|JUNHO|JULHO|AGOSTO|SETEMBRO|'
    r'OUTUBRO|NOVEMBRO|DEZEMBRO)\s+\d{4}$'
)

# Etiqueta do quadro -> abreviação de posto usada no site (mesmas abreviações
# que scripts/sync_escala.py reconhece em RANK_PATTERNS e que o site
# reconhece em RANKS no index.html). Etiquetas que não são posto (categoria,
# aviso) ficam de fora -- não aparecem neste dicionário.
LABEL_TO_POSTO = {
    "CORONEL": "CEL",
    "TEN CEL": "TEN CEL",
    "MAJOR": "MAJ",
    "CAPITÃO": "CAP",
    "TENENTE": "TEN",
    "TEN": "TEN",
    "SUBTENENTE": "SUBTEN",
    "1° SARGENTO": "1° SGT",
    "2° SARGENTO": "2° SGT",
    "3° SARGENTO": "3° SGT",
}

NOME_GUERRA_RE = re.compile(r'Nome de Guerra:\s*\*{0,2}([^\n*]+)\*{0,2}', re.IGNORECASE)


def norm_key(s):
    s = unicodedata.normalize('NFD', s or '')
    s = ''.join(c for c in s if unicodedata.category(c) != 'Mn')
    return re.sub(r'\s+', ' ', s).strip().upper()


def extrai_board_id(ref):
    m = re.search(r'trello\.com/b/([^/]+)', ref)
    return m.group(1) if m else ref


def fetch_board_json(board_ref):
    """Quadro público: lê o JSON aberto do Trello, sem credencial. Quadro
    privado: usa a API com TRELLO_KEY/TRELLO_TOKEN (segredos do GitHub
    Actions) de uma conta que seja membro do quadro."""
    board_id = extrai_board_id(board_ref)
    query = (
        "fields=id,name,url&lists=open&cards=open"
        "&card_fields=name,desc,due,start,idList,idLabels,closed"
        "&labels=all&label_fields=name"
    )
    key, token = os.environ.get("TRELLO_KEY"), os.environ.get("TRELLO_TOKEN")
    if key and token:
        url = f"https://api.trello.com/1/boards/{board_id}?{query}&key={key}&token={token}"
    else:
        url = f"https://trello.com/b/{board_id}.json?{query}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read()
    return json.loads(raw.decode("utf-8", errors="replace"))


def iso_to_br_date(iso_str):
    """Converte um timestamp ISO8601 (UTC) do Trello para DD/MM/AAAA no
    horário de Brasília -- é a data local que importa (o quadro guarda
    horários como "fim do dia em Brasília", que em UTC pode já ser o dia
    seguinte)."""
    dt = datetime.fromisoformat(iso_str.replace('Z', '+00:00'))
    if TZ_BR:
        dt = dt.astimezone(TZ_BR)
    return dt.strftime("%d/%m/%Y")


def extrai_nome_guerra(desc, fallback):
    m = NOME_GUERRA_RE.search(desc or '')
    nome = m.group(1).strip() if m else ''
    return nome or fallback


def resolve_contato(nome_guerra, contatos):
    """Tenta achar, em contatos.json, o único cadastro cujo nome completo
    contém todas as palavras do nome de guerra do Trello. Retorna
    (nome_completo, posto) do cadastro se achar exatamente um; None, None
    caso contrário (sem cadastro ainda, ou nome de guerra ambíguo).

    Exige pelo menos 2 palavras no nome de guerra: um primeiro nome isolado
    (ex: "ALEXANDRE") é comum demais para identificar alguém com confiança --
    mesmo que hoje exista só um cadastro com esse nome, é coincidência, não
    identificação (já aconteceu: "Nome de Guerra: ALEXANDRE" de um militar
    colou no único "ALEXANDRE ..." de contatos.json, que era outra pessoa)."""
    palavras_card = set(norm_key(nome_guerra).split())
    if len(palavras_card) < 2:
        return None, None
    candidatos = [
        c for c in contatos
        if palavras_card <= set(norm_key(c["nome"]).split())
    ]
    if len(candidatos) == 1:
        return candidatos[0]["nome"], candidatos[0]["posto"]
    return None, None


MESES_LISTA = ["JANEIRO", "FEVEREIRO", "MARCO", "ABRIL", "MAIO", "JUNHO", "JULHO",
               "AGOSTO", "SETEMBRO", "OUTUBRO", "NOVEMBRO", "DEZEMBRO"]


def corrige_inicio(nome_lista, inicio, fim):
    """Cartão copiado para a lista de outro ano em que só o término foi
    atualizado (ex.: lista "JANEIRO 2027", início 01/02/2026, término
    30/01/2027): o início vira o mesmo dia no mês/ano da lista. Só corrige
    quando o término cai no mês da lista e o início está mais de um mês antes
    dele -- períodos legítimos que atravessam a virada de mês não mudam.
    Devolve a data corrigida ou None."""
    from datetime import date, timedelta
    partes = norm_key(nome_lista).split()
    if len(partes) != 2 or partes[0] not in MESES_LISTA or not partes[1].isdigit():
        return None
    mes, ano = MESES_LISTA.index(partes[0]) + 1, int(partes[1])
    if (fim.month, fim.year) != (mes, ano):
        return None
    primeiro = date(ano, mes, 1)
    if inicio >= primeiro - timedelta(days=31):
        return None
    try:
        novo = date(ano, mes, inicio.day)
    except ValueError:
        novo = primeiro
    return novo if novo <= fim else primeiro


def parse_board(board, contatos):
    listas = {l["id"]: l["name"] for l in board.get("lists", []) if not l.get("closed")}
    labels = {l["id"]: l["name"] for l in board.get("labels", [])}

    periodos = []
    avisos = []
    for card in board.get("cards", []):
        if card.get("closed"):
            continue
        if not MONTH_LIST_RE.match(listas.get(card.get("idList"), '')):
            continue
        if not card.get("start") or not card.get("due"):
            continue  # cartão de instrução/aviso, sem período

        posto = ''
        for label_id in card.get("idLabels", []):
            posto_etq = LABEL_TO_POSTO.get(labels.get(label_id, ''))
            if posto_etq:
                posto = posto_etq
                break

        nome_guerra = extrai_nome_guerra(card.get("desc"), card["name"])
        nome_completo, posto_contato = resolve_contato(nome_guerra, contatos)
        if not nome_completo:
            # nome de guerra de uma palavra só ("JANE"): tenta o título do
            # cartão, que costuma ser o nome completo
            nome_completo, posto_contato = resolve_contato(card["name"], contatos)
        if not nome_completo:
            # título com um nome a mais que o cadastro ("CÉLIA CRISTINA MARTINS
            # DA SILVA TEIXEIRA" x "CÉLIA MARTINS DA SILVA TEIXEIRA"): aceita o
            # único cadastro cujo nome inteiro está contido no título
            palavras = set(norm_key(card["name"]).split())
            cands = [c for c in contatos if len(norm_key(c["nome"]).split()) >= 3
                     and set(norm_key(c["nome"]).split()) <= palavras]
            if len(cands) == 1:
                nome_completo, posto_contato = cands[0]["nome"], cands[0]["posto"]
        if nome_completo:
            nome, posto = nome_completo, (posto_contato or posto)
        else:
            nome = nome_guerra
            avisos.append(
                f'"{nome_guerra}" (cartão "{card["name"]}") não foi encontrado (ou é '
                f'ambíguo) em contatos.json -- usando o nome de guerra sem resolver.'
            )

        inicio, fim = iso_to_br_date(card["start"]), iso_to_br_date(card["due"])
        d_ini, d_fim = (datetime.strptime(x, "%d/%m/%Y").date() for x in (inicio, fim))
        lista = listas.get(card.get("idList"), '')
        novo = corrige_inicio(lista, d_ini, d_fim)
        if novo:
            avisos.append(f'Cartão "{card["name"]}" (lista {lista}): início {inicio} lido como '
                          f'{novo:%d/%m/%Y} -- corrija a data de início no Trello.')
            inicio = novo.strftime("%d/%m/%Y")
        periodos.append({
            "nome": f"{posto} {nome}".strip(),
            "inicio": inicio,
            "fim": fim,
        })

    # Dois cartões diferentes podem descrever o mesmo período (observado no
    # quadro real: a mesma pessoa com um cartão igual em duas listas de mês
    # diferentes) -- se o nome resolvido e as duas datas são idênticos, é o
    # mesmo período repetido, não dois períodos distintos.
    vistos = set()
    periodos_unicos = []
    for p in periodos:
        chave = (p["nome"], p["inicio"], p["fim"])
        if chave in vistos:
            continue
        vistos.add(chave)
        periodos_unicos.append(p)

    periodos_unicos.sort(key=lambda p: (datetime.strptime(p["inicio"], "%d/%m/%Y"), p["nome"]))
    return periodos_unicos, avisos


def main():
    if len(sys.argv) < 2:
        print("Uso: python3 scripts/sync_ferias.py <BOARD_ID_OU_URL> [caminho_json_local]", file=sys.stderr)
        sys.exit(1)
    board_ref = sys.argv[1]

    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    data_dir = os.path.join(repo_root, "data")

    try:
        if len(sys.argv) >= 3:
            with open(sys.argv[2], encoding="utf-8") as f:
                board = json.load(f)
        else:
            board = fetch_board_json(board_ref)
    except Exception as e:
        print(f"ERRO: não foi possível ler o quadro Trello: {e}", file=sys.stderr)
        print("  Nada foi escrito -- data/ferias.json continua com os últimos dados válidos.", file=sys.stderr)
        sys.exit(2)

    contatos_path = os.path.join(data_dir, "contatos.json")
    contatos = []
    if os.path.exists(contatos_path):
        with open(contatos_path, encoding="utf-8") as f:
            contatos = json.load(f)

    periodos, avisos = parse_board(board, contatos)

    link_quadro = board.get("url") or f"https://trello.com/b/{extrai_board_id(board_ref)}"
    out = {
        "atualizadoEm": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "linkQuadro": link_quadro,
        "periodos": periodos,
    }
    gravar_se_mudou(os.path.join(data_dir, "ferias.json"), out, "atualizadoEm")

    print(f"OK: {len(periodos)} período(s) de férias lido(s).")

    # Férias mudaram: refaz o cruzamento com as escalas de todos os meses.
    resultado = auditoria.gerar(data_dir)
    r = resultado["resumo"]
    print(f"Auditoria do mês vigente: alta={r['alta']}, média={r['media']}, baixa={r['baixa']}.")
    if avisos:
        print(f"Avisos ({len(avisos)}):", file=sys.stderr)
        for a in avisos:
            print(f"  - {a}", file=sys.stderr)


if __name__ == "__main__":
    main()
