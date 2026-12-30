#!/usr/bin/env python3
"""
Sincroniza as escalas de servico da 1a Policlinica a partir dos documentos
Google Docs mantidos pela administracao (um por mes, compartilhados como
"qualquer pessoa com o link pode visualizar"), ou de um arquivo .md exportado
desses documentos (Arquivo > Fazer download > Markdown).

Cada mes vira um arquivo proprio em data/escalas/<AAAA-MM>.json, listado em
data/escalas/index.json -- sincronizar um mes nunca apaga os outros, entao o
site continua mostrando os meses anteriores para conferencia. data/escalas.json
continua existindo como copia do mes vigente (compatibilidade).

Tambem mantem data/contatos.json: adiciona militares novos encontrados na
escala (telefone em branco), sem nunca sobrescrever um telefone ja
cadastrado pela administracao. Ao final, regera data/auditoria.json.

Uso:
    python3 scripts/sync_escala.py <DOC_ID> [<DOC_ID> ...]
    python3 scripts/sync_escala.py --arquivo "12_2026 - Escala.md"

O DOC_ID e o trecho entre /d/ e /edit no link do Google Docs, por exemplo:
    https://docs.google.com/document/d/1DfpvDzd5cr31Xlbeb-xU32j6uXgPFpc2ZV7dRN1sYqM/edit
                                        \\_______________ DOC_ID ______________/

Se um documento tiver um problema que impeca a leitura correta (secao
faltando, data invalida), NADA daquele mes e gravado -- o site continua com os
ultimos dados validos dele ate o documento ser corrigido. Os outros meses sao
atualizados normalmente; o script termina com erro para a falha aparecer.
"""
import argparse
import os
import re
import sys
import urllib.request
from collections import Counter
from datetime import date, datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import auditoria  # noqa: E402
import alteracoes  # noqa: E402
from comum import (  # noqa: E402
    DATA_DIR, competencia_label, escolher_vigente, gravar_json, gravar_se_mudou,
    ler_json, mes_id, norm_key, split_rank,
)

WEEKDAYS_PT = [
    "segunda-feira", "terça-feira", "quarta-feira", "quinta-feira",
    "sexta-feira", "sábado", "domingo",
]

# Secoes reconhecidas no documento. Qualquer outra tabela/titulo (rascunhos,
# listas de apoio no fim do documento) e ignorada -- so o que estiver nesta
# lista entra no site.
SECTIONS = {
    "ASSISTENCIAL": {"id": "assistencial", "label": "Assistencial", "layout": "shift", "cols_total": 4, "unit": "turnos"},
    "OFICIAL DE DIA": {"id": "oficial", "label": "Oficial de Dia", "layout": "pair", "cols_total": 3, "unit": "designações", "cols": ["Oficial de Dia", "Sobreaviso"]},
    "SPA": {"id": "spa", "label": "SPA", "short": "Serviço de Pronto Atendimento (SPA)", "layout": "shift", "cols_total": 4, "unit": "turnos"},
    "PERMANÊNCIA": {"id": "permanencia", "label": "Permanência", "layout": "pair", "cols_total": 3, "unit": "designações", "cols": ["Permanência", "Sobreaviso"]},
    "ADMINISTRATIVO": {"id": "administrativo", "label": "Administrativo", "layout": "team", "cols_total": 3, "unit": "presenças"},
    "ENFERMAGEM": {"id": "enfermagem", "label": "Enfermagem", "layout": "team", "cols_total": 3, "unit": "presenças"},
}

# Titulo de tabela ("ESCALA DE OFICIAL DE DIA - DEZEMBRO/2026.") -> secao.
# O export Markdown do Google Docs poe o titulo como primeira linha da
# tabela, nao como cabecalho "#". Comparado sem acento.
TITLE_KEYWORDS = [
    (r'\bOFICIAL DE DIA\b', "OFICIAL DE DIA"),
    (r'\bASSISTENCIAL\b', "ASSISTENCIAL"),
    (r'\bPERMANENCIA\b', "PERMANÊNCIA"),
    (r'\bADMINISTRATIV', "ADMINISTRATIVO"),
    (r'\bENFERMAGEM\b', "ENFERMAGEM"),
    (r'\bSPA\b', "SPA"),
]

