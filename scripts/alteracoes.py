"""
Histórico de alterações de uma escala já publicada.

A cada sincronização, o mês novo é comparado com o que estava publicado.
Cada diferença (militar que entrou, saiu ou mudou de turno/função num dia,
ou dia que virou/deixou de ser feriado) vira um registro em
"alteracoes" no próprio arquivo do mês (data/escalas/AAAA-MM.json). O site
usa esses registros para marcar "alterado em dd/mm" no dia e no militar,
para quem já tinha conferido a escala perceber a mudança.

Os registros antigos são mantidos (até LIMITE); a primeira publicação de
um mês não gera registros.
"""
import re

from comum import norm_key, pessoa_key

LIMITE = 400


def _rotulos(sc, day):
    """{chave_pessoa: (nome_completo, descricao_da_função)} de um dia."""
    out = {}
    if not day:
        return out
    if sc["layout"] == "shift":
        for n, s in day.get("r", []):
            turnos = [t for bit, t in ((1, "Manhã"), (2, "Tarde")) if s & bit]
            out[pessoa_key(n)] = (n, " e ".join(turnos) or "—")
    elif sc["layout"] == "team":
        for n in day.get("t", []):
            out[pessoa_key(n)] = (n, "Equipe do dia")
    else:
        cols = sc.get("cols") or ["", ""]
        for idx, lado in enumerate(("a", "b")):
            for e in day.get(lado, []):
                desc = cols[idx] + (f" ({e['t']})" if e.get("t") else "")
                k = pessoa_key(e["n"])
                if k in out:  # mesma pessoa nas duas colunas do dia
                    desc = f"{out[k][1]} e {desc}"
                out[k] = (e["n"], desc)
    return out


def _so_letras(t):
    return re.sub(r'[^A-Z0-9]+', ' ', norm_key(t)).strip() if t else None


def comparar(antigo, novo, em):
    """Lista de alterações entre duas versões do mesmo mês."""
    if not antigo or antigo.get("id") != novo.get("id"):
        return []
    velhas = {sc["id"]: sc for sc in antigo.get("escalas", [])}
    regs = []
    for sc in novo.get("escalas", []):
        sv = velhas.get(sc["id"])
        if not sv:
            continue
        dias_v = {d["d"]: d for d in sv["days"]}
        dias_n = {d["d"]: d for d in sc["days"]}
        for data in sorted(set(dias_v) | set(dias_n), key=lambda s: s.split("/")[::-1]):
            dv, dn = dias_v.get(data), dias_n.get(data)
            base = {"em": em, "escala": sc["id"], "escalaLabel": sc["label"], "data": data}
            fv, fn = (dv or {}).get("feriado"), (dn or {}).get("feriado")
            if _so_letras(fv) != _so_letras(fn):  # ignora só pontuação ("FERIADO - NATAL")
                regs.append({**base, "tipo": "feriado", "antes": fv, "depois": fn})
            pv, pn = _rotulos(sv, dv), _rotulos(sc, dn)
            for k in sorted(pn.keys() - pv.keys()):
                regs.append({**base, "tipo": "entrou", "nome": pn[k][0], "depois": pn[k][1]})
            for k in sorted(pv.keys() - pn.keys()):
                regs.append({**base, "tipo": "saiu", "nome": pv[k][0], "antes": pv[k][1]})
            for k in sorted(pv.keys() & pn.keys()):
                if pv[k][1] != pn[k][1]:
                    regs.append({**base, "tipo": "mudou", "nome": pn[k][0], "antes": pv[k][1], "depois": pn[k][1]})
    return regs


def acumular(antigo, novo):
    """Devolve o histórico completo para gravar em novo["alteracoes"]."""
    anteriores = list((antigo or {}).get("alteracoes") or []) if antigo and antigo.get("id") == novo.get("id") else []
    regs = anteriores + comparar(antigo, novo, novo["atualizadoEm"])
    return regs[-LIMITE:]
