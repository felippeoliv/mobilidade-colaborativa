#!/usr/bin/env python3
"""Roda o pipeline para cada linha e carrega o resultado no Postgres.

  .venv/bin/python pipeline/rodar.py                    # todas as linhas com pasta em exemplos/ da organização
  .venv/bin/python pipeline/rodar.py --linhas 629,483   # só essas
  .venv/bin/python pipeline/rodar.py --de 8             # só recarrega o banco (reaproveita o lake)

Cada linha tem o próprio lake em lake/linhas/<linha>/{bruto,prata,ouro}; a última etapa troca a linha inteira no banco.
Etapas: 1 ingerir > 2 preparar > 3 frota > 4 detectar > 5 contexto > 6 relatos > 7 triar > 8 carregar no banco
Da etapa 2 à 7 é o Crivo: as camadas de dado passam pelas regras (registro em pipeline/crivo.py).
"""
import argparse, os, subprocess, sys, time

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
from comum import ORG, RAIZ  # noqa: E402

ETAPAS = ["p1_ingerir", "p2_preparar", "p2b_frota", "p3_detectar", "p3b_contexto", "p4_relatos", "p5_triar", "p6_carregar"]


def linhas_disponiveis():
    ex = os.path.join(ORG, "exemplos")
    return sorted(d.split("-", 1)[1] for d in os.listdir(ex) if d.startswith("linha-"))


def uma_linha(linha, de):
    import importlib
    for n, nome in enumerate(ETAPAS, 1):
        if n < de:
            continue
        t = time.time()
        print(f"[{linha} · {n}] {nome}")
        importlib.import_module(nome).rodar(linha)
        print(f"    {time.time() - t:.1f} s")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--linhas", default="", help="lista separada por vírgula; vazio = todas de exemplos/")
    ap.add_argument("--de", type=int, default=1, help="primeira etapa a rodar (1 a 8)")
    ap.add_argument("--uma", default="", help=argparse.SUPPRESS)        # uso interno: roda uma linha neste processo
    a = ap.parse_args()
    if a.uma:
        uma_linha(a.uma, a.de)
        sys.exit(0)
    linhas = [x.strip() for x in a.linhas.split(",") if x.strip()] or linhas_disponiveis()
    for linha in linhas:                                   # um processo por linha: cada uma aponta para o próprio lake
        env = {**os.environ, "MC_LAKE": os.path.join(RAIZ, "lake", "linhas", linha)}
        subprocess.run([sys.executable, __file__, "--uma", linha, "--de", str(a.de)], env=env, check=True)