DATE_RE = re.compile(r'^(\d{1,2})/(\d{1,2})/(\d{4})\s*(?:-{1,2}|–|—)?\s*(.*)$')
TIME_RANGE_RE = re.compile(r'^(\d{1,2}h\s*[-–]\s*\d{1,2}h)\s*(.*)$', re.IGNORECASE)
RG_RE = re.compile(r',?\s*RG:?\s*[\d.]+\s*\.?\s*$', re.IGNORECASE)
ALIGN_ROW_RE = re.compile(r'^\|\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$')
HEADING_RE = re.compile(r'^#+\s+(.+?)\s*\*{0,2}\s*$')
CELL_SPLIT_RE = re.compile(r'(?<!\\)\|')


def clean_text(t):
    t = t.replace('\\*\\*', '').replace('**', '').replace('\\', '')
    return re.sub(r'\s+', ' ', t).strip()


# Prefixo de quadro/especialidade antes do posto (ex: "QOS/Méd/08 MAJ ...",
# "QOS/Méd/ 00 TEN CEL ...", "Q06/AxE/02 1° SGT ...", "Q00/97 SUBTEN ...",
# "TEMP/Fon/22 1° TEN ...") -- não faz parte do nome usado nas escalas.
QUADRO_RE = re.compile(r'^\s*(?:Q[A-Z0-9]{1,5}|TEMP)(?:\s*/\s*[^\s/]+){1,2}\s+', re.IGNORECASE)


def strip_rg(t):
    t = QUADRO_RE.sub('', t)
    return RG_RE.sub('', t).strip().rstrip(',').strip()


def raw_cells(line):
    return CELL_SPLIT_RE.split(line.strip())[1:-1]


def split_row(line, expected_cols):
    raw = line.strip()
    if not raw.startswith('|'):
        return None
    cells = [clean_text(p) for p in raw_cells(raw)]
    if len(cells) < expected_cols:
        cells = cells + [''] * (expected_cols - len(cells))
    return cells


def default_colmap(cfg):
    if cfg["layout"] == "shift":
        return {"nome": 1, "m": 2, "t": 3}
    if cfg["layout"] == "team":
        return {"nome": 1}
    return {"a": 1, "b": 2}


def build_colmap(cfg, header):
    """Localiza as colunas pelo cabecalho da tabela em vez de posicao fixa:
    o documento real tem colunas vazias extras (ex: Assistencial tem uma
    coluna em branco entre PROFISSIONAL e MANHA), que deslocariam M/T."""
    cm = default_colmap(cfg)
    h = [norm_key(c) for c in header]

    def achar(pred):
        return next((i for i, x in enumerate(h) if pred(x)), None)

    if cfg["layout"] == "shift":
        for chave, pred in (("nome", lambda x: "PROFISSIONAL" in x),
                            ("m", lambda x: x.startswith("MANHA")),
                            ("t", lambda x: x.startswith("TARDE"))):
            i = achar(pred)
            if i is not None:
                cm[chave] = i
    elif cfg["layout"] == "team":
        i = achar(lambda x: "EQUIPE" in x or "PROFISSIONAL" in x)
        if i is not None:
            cm["nome"] = i
    else:
        i = achar(lambda x: "SOBREAVISO" in x)
        if i is not None and i >= 2:
            cm["b"], cm["a"] = i, i - 1
    return cm


def section_from_title(cell):
    k = norm_key(clean_text(cell))
    if not k.startswith("ESCALA"):
        return None
    for pat, sec in TITLE_KEYWORDS:
        if re.search(pat, k):
            return sec
    return None


