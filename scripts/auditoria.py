#!/usr/bin/env python3
"""
Roda verificacoes automaticas sobre todos os meses publicados
(data/escalas/<AAAA-MM>.json), cruzando com data/ferias.json, e gera
data/auditoria.json para a pagina auditoria.html do site.

Verificacoes (por mes):
  - conflito_ferias: militar escalado num dia em que esta de ferias segundo
    o Trello. A escala NAO e alterada -- o lancamento continua no site,
    marcado como "FÉRIAS", para a administracao conferir e corrigir na fonte
    (um nome resolvido errado nas ferias nunca apaga ninguem da escala).
  - dia_sem_profissional: um dia existe na escala mas ficou sem ninguem.
  - feriado_sem_cobertura: Oficial de Dia/Permanência com o dia marcado
    como feriado e ninguém lançado (feriado não dispensa serviço 24h).
  - lacuna_cobertura: em escalas de cobertura 24h (Oficial de Dia,
    Permanencia), falta uma data do mes -- elas devem cobrir todo dia.
  - nome_parecido: dois nomes distintos grafados de forma muito parecida
    (possivel erro de digitacao gerando duas "pessoas" para o mesmo militar).
  - feriado_inconsistente / feriado_fora_calendario / feriado_nao_marcado:
    confere a marcação de feriados contra o calendário (scripts/feriados.py:
    nacionais, estaduais RJ e municipais Rio) -- feriado marcado só em
    algumas escalas, dia marcado como feriado que não é feriado oficial, ou
    feriado oficial que nenhuma escala marcou.
  - documento: irregularidades no documento de origem que o leitor
    contornou (data sem hifen, texto solto na coluna de data, dia da semana
    errado) -- vale corrigir no Google Docs.

Chamado automaticamente por sync_escala.py e sync_ferias.py; tambem pode
ser rodado sozinho:
    python3 scripts/auditoria.py
"""
import calendar
import difflib
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import feriados as cal  # noqa: E402
from comum import (  # noqa: E402
    DATA_DIR, escolher_vigente, gravar_se_mudou, ler_json, norm_key,
    parse_br_date, pessoa_key,
)

# Escalas de cobertura 24h: devem ter uma entrada para cada dia do mes, sem
# nenhuma lacuna.
COBERTURA_24H = {"oficial", "permanencia"}
ORDEM_SEV = {"alta": 0, "media": 1, "baixa": 2}


def dia_names(sc, day):
    if sc["layout"] == "shift":
        return [n for n, _ in day.get("r", [])]
    if sc["layout"] == "team":
        return list(day.get("t", []))
    return [e["n"] for e in day.get("a", [])] + [e["n"] for e in day.get("b", [])]


def dia_vazio(sc, day):
    if "feriado" in day:
        return False
    return len(dia_names(sc, day)) == 0


def checar_lacunas(sc):
    achados = []
    datas = set()
    anos_meses = set()
    for day in sc["days"]:
        dd, mm, yy = (int(x) for x in day["d"].split('/'))
        datas.add((dd, mm, yy))
        anos_meses.add((mm, yy))
    for mm, yy in anos_meses:
        _, ultimo_dia = calendar.monthrange(yy, mm)
        for dd in range(1, ultimo_dia + 1):
            if (dd, mm, yy) not in datas:
                achados.append({
                    "severidade": "media",
                    "tipo": "lacuna_cobertura",
                    "escalaId": sc["id"],
                    "data": f"{dd:02d}/{mm:02d}/{yy}",
                    "descricao": f"{sc['label']} é escala de cobertura 24h e não tem ninguém lançado em {dd:02d}/{mm:02d}/{yy}.",
                })
    return achados


