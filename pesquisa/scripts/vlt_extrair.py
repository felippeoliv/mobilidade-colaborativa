"""Extrai os registros de GPS do VLT dos arquivos da trilha para um parquet/csv único."""
import json, lzma, gzip, sys, datetime as dt
import pandas as pd
def ts(s): return dt.datetime.fromisoformat(s.replace("Z","+00:00")).timestamp()
def abre(p): return lzma.open(p,"rt") if p.endswith(".xz") else gzip.open(p,"rt")
saida=sys.argv[1]; rows=[]
for p in sys.argv[2:]:
    nome=p.split("/")[-1]
    with abre(p) as f:
        for l in f:
            o=json.loads(l); m=ts(o["minuto_utc"])
            for r in o["registros"]:
                if r.get("modo")!="vlt" or not r.get("datetime"): continue
                rows.append((nome,r["id_veiculo"],r.get("servico") or "",r.get("sentido") or "",r["latitude"],r["longitude"],r.get("velocidade"),ts(r["datetime"]),m))
d=pd.DataFrame(rows,columns="arquivo veiculo servico sentido lat lon vel t minuto".split())
d.to_csv(saida,index=False); print(len(d),"registros de VLT gravados em",saida)