MESES_TITULO = ["JANEIRO", "FEVEREIRO", "MARCO", "ABRIL", "MAIO", "JUNHO", "JULHO",
                 "AGOSTO", "SETEMBRO", "OUTUBRO", "NOVEMBRO", "DEZEMBRO"]
MES_TITULO_RE = re.compile(r'\b(' + '|'.join(MESES_TITULO) + r')\s*/\s*(\d{4})\b')


def mes_do_titulo(cell):
    """(mês, ano) do título da tabela, ex. "ESCALA DO SPA - JANEIRO/2027." -> (1, 2027)."""
    m = MES_TITULO_RE.search(norm_key(clean_text(cell)))
    return (MESES_TITULO.index(m.group(1)) + 1, int(m.group(2))) if m else None


def is_feriado(cell):
    """Dia sem expediente: "FERIADO ..." ou "PONTO FACULTATIVO"."""
    u = norm_key(cell)
    return 'FERIADO' in u or 'PONTO FACULTATIVO' in u


def looks_like_person(cell):
    c = cell.strip()
    tm = TIME_RANGE_RE.match(c)
    if tm:
        c = tm.group(2)
    return bool(split_rank(c)[0])


def weekday_key(s):
    return norm_key(s).replace('-', ' ').split(' ')[0][:3] if s.strip() else ''


