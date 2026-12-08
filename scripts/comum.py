"""
Funcoes compartilhadas pelos scripts de sincronizacao e auditoria:
normalizacao de nomes, separacao posto/nome, datas e caminhos dos dados.
"""
import json
import os
import re
import unicodedata
from datetime import date, datetime

try:
    from zoneinfo import ZoneInfo
    TZ_BR = ZoneInfo("America/Sao_Paulo")
except Exception:  # pragma: no cover
    TZ_BR = None

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(REPO_ROOT, "data")

MESES_PT = [
    "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
    "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro",
]

# Mesmas abreviacoes reconhecidas pelo site (RANKS em index.html).
RANK_PATTERNS = [
    r'^TEN\s+CEL\b',
    r'^SUBTEN\b',
    r'^[1-3][°º]\s*TEN\b',
    r'^[1-3][°º]\s*SGT\b',
    r'^CEL\b',
    r'^MAJ\b',
    r'^CAP\b',
    r'^SGT\b',
    r'^TEN\b',
]


def norm_key(s):
    s = unicodedata.normalize('NFD', s or '')
    s = ''.join(c for c in s if unicodedata.category(c) != 'Mn')
    return re.sub(r'\s+', ' ', s).strip().upper()


def split_rank(name):
    n = re.sub(r'\s+', ' ', name or '').strip()
    for pat in RANK_PATTERNS:
        m = re.match(pat, n, re.IGNORECASE)
        if m:
            return m.group(0).strip().upper(), n[m.end():].strip()
    return '', n


def pessoa_key(nome_com_posto):
    """Chave usada para cruzar a mesma pessoa entre escalas, ferias e
    contatos: o nome sem o posto, sem acento, maiusculo."""
    return norm_key(split_rank(nome_com_posto)[1])


def parse_br_date(s):
    d, m, y = s.split('/')
    return date(int(y), int(m), int(d))


def hoje_br():
    agora = datetime.now(TZ_BR) if TZ_BR else datetime.now()
    return agora.date()


def mes_id(mm, yy):
    return f"{yy}-{mm:02d}"


def competencia_label(mm, yy):
    return f"{MESES_PT[mm - 1]}/{yy}"


def ler_json(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def gravar_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


def escolher_vigente(ids, hoje=None):
    """Mes vigente: o mes de hoje, se publicado; senao o mais recente que
    ja comecou; senao o primeiro disponivel."""
    if not ids:
        return None
    hoje = hoje or hoje_br()
    atual = mes_id(hoje.month, hoje.year)
    ordenados = sorted(ids)
    if atual in ordenados:
        return atual
    passados = [i for i in ordenados if i <= atual]
    return passados[-1] if passados else ordenados[0]


def gravar_se_mudou(path, obj, campo_tempo):
    """Grava obj, mas mantém o carimbo de tempo antigo (campo_tempo) se nada
    mais mudou -- evita um commit por hora no GitHub Actions sem alteração
    real. Devolve True se o conteúdo mudou."""
    antigo = ler_json(path)
    if isinstance(antigo, dict) and campo_tempo in antigo:
        a = {k: v for k, v in antigo.items() if k != campo_tempo}
        b = {k: v for k, v in obj.items() if k != campo_tempo}
        if a == b:
            obj = dict(obj)
            obj[campo_tempo] = antigo[campo_tempo]
            gravar_json(path, obj)
            return False
    gravar_json(path, obj)
    return True
