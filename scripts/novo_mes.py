#!/usr/bin/env python3
"""
Inclui no site a escala de um mês novo (um Google Docs por mês).

Duas etapas, para respeitar a regra "prévia antes, publicação depois":

  1) Prévia (padrão): lê o documento (exportado em Markdown), roda o mesmo
     leitor da sincronização numa CÓPIA de data/ e imprime um relatório --
     escalas e dias encontrados, avisos do documento, achados da auditoria e
     militares novos sem WhatsApp. Nada no repositório muda. A cópia fica em
     --saida para montar a prévia do site.

         python3 scripts/novo_mes.py --doc-id <ID> --arquivo mes.md --saida /tmp/previa

  2) Aplicar (depois de aprovado): grava o mês em data/ e acrescenta o ID do
     documento na lista DOC_IDS do workflow, para a sincronização automática
     passar a acompanhar o mês.

         python3 scripts/novo_mes.py --doc-id <ID> --arquivo mes.md --aplicar

Sem --arquivo, baixa o documento pelo link público de exportação (exige o
documento compartilhado como "qualquer pessoa com o link pode visualizar").
O arquivo .md exportado contém RG dos militares: nunca o coloque no
repositório (o site publica só os nomes).
"""
import argparse
import json
import os
import re
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sync_escala  # noqa: E402
from comum import DATA_DIR, REPO_ROOT, ler_json, norm_key  # noqa: E402

WORKFLOW = os.path.join(REPO_ROOT, ".github", "workflows", "sync-escala.yml")
DOC_IDS_RE = re.compile(r"(DOC_IDS: \$\{\{ vars\.ESCALA_DOC_IDS \|\| ')([^']*)(' \}\})")
DOC_ID_RE = re.compile(r"/document/d/([A-Za-z0-9_-]{20,})")


def extrai_doc_id(ref):
    m = DOC_ID_RE.search(ref)
    return m.group(1) if m else ref.strip()


def rodar_sync(doc_id, texto, data_dir):
    """Roda sync_escala.main() sobre `texto` gravando em `data_dir`.
    Devolve o código de saída (0 = ok, 2 = documento com problema)."""
    original = sync_escala.fetch_doc_text
    if texto is not None:
        sync_escala.fetch_doc_text = lambda _id: texto
    argv = sys.argv
    sys.argv = ["sync_escala.py", "--data-dir", data_dir, doc_id]
    try:
        sync_escala.main()
        return 0
    except SystemExit as e:
        return e.code or 0
    finally:
        sys.argv = argv
        sync_escala.fetch_doc_text = original


def mes_do_documento(doc_id, data_dir):
    pasta = os.path.join(data_dir, "escalas")
    for nome in sorted(os.listdir(pasta)):
        if re.match(r"^\d{4}-\d{2}\.json$", nome):
            d = ler_json(os.path.join(pasta, nome))
            if d.get("docId") == doc_id:
                return d
    return None


def relatorio(doc_id, data_dir, contatos_antes):
    mes = mes_do_documento(doc_id, data_dir)
    if not mes:
        print("\nNenhum mês foi gravado a partir deste documento (veja os erros acima).")
        return None
    print(f"\n=== {mes['competencia']} ({mes['id']}) ===")
    for sc in mes["escalas"]:
        dias = sc["days"]
        feriados = [f"{d['d'][:5]} {d['feriado']}" for d in dias if d.get("feriado")]
        vazios = [d["d"][:5] for d in dias if not d.get("feriado")
                  and not any(d.get(k) for k in ("r", "t", "a", "b"))]
        linha = f"- {sc['label']}: {len(dias)} dias ({dias[0]['d'][:5]} a {dias[-1]['d'][:5]})" if dias else f"- {sc['label']}: 0 dias"
        if feriados:
            linha += f"; feriados/sem expediente: {', '.join(feriados)}"
        if vazios:
            linha += f"; SEM NINGUÉM: {', '.join(vazios)}"
        print(linha)
    avisos = mes.get("avisosDocumento") or []
    print(f"\nAvisos do documento ({len(avisos)}):")
    for a in avisos:
        print(f"  - {a}")

    aud = ler_json(os.path.join(data_dir, "auditoria.json"), {})
    achados = next((m for m in aud.get("meses", []) if m["id"] == mes["id"]), None)
    if achados:
        r = achados["resumo"]
        print(f"\nAuditoria: alta={r['alta']}, média={r['media']}, baixa={r['baixa']}")
        for a in achados["achados"]:
            print(f"  - [{a['severidade']}] {a['descricao']}")

    contatos = ler_json(os.path.join(data_dir, "contatos.json"), [])
    antes = {norm_key(c["nome"]) for c in contatos_antes}
    novos = [c for c in contatos if norm_key(c["nome"]) not in antes]
    sem_whats = [c for c in contatos if not c.get("whatsapp")]
    if novos:
        print(f"\nMilitares novos (ainda sem WhatsApp no site) — {len(novos)}:")
        for c in novos:
            print(f"  - {c['posto']} {c['nome']}".rstrip())
        print("  Confira se não é o mesmo militar grafado diferente (posto, acento, nome a mais).")
    elif sem_whats:
        print(f"\nMilitares sem WhatsApp cadastrado: {len(sem_whats)}")
    return mes


def incluir_no_workflow(doc_id):
    with open(WORKFLOW, encoding="utf-8") as f:
        txt = f.read()
    m = DOC_IDS_RE.search(txt)
    if not m:
        print("AVISO: não achei a linha DOC_IDS no workflow; inclua o ID manualmente.", file=sys.stderr)
        return False
    ids = m.group(2).split()
    if doc_id in ids:
        print("Workflow: o documento já estava na lista de sincronização.")
        return False
    novo = m.group(1) + " ".join(ids + [doc_id]) + m.group(3)
    with open(WORKFLOW, "w", encoding="utf-8") as f:
        f.write(txt[:m.start()] + novo + txt[m.end():])
    print("Workflow: documento incluído na sincronização automática.")
    return True


def main():
    ap = argparse.ArgumentParser(description="Prévia/inclusão da escala de um mês novo.")
    ap.add_argument("--doc-id", required=True, help="ID ou link do Google Docs do mês")
    ap.add_argument("--arquivo", help="documento exportado em Markdown (sem isso, baixa pelo link público)")
    ap.add_argument("--saida", help="pasta da prévia (cópia de data/); padrão: data_previa/ ao lado do arquivo")
    ap.add_argument("--aplicar", action="store_true", help="grava em data/ e inclui o documento no workflow")
    args = ap.parse_args()

    doc_id = extrai_doc_id(args.doc_id)
    texto = None
    if args.arquivo:
        with open(args.arquivo, encoding="utf-8") as f:
            texto = f.read()

    contatos_antes = ler_json(os.path.join(DATA_DIR, "contatos.json"), [])
    if args.aplicar:
        destino = DATA_DIR
    else:
        base = args.saida or os.path.join(os.path.dirname(os.path.abspath(args.arquivo or ".")), "data_previa")
        if os.path.exists(base):
            shutil.rmtree(base)
        shutil.copytree(DATA_DIR, base)
        destino = base

    codigo = rodar_sync(doc_id, texto, destino)
    mes = relatorio(doc_id, destino, contatos_antes)

    if args.aplicar:
        if mes and codigo == 0:
            incluir_no_workflow(doc_id)
        else:
            print("\nNada incluído no workflow: o documento teve problema de leitura.", file=sys.stderr)
    else:
        print(f"\nPrévia gravada em: {destino}")
        print("Nada foi alterado em data/ nem no workflow.")
    sys.exit(codigo)


if __name__ == "__main__":
    main()