def parse_doc(text):
    """Devolve (secoes, problemas, avisos). problemas impedem a publicacao;
    avisos sao irregularidades contornadas que a administracao deve corrigir
    no documento."""
    text = text.lstrip('﻿').replace('\r\n', '\n').replace('\r', '\n')
    sections_out = []
    by_name = {}
    problemas, avisos = [], []
    cur_cfg = cur_days = cur_day = None
    titulo_mes = None   # (mês, ano) do título da tabela atual
    expect_cols = None
    colmap = {}
    seen_title_row = seen_header_row = False
    prev_is_row = False

    def flush_day():
        nonlocal cur_day
        if cur_day is not None and cur_days is not None:
            cur_days.append(cur_day)
        cur_day = None

    def start_section(name):
        nonlocal cur_cfg, cur_days, expect_cols, seen_title_row, seen_header_row, colmap
        cur_cfg = SECTIONS[name]
        colmap = default_colmap(cur_cfg)
        if name not in by_name:
            by_name[name] = []
            sections_out.append((cur_cfg, by_name[name]))
        cur_days = by_name[name]
        expect_cols = cur_cfg["cols_total"]
        seen_title_row = seen_header_row = False

    def end_section():
        nonlocal cur_cfg, cur_days
        flush_day()
        cur_cfg = cur_days = None

    for lineno, raw_line in enumerate(text.split('\n'), start=1):
        line = raw_line.rstrip()
        stripped = line.strip()

        heading = HEADING_RE.match(stripped)
        if heading:
            flush_day()
            name = clean_text(heading.group(1)).upper()
            if name in SECTIONS:
                start_section(name)
            else:
                end_section()
            prev_is_row = False
            continue

        if not stripped.startswith('|'):
            prev_is_row = False
            continue
        starts_table = not prev_is_row
        prev_is_row = True
        if ALIGN_ROW_RE.match(stripped):
            continue

        first_raw = (raw_cells(stripped) or [''])[0]
        title_sec = section_from_title(first_raw)
        if title_sec:
            flush_day()
            start_section(title_sec)
            titulo_mes = mes_do_titulo(first_raw)
            seen_title_row = True
            continue

        if cur_cfg is None:
            continue

        cells = split_row(line, expect_cols)
        if cells is None:
            continue

        # Tabela nova, sem titulo de secao, depois que a tabela atual ja
        # comecou: se nao parece continuacao da mesma escala (data ou celula
        # de data vazia), e outra coisa (ex: listas de apoio no fim do
        # documento) e encerra a secao.
        if starts_table and seen_header_row:
            if not (DATE_RE.match(cells[0]) or cells[0].strip() == ''):
                end_section()
                continue

        if not seen_title_row:
            seen_title_row = True
            continue
        if not seen_header_row:
            seen_header_row = True
            colmap = build_colmap(cur_cfg, cells)
            continue

        first = cells[0]
        offset = 0
        m = DATE_RE.match(first)
        if m:
            flush_day()
            dd, mm, yy = int(m.group(1)), int(m.group(2)), int(m.group(3))
            try:
                d = date(yy, mm, dd)
            except ValueError:
                problemas.append(f'{cur_cfg["label"]}, linha {lineno}: data inválida "{m.group(1)}/{m.group(2)}/{m.group(3)}".')
                continue
            wd_doc = weekday_key(m.group(4))
            # Ano digitado errado (ex.: "04/01/2026" numa tabela "JANEIRO/2027",
            # copiada do ano anterior): corrige para o ano do título quando o
            # mês confere e o dia da semana escrito bate com o ano do título.
            if titulo_mes and mm == titulo_mes[0] and yy != titulo_mes[1]:
                try:
                    d2 = date(titulo_mes[1], mm, dd)
                except ValueError:
                    d2 = None
                if d2 and (not wd_doc or wd_doc == weekday_key(WEEKDAYS_PT[d2.weekday()])):
                    avisos.append(f'{cur_cfg["label"]}, linha {lineno}: ano digitado errado em "{d.strftime("%d/%m/%Y")}" '
                                  f'— lido como {d2.strftime("%d/%m/%Y")} (título da tabela e dia da semana). Corrija no documento.')
                    d = d2
            dstr = d.strftime("%d/%m/%Y")
            wd = WEEKDAYS_PT[d.weekday()]
            if wd_doc and wd_doc != weekday_key(wd):
                avisos.append(f'{cur_cfg["label"]}, linha {lineno}: {dstr} está escrito como "{m.group(4).strip()}", mas é {wd}.')
            if not re.match(r'^\d{1,2}/\d{1,2}/\d{4}\s*(?:-{1,2}|–|—)', first) and m.group(4).strip():
                avisos.append(f'{cur_cfg["label"]}, linha {lineno}: falta o "-" entre a data e o dia da semana em "{first}".')
            cur_day = {"d": dstr, "wd": wd}
            if cur_cfg["layout"] == "shift":
                cur_day["r"] = []
            elif cur_cfg["layout"] == "team":
                cur_day["t"] = []
            else:
                cur_day["a"], cur_day["b"] = [], []
        else:
            if cur_day is None:
                continue
            c0 = cells[0].strip()
            if c0 and len(cells) > 1 and not looks_like_person(c0) and not is_feriado(c0) and looks_like_person(cells[1]):
                # texto solto na coluna de data (ex: um "f" digitado por engano)
                avisos.append(f'{cur_cfg["label"]}, linha {lineno}: texto "{c0}" na coluna de data foi ignorado (em {cur_day["d"]}).')
            elif c0:
                # linha malformada: a celula de data sumiu do texto exportado e
                # o conteudo real ja comeca em cells[0].
                offset = -1

        def col(nome):
            i = colmap[nome] + offset
            return cells[i] if 0 <= i < len(cells) else ''

        if cur_cfg["layout"] == "shift":
            name_cell, m_cell, t_cell = col("nome"), col("m"), col("t")
            if is_feriado(name_cell):
                cur_day["feriado"] = strip_rg(name_cell)
                continue
            if not name_cell.strip():
                continue
            s = (1 if m_cell.strip().upper() == 'X' else 0) | (2 if t_cell.strip().upper() == 'X' else 0)
            if s:
                cur_day["r"].append([strip_rg(name_cell), s])
        elif cur_cfg["layout"] == "team":
            name_cell = col("nome")
            if is_feriado(name_cell):
                cur_day["feriado"] = strip_rg(name_cell)
                continue
            if name_cell.strip():
                cur_day["t"].append(strip_rg(name_cell))
        else:
            for lado in ("a", "b"):
                cell = col(lado)
                if is_feriado(cell):
                    cur_day["feriado"] = strip_rg(cell)
                    continue
                tm = TIME_RANGE_RE.match(cell.strip())
                if tm:
                    cur_day[lado].append({"n": strip_rg(tm.group(2)), "t": tm.group(1).replace(' ', '')})
                elif cell.strip():
                    cur_day[lado].append({"n": strip_rg(cell)})

    flush_day()
    for _, days in sections_out:
        days.sort(key=lambda d: tuple(reversed([int(x) for x in d["d"].split('/')])))
    return sections_out, problemas, avisos