def checar_dias_vazios(sc):
    achados = [{
        "severidade": "alta",
        "tipo": "dia_sem_profissional",
        "escalaId": sc["id"],
        "data": day["d"],
        "descricao": f"{sc['label']}: {day['d']} ({day['wd']}) está sem nenhum profissional lançado.",
    } for day in sc["days"] if dia_vazio(sc, day)]
    # Feriado dispensa o expediente, mas não o serviço 24h: Oficial de Dia e
    # Permanência marcados como feriado sem ninguém ficam descobertos.
    if sc["id"] in COBERTURA_24H:
        achados += [{
            "severidade": "alta",
            "tipo": "feriado_sem_cobertura",
            "escalaId": sc["id"],
            "data": day["d"],
            "descricao": (
                f"{sc['label']} é serviço 24h, mas {day['d']} ({day['wd']}) está marcado como "
                f"\"{day['feriado']}\" sem ninguém lançado."
            ),
        } for day in sc["days"] if "feriado" in day and not dia_names(sc, day)]
    return achados


def _lista(nomes):
    nomes = list(nomes)
    return nomes[0] if len(nomes) == 1 else ", ".join(nomes[:-1]) + " e " + nomes[-1]


def checar_feriados(escalas):
    """Marcação de feriados x calendário oficial, comparando as escalas de
    expediente entre si (as de cobertura 24h trabalham em feriado e têm
    verificação própria)."""
    expediente = [sc for sc in escalas if sc["id"] not in COBERTURA_24H]
    por_data = {}
    for sc in expediente:
        for day in sc["days"]:
            info = por_data.setdefault(day["d"], {"marcou": [], "trabalha": []})
            if "feriado" in day:
                info["marcou"].append(sc["label"])
                if "FACULTATIVO" in norm_key(day["feriado"]):
                    info.setdefault("facultativo", True)
                else:
                    info["facultativo"] = False
            elif dia_names(sc, day):
                info["trabalha"].append(sc["label"])
    anos = {parse_br_date(d).year for d in por_data}
    oficiais, facultativos = {}, {}
    for ano in anos:
        oficiais.update(cal.feriados(ano))
        facultativos.update(cal.pontos_facultativos(ano))

    achados = []
    for data, info in sorted(por_data.items(), key=lambda kv: kv[0].split("/")[::-1]):
        dt = parse_br_date(data)
        oficial = oficiais.get(dt)
        marcou, trabalha = info["marcou"], info["trabalha"]
        base = {"tipo": None, "escalaId": None, "data": data}
        if oficial:
            nome, esfera = oficial
            if marcou and trabalha:
                achados.append({**base, "severidade": "media", "tipo": "feriado_inconsistente",
                    "descricao": f"{data} é feriado {esfera} ({nome}): está marcado como feriado em "
                                 f"{_lista(marcou)}, mas {_lista(trabalha)} têm militares escalados. "
                                 f"Confirme se haverá expediente."})
            elif not marcou and trabalha:
                achados.append({**base, "severidade": "baixa", "tipo": "feriado_nao_marcado",
                    "descricao": f"{data} é feriado {esfera} ({nome}), mas nenhuma escala o marcou como "
                                 f"feriado ({_lista(trabalha)} têm militares escalados). Confirme se haverá expediente."})
        elif marcou and not info.get("facultativo"):
            fac = facultativos.get(dt)
            motivo = f"é ponto facultativo ({fac})" if fac else "não consta do calendário"
            resto = f"; {_lista(trabalha)} trabalham normalmente" if trabalha else ""
            achados.append({**base, "severidade": "media", "tipo": "feriado_fora_calendario",
                "descricao": f"{data} está marcado como feriado em {_lista(marcou)}, mas não é feriado "
                             f"oficial: {motivo}{resto}. Se for ponto facultativo, vale escrever "
                             f"\"PONTO FACULTATIVO\" na escala."})
    return achados


def checar_nomes_parecidos(escalas):
    nomes = sorted({norm_key(n) for sc in escalas for day in sc["days"] for n in dia_names(sc, day)})
    achados = []
    for i, a in enumerate(nomes):
        for b in nomes[i + 1:]:
            ratio = difflib.SequenceMatcher(None, a, b).ratio()
            if ratio >= 0.90 and abs(len(a) - len(b)) <= 3:
                achados.append({
                    "severidade": "baixa",
                    "tipo": "nome_parecido",
                    "escalaId": None,
                    "data": None,
                    "descricao": f'Nomes parecidos podem ser a mesma pessoa grafada diferente: "{a}" e "{b}".',
                })
    return achados


