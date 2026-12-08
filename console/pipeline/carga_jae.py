#!/usr/bin/env python3
"""Carga do Jaé no lake do ao vivo: transações reais do dia, por linha, do BigQuery rj-smtr.bilhetagem.transacao.

O Jaé não tem fonte em tempo real: no BigQuery as transações chegam com horas de atraso (em 28/11/2026 às 17h,
o dia ia até 10h09). Por isso entra por carga, não pelo coletor. Grava lake/vivo/<linha>/bruto/jae/<dia>.csv
(dia em hora do Rio, as mesmas colunas da extração do replay, sem colunas protegidas) e, com --vps, envia para o
lake do coletor na VPS numa conexão só. O coletor (pipeline/ao_vivo.py) junta o arquivo na volta seguinte e liga
cada embarque à viagem, quando a hora do embarque cai dentro da janela do GPS.

  .venv/bin/python pipeline/carga_jae.py --projeto <gcp>                         # hoje, linhas do app, só no lake local
  .venv/bin/python pipeline/carga_jae.py --projeto <gcp> --dia 2026-11-27 --vps root@<vps>

Precisa do bq (Google Cloud SDK) com a conta que lê o rj-smtr; o custo vai para o projeto de --projeto.
"""
import argparse, csv, io, os, subprocess, sys
from datetime import datetime

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
from comum import RAIZ, RIO  # noqa: E402

COLUNAS = ["datetime_transacao", "id_veiculo", "servico_jae", "sentido", "id_validador", "latitude", "longitude", "consorcio",
           "operadora", "tipo_transacao", "tipo_usuario", "meio_pagamento"]
LINHAS = os.environ.get("MC_LINHAS") or "880,862,863,565,692"
VIVO = os.environ.get("MC_LAKE_VIVO") or os.path.join(RAIZ, "lake", "vivo")
DIR_VPS = "/docker/mobilidade-colaborativa/dados/lake/vivo"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dia", default=datetime.now(RIO).strftime("%Y-%m-%d"), help="dia em hora do Rio (padrão: hoje)")
    ap.add_argument("--linhas", default=LINHAS)
    ap.add_argument("--projeto", default=os.environ.get("MC_BQ_PROJETO", ""), help="projeto do GCP que paga a consulta (ou MC_BQ_PROJETO)")
    ap.add_argument("--vps", default="", help="root@host: envia para o lake do coletor")
    a = ap.parse_args()
    linhas = [x.strip() for x in a.linhas.split(",") if x.strip()]
    if not a.projeto:
        sys.exit("informe o projeto do GCP que paga a consulta: --projeto ou MC_BQ_PROJETO")
    datetime.strptime(a.dia, "%Y-%m-%d")                  # valida antes de montar a consulta
    if not all(x.isalnum() for x in linhas):
        sys.exit("linha inválida")

    sql = f"""SELECT {", ".join(COLUNAS)} FROM `rj-smtr.bilhetagem.transacao`
              WHERE data = '{a.dia}' AND servico_jae IN ({", ".join(f"'{x}'" for x in linhas)})
              ORDER BY servico_jae, datetime_transacao"""
    r = subprocess.run(["bq", f"--project_id={a.projeto}", "query", "--use_legacy_sql=false", "--format=csv",
                        "--max_rows=2000000", "--quiet", sql], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"bq falhou: {r.stderr or r.stdout}")
    regs = list(csv.DictReader(io.StringIO(r.stdout)))
    por_linha = {x: [] for x in linhas}
    for j in regs:
        por_linha.setdefault(j["servico_jae"], []).append(j)

    for l in linhas:
        d = os.path.join(VIVO, l, "bruto", "jae")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, f"{a.dia}.csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=COLUNAS, extrasaction="ignore")
            w.writeheader()
            w.writerows(por_linha[l])
        ult = max((j["datetime_transacao"] for j in por_linha[l]), default="")
        print(f"  {l}: {len(por_linha[l])} transações em {a.dia}, última {ult[11:16] or '·'}")

    if a.vps:                                             # tar por uma conexão ssh só (várias seguidas o fail2ban bloqueia)
        arqs = [os.path.join(l, "bruto", "jae", f"{a.dia}.csv") for l in linhas]
        tar = subprocess.run(["tar", "-C", VIVO, "-cf", "-", *arqs], capture_output=True, check=True).stdout
        subprocess.run(["ssh", a.vps, f"mkdir -p {DIR_VPS} && tar -x -C {DIR_VPS}"], input=tar, check=True)
        print(f"  enviado para {a.vps}:{DIR_VPS}")


if __name__ == "__main__":
    main()