def dia_names(cfg, day):
    if cfg["layout"] == "shift":
        return [n for n, _ in day.get("r", [])]
    if cfg["layout"] == "team":
        return list(day.get("t", []))
    return [e["n"] for e in day.get("a", [])] + [e["n"] for e in day.get("b", [])]


def fetch_doc_text(doc_id):
    url = f"https://docs.google.com/document/d/{doc_id}/export?format=md"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read()
    return raw.decode("utf-8", errors="replace")


# ---------------------------------------------------------------------------
# Guia "FUNÇÕES" (fim do documento): função/especialidade de cada militar.
#   **FUNÇÕES ASSISTENCIAIS**  -> por dia da semana: | //2026 - segunda-feira | militar | | função |
#   **FUNÇÕES ENFERMAGEM** etc.-> fixa:              | militar | | função |
# ---------------------------------------------------------------------------
FUNCOES_TITULO_RE = re.compile(r'^\s*(?:\*\*)?\s*FUN[ÇC][ÕO]ES\b(.*?)(?:\*\*)?\s*$', re.IGNORECASE)
DIAS_SEMANA = ("segunda", "terca", "quarta", "quinta", "sexta", "sabado", "domingo")


def dia_semana_chave(texto):
    t = norm_key(texto).lower()
    for d in DIAS_SEMANA:
        if d in t:
            return d
    return None


def parse_funcoes(text):
    """Devolve {"porDiaSemana": {nome: {dia: função}}, "fixas": {nome: função}}.
    `nome` é o nome sem posto (como em contatos.json); `dia` é "segunda",
    "terca", ... Só a guia de funções assistenciais é por dia da semana."""
    por_dia, fixas = {}, {}
    grupo = None          # None = fora da guia; "assist" ou "fixa"
    dia_atual = None
    for raw in text.splitlines():
        linha = raw.strip()
        m = FUNCOES_TITULO_RE.match(linha) if not linha.startswith('|') else None
        if m:
            grupo = "assist" if "ASSIST" in norm_key(m.group(1)) else "fixa"
            dia_atual = None
            continue
        if grupo is None:
            continue
        if not linha.startswith('|'):
            if linha:            # parágrafo de texto: fim da guia atual
                grupo = None
            continue
        if ALIGN_ROW_RE.match(linha):
            continue
        celulas = [clean_text(c) for c in raw_cells(linha)]
        if grupo == "assist":
            if len(celulas) < 2:
                continue
            d = dia_semana_chave(celulas[0]) if celulas[0] else None
            if d:
                dia_atual = d
            militar, funcao = celulas[1], (next((c for c in reversed(celulas[2:]) if c), '') if len(celulas) > 2 else '')
            if norm_key(militar) in ("MILITAR", "") or not funcao or not dia_atual:
                continue
            _, nome = split_rank(strip_rg(militar))
            por_dia.setdefault(nome, {})[dia_atual] = funcao
        else:
            preenchidas = [c for c in celulas if c]
            if len(preenchidas) < 2:
                continue
            _, nome = split_rank(strip_rg(preenchidas[0]))
            fixas[nome] = preenchidas[-1]
    return {"porDiaSemana": por_dia, "fixas": fixas}