def carregar_periodos(ferias):
    periodos = []
    for p in (ferias or {}).get("periodos", []):
        try:
            periodos.append({
                "key": pessoa_key(p["nome"]),
                "nome": p["nome"],
                "inicio": parse_br_date(p["inicio"]),
                "fim": parse_br_date(p["fim"]),
            })
        except (KeyError, ValueError):
            continue
    return periodos


def checar_conflitos_ferias(sc, periodos):
    if not periodos:
        return []
    achados = []
    for day in sc["days"]:
        d = parse_br_date(day["d"])
        vistos = set()
        for nome in dia_names(sc, day):
            key = pessoa_key(nome)
            if key in vistos:
                continue
            for p in periodos:
                if p["key"] == key and p["inicio"] <= d <= p["fim"]:
                    vistos.add(key)
                    achados.append({
                        "severidade": "alta",
                        "tipo": "conflito_ferias",
                        "escalaId": sc["id"],
                        "data": day["d"],
                        "nome": nome,
                        "descricao": (
                            f'{nome} está escalado(a) em {sc["label"]} em {day["d"]}, mas está de férias '
                            f'de {p["inicio"]:%d/%m/%Y} a {p["fim"]:%d/%m/%Y} (Trello).'
                        ),
                    })
                    break
    return achados


def auditar_mes(mes, periodos):
    achados = []
    for sc in mes["escalas"]:
        achados.extend(checar_conflitos_ferias(sc, periodos))
        achados.extend(checar_dias_vazios(sc))
        if sc["id"] in COBERTURA_24H:
            achados.extend(checar_lacunas(sc))
    achados.extend(checar_nomes_parecidos(mes["escalas"]))
    achados.extend(checar_feriados(mes["escalas"]))
    for aviso in mes.get("avisosDocumento") or []:
        achados.append({
            "severidade": "media",
            "tipo": "documento",
            "escalaId": None,
            "data": None,
            "descricao": aviso,
        })

    def chave(a):
        data = a.get("data")
        data_ord = tuple(reversed(data.split('/'))) if data else ("9999",)
        return (ORDEM_SEV.get(a["severidade"], 9), data_ord)

    achados.sort(key=chave)
    for a in achados:
        a["mes"] = mes["id"]
    resumo = {"alta": 0, "media": 0, "baixa": 0}
    for a in achados:
        resumo[a["severidade"]] = resumo.get(a["severidade"], 0) + 1
    return {"id": mes["id"], "competencia": mes["competencia"], "resumo": resumo, "achados": achados}


def gerar(data_dir=DATA_DIR):
    indice = ler_json(os.path.join(data_dir, "escalas", "index.json"), {"meses": []})
    periodos = carregar_periodos(ler_json(os.path.join(data_dir, "ferias.json"), {}))

    meses = []
    for m in indice.get("meses", []):
        mes = ler_json(os.path.join(data_dir, m["arquivo"]))
        if mes:
            meses.append(auditar_mes(mes, periodos))

    vigente = indice.get("vigente") or escolher_vigente([m["id"] for m in meses])
    atual = next((m for m in meses if m["id"] == vigente), None)
    resultado = {
        "geradoEm": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "vigente": vigente,
        # resumo/achados do topo = mes vigente (o contador vermelho do site)
        "resumo": atual["resumo"] if atual else {"alta": 0, "media": 0, "baixa": 0},
        "achados": atual["achados"] if atual else [],
        "meses": meses,
    }
    gravar_se_mudou(os.path.join(data_dir, "auditoria.json"), resultado, "geradoEm")
    return resultado


def main():
    r = gerar()
    for m in r["meses"]:
        s = m["resumo"]
        print(f"{m['competencia']}: {len(m['achados'])} achados (alta={s['alta']}, média={s['media']}, baixa={s['baixa']})")


if __name__ == "__main__":
    main()