def herdar_funcoes(mes, data_dir):
    """Documento sem a guia FUNÇÕES: usa a do mês publicado mais recente
    anterior a este (as funções mudam pouco de um mês para o outro)."""
    f = mes.get("funcoes") or {}
    if f.get("porDiaSemana") or f.get("fixas"):
        return
    pasta = os.path.join(data_dir, "escalas")
    anteriores = sorted(n for n in os.listdir(pasta)
                        if re.match(r'^\d{4}-\d{2}\.json$', n) and n[:7] < mes["id"])
    for nome in reversed(anteriores):
        ant = ler_json(os.path.join(pasta, nome)) or {}
        fa = ant.get("funcoes") or {}
        if fa.get("porDiaSemana") or fa.get("fixas"):
            mes["funcoes"] = {"porDiaSemana": fa.get("porDiaSemana", {}), "fixas": fa.get("fixas", {}),
                              "herdadoDe": ant.get("id")}
            return


def aplicar_funcoes_manuais(mes, data_dir):
    """data/funcoes_manuais.json: funções definidas pela direção, que valem em
    todos os meses e prevalecem sobre a guia do documento."""
    manuais = ler_json(os.path.join(data_dir, "funcoes_manuais.json")) or {}
    if not (manuais.get("fixas") or manuais.get("porDiaSemana")):
        return
    f = mes.setdefault("funcoes", {"porDiaSemana": {}, "fixas": {}})
    f["fixas"] = {**f.get("fixas", {}), **manuais.get("fixas", {})}
    for nome, dias in (manuais.get("porDiaSemana") or {}).items():
        f.setdefault("porDiaSemana", {}).setdefault(nome, {}).update(dias)


def build_mes_json(sections, fonte, avisos, funcoes=None):
    month_counts = Counter()
    out_sections = []
    for cfg, days in sections:
        entry = dict(cfg)
        entry["days"] = days
        out_sections.append(entry)
        for d in days:
            _, mm, yy = (int(x) for x in d["d"].split('/'))
            month_counts[(mm, yy)] += 1

    (mm, yy), _ = month_counts.most_common(1)[0]
    doc_id = fonte.get("docId")
    return {
        "id": mes_id(mm, yy),
        "competencia": competencia_label(mm, yy),
        "atualizadoEm": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "fonte": fonte,
        "docId": doc_id,
        "linkEdicao": f"https://docs.google.com/document/d/{doc_id}/edit" if doc_id else None,
        "avisosDocumento": avisos,
        "escalas": out_sections,
        "funcoes": funcoes or {"porDiaSemana": {}, "fixas": {}},
    }


def merge_contatos(sections, path):
    existing = ler_json(path, [])
    by_key = {norm_key(c["nome"]): c for c in existing}

    for cfg, days in sections:
        for day in days:
            for raw in dia_names(cfg, day):
                posto, nome = split_rank(raw)
                key = norm_key(nome)
                if key not in by_key:
                    novo = {
                        "id": key.replace(' ', '_').lower(),
                        "posto": posto,
                        "nome": nome,
                        "whatsapp": "",
                    }
                    by_key[key] = novo
                    existing.append(novo)

    existing.sort(key=lambda c: norm_key(c["nome"]))
    gravar_json(path, existing)


def atualizar_indice(data_dir):
    pasta = os.path.join(data_dir, "escalas")
    meses = []
    for nome in sorted(os.listdir(pasta)):
        if not re.match(r'^\d{4}-\d{2}\.json$', nome):
            continue
        d = ler_json(os.path.join(pasta, nome))
        meses.append({
            "id": d["id"],
            "competencia": d["competencia"],
            "arquivo": f"escalas/{nome}",
            "atualizadoEm": d.get("atualizadoEm"),
        })
    meses.sort(key=lambda m: m["id"], reverse=True)
    vigente = escolher_vigente([m["id"] for m in meses])
    gravar_json(os.path.join(pasta, "index.json"), {"vigente": vigente, "meses": meses})
    if vigente:
        atual = ler_json(os.path.join(pasta, f"{vigente}.json"))
        gravar_se_mudou(os.path.join(data_dir, "escalas.json"), atual, "atualizadoEm")
    return vigente, meses


def main():
    ap = argparse.ArgumentParser(description="Sincroniza escalas mensais (Google Docs/Markdown) para data/escalas/.")
    ap.add_argument("doc_ids", nargs="*", help="IDs dos documentos Google Docs (um por mês)")
    ap.add_argument("--arquivo", action="append", default=[], help="arquivo .md exportado do Google Docs (pode repetir)")
    ap.add_argument("--data-dir", default=DATA_DIR)
    args = ap.parse_args()
    if not args.doc_ids and not args.arquivo:
        ap.error("informe ao menos um DOC_ID ou --arquivo")

    fontes = [("doc", d) for d in args.doc_ids] + [("arquivo", a) for a in args.arquivo]
    resultados, falhas = [], []
    for tipo, ref in fontes:
        try:
            if tipo == "doc":
                text = fetch_doc_text(ref)
                fonte = {"tipo": "google-docs", "docId": ref}
            else:
                with open(ref, encoding="utf-8") as f:
                    text = f.read()
                fonte = {"tipo": "arquivo", "nome": os.path.basename(ref)}
        except Exception as e:
            falhas.append(f"{ref}: não foi possível ler ({e}).")
            continue

        sections, problemas, avisos = parse_doc(text)
        found_ids = {cfg["id"] for cfg, _ in sections}
        absent = [cfg["label"] for cfg in SECTIONS.values() if cfg["id"] not in found_ids]
        empty = [cfg["label"] for cfg, days in sections if not days]
        if absent:
            problemas.append(f"Seções não encontradas: {', '.join(absent)}.")
        if empty:
            problemas.append(f"Seções sem nenhum dia: {', '.join(empty)}.")
        if problemas:
            falhas.extend(f"{ref}: {p}" for p in problemas)
            continue
        resultados.append((ref, sections, build_mes_json(sections, fonte, avisos, parse_funcoes(text))))

    data_dir = args.data_dir
    for ref, sections, mes in resultados:
        destino = os.path.join(data_dir, "escalas", f"{mes['id']}.json")
        herdar_funcoes(mes, data_dir)
        aplicar_funcoes_manuais(mes, data_dir)
        mes["alteracoes"] = alteracoes.acumular(ler_json(destino), mes)
        mudou = gravar_se_mudou(destino, mes, "atualizadoEm")
        merge_contatos(sections, os.path.join(data_dir, "contatos.json"))
        total_dias = sum(len(d) for _, d in sections)
        print(f"OK: {mes['competencia']} — {len(sections)} escalas, {total_dias} dias ({ref}){'' if mudou else ' — sem alterações'}.")
        for a in mes["avisosDocumento"]:
            print(f"  aviso: {a}")

    if not resultados:
        print("ERRO: nenhum documento pôde ser lido:", file=sys.stderr)
        for f in falhas:
            print(f"  - {f}", file=sys.stderr)
        sys.exit(2)

    vigente, meses = atualizar_indice(data_dir)
    print(f"Meses publicados: {', '.join(m['competencia'] for m in meses)} (vigente: {vigente}).")

    resultado = auditoria.gerar(data_dir)
    r = resultado["resumo"]
    print(f"Auditoria do mês vigente: alta={r['alta']}, média={r['media']}, baixa={r['baixa']}.")

    if falhas:
        print("ERRO: não foi possível reconhecer corretamente o(s) documento(s):", file=sys.stderr)
        for f in falhas:
            print(f"  - {f}", file=sys.stderr)
        print("  Nada desse(s) documento(s) foi gravado -- o site continua com os últimos dados válidos deles.", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
