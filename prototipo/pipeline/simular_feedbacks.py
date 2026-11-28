#!/usr/bin/env python3
"""Feedbacks SIMULADOS do cidadão, no formato do bot de WhatsApp, ancorados nos dados reais do replay (21/11/2026).

O canal real ainda não existe. Para a tela Cidadão ter o que analisar e cruzar com a frota, cada registro usa
ônibus, pontos e horários reais:
  checkin    a bordo de um ônibus que estava em viagem naquele minuto; ponto de embarque antes dele no traçado
  atraso     gerado "pelo GPS" nos pontos e horários dos buracos de intervalo detectados
  abandono   quem desistiu no ponto durante um buraco de intervalo (e um pouco ao acaso)
  nao_parou  ônibus em viagem passando por um ponto
O ar-condicionado é um atributo do ônibus (o mesmo veículo recebe relatos coerentes). Lotação pesa mais nas linhas
com mais embarques no Jaé. Também grava os 4 exemplos do formato enviados pelo time (origem "exemplo").

  .venv/bin/python pipeline/simular_feedbacks.py          # apaga os simulado_replay e gera de novo (semente fixa)
"""
import os, random, sys
from datetime import datetime, timedelta, timezone

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [AQUI, os.path.dirname(AQUI)]
from p6_carregar import conectar, garantir_esquema  # noqa: E402
from backend import feedbacks as fb  # noqa: E402

R = random.Random(2111)
UTC = timezone.utc

EXEMPLOS = [
    {"id": 3, "ts": "2026-11-28T16:37:23.976Z", "ponto": {"id": "04213", "nome": "Av. Presidente Vargas, 1100"}, "linha": "740",
     "onibus": "B31209", "destino": "Av. N. Sra. de Copacabana, 500", "tipo": "checkin", "lotacao": "lotado", "seguranca": "medio",
     "ar_condicionado": "quebrado", "relato_livre": "tá muito cheio, o motorista tá correndo demais", "tags": ["superlotacao", "direcao_perigosa"],
     "localizacao_confirmada": True, "confianca": 1, "qualificado": True, "pontos": 25},
    {"id": 1, "ts": "2026-11-28T16:37:20.818Z", "ponto": {"id": "04213", "nome": "Av. Presidente Vargas, 1100"}, "linha": "740",
     "onibus": "B31377", "destino": "Av. N. Sra. de Copacabana, 500", "tipo": "atraso", "atraso_min": 2, "fonte": "gps_frota",
     "qualificado": True, "confianca": 0.95, "pontos": 0},
    {"id": 2, "ts": "2026-11-28T16:37:21.288Z", "ponto": {"id": "04213", "nome": "Av. Presidente Vargas, 1100"}, "linha": "740",
     "onibus": "B31377", "destino": "Av. N. Sra. de Copacabana, 500", "tipo": "nao_parou", "qualificado": True, "confianca": 0.85, "pontos": 10},
    {"id": 4, "ts": "2026-11-28T16:52:10.120Z", "ponto": {"id": "04213", "nome": "Av. Presidente Vargas, 1100"}, "linha": "740",
     "onibus": "B31455", "destino": "Av. N. Sra. de Copacabana, 500", "tipo": "abandono", "qualificado": True, "confianca": 0.8, "pontos": 5},
]

FRASES = {
    "superlotacao": ["tá muito cheio", "não cabe mais ninguém", "lotado desde o ponto final", "gente pendurada na porta"],
    "ar_condicionado": ["ar não funciona, tá um forno", "ar condicionado quebrado de novo", "ar fraquinho, muito calor"],
    "direcao_perigosa": ["motorista correndo demais", "freada brusca toda hora", "furou o sinal"],
    "inseguranca": ["me senti inseguro aqui dentro", "galera estranha no fundo do ônibus", "ponto escuro e vazio"],
    "sujeira": ["ônibus sujo", "banco rasgado e sujo"],
    "motorista_cordial": ["motorista muito educado", "motorista esperou a senhora subir, top"],
    "demora": ["esperei muito tempo", "demorou demais pra passar"],
}
DIST_LOT = {"vazio": 0.12, "tranquilo": 0.38, "cheio": 0.32, "lotado": 0.18}
DIST_AC = {"funcionando": 0.62, "fraco": 0.18, "quebrado": 0.15, "sem": 0.05}


def escolher(dist, ajuste=None):
    d = dict(dist)
    for k, v in (ajuste or {}).items():
        d[k] = d.get(k, 0) * v
    t = sum(d.values()); x = R.random() * t
    for k, v in d.items():
        x -= v
        if x <= 0:
            return k
    return k


def iso(t):
    return datetime.fromtimestamp(t, UTC).strftime("%Y-%m-%dT%H:%M:%S.") + f"{R.randint(0, 999):03d}Z"


def rodar():
    con = conectar()
    with con, con.cursor() as cur:
        garantir_esquema(con)
        # origem própria: "simulado" é do bot do time (celular simulado) e não pode ser apagado daqui
        cur.execute("DELETE FROM feedbacks WHERE origem IN ('simulado_replay', 'exemplo')")
        for d in EXEMPLOS:
            fb.gravar(cur, d, "exemplo")
        cur.execute("SELECT linha, (SELECT count(*) FROM embarques b WHERE b.linha = l.linha) FROM linhas l ORDER BY linha")
        linhas = cur.fetchall()
        demanda_max = max(n for _, n in linhas) or 1
        nid, total = 0, 0
        for linha, emb in linhas:
            cur.execute("""SELECT t.shape_id, t.sentido, lp.seq, lp.stop_id, p.nome, lp.pct FROM tracados t
                           JOIN linha_pontos lp ON lp.shape_id = t.shape_id AND lp.linha = t.linha JOIN pontos p USING (stop_id)
                           WHERE t.linha = %s AND lp.pct IS NOT NULL ORDER BY t.shape_id, lp.pct""", (linha,))
            pontos = {}
            for sid, sent, seq, stop, nome, pct in cur.fetchall():
                pontos.setdefault(sid, []).append((pct, stop, nome))
            cur.execute("""SELECT extract(epoch FROM minuto)::bigint, id_veiculo, shape_id, pct FROM estado_minuto
                           WHERE linha = %s AND estado = 'em_viagem' AND pct IS NOT NULL AND coalesce(dist_m, 0) < 300""", (linha,))
            viagem = [r for r in cur.fetchall() if r[2] in pontos]
            cur.execute("""SELECT extract(epoch FROM e.detectado_em)::bigint, e.stop_id, e.veiculos, e.metricas, p.nome FROM eventos e
                           LEFT JOIN pontos p USING (stop_id) WHERE e.linha = %s AND e.tipo = 'buraco'""", (linha,))
            buracos = cur.fetchall()
            if not viagem:
                continue
            veics = sorted({r[1] for r in viagem})
            ac = {v: escolher(DIST_AC) for v in veics}                       # estado do ar é do veículo
            peso_lot = 0.6 + 0.9 * emb / demanda_max                         # linha com mais demanda, mais lotação
            contatos = [f"cid-{linha}-{i:03d}" for i in range(max(25, int(emb / 18)))]
            pesos = [1 / (i + 1) ** 0.9 for i in range(len(contatos))]
            R.shuffle(contatos)
            assid = lambda: R.choices(contatos, pesos)[0]                     # poucos relatam muito, cauda longa
            regs = []

            def base(t, stop, nome, onibus, destino, tipo):
                nonlocal nid
                nid += 1
                return {"id": nid, "ts": iso(t), "ponto": {"id": stop, "nome": nome}, "linha": linha, "onibus": onibus,
                        "destino": destino, "tipo": tipo, "contato": assid()}

            # check-ins a bordo
            for _ in range(int(35 + 90 * emb / demanda_max)):
                m, v, sid, pct = R.choice(viagem)
                ps = pontos[sid]
                antes = [p for p in ps if pct - 0.2 <= p[0] <= pct] or ps[:1]
                depois = [p for p in ps if p[0] > pct + 0.1] or ps[-1:]
                emb_p, dest = R.choice(antes), R.choice(depois)
                lot = escolher(DIST_LOT, {"lotado": peso_lot, "cheio": peso_lot ** 0.5, "vazio": 1 / peso_lot})
                seg = escolher({"alto": 0.55, "medio": 0.37, "baixo": 0.08})
                tags = []
                if lot == "lotado": tags.append("superlotacao")
                if ac[v] in ("quebrado", "fraco") and R.random() < 0.8: tags.append("ar_condicionado")
                if seg == "baixo": tags.append("inseguranca")
                for tg, p in (("direcao_perigosa", 0.07), ("sujeira", 0.05), ("motorista_cordial", 0.06)):
                    if R.random() < p: tags.append(tg)
                conf = R.random() < 0.9
                d = base(m + R.randint(0, 59), emb_p[1], emb_p[2], v, dest[2], "checkin")
                d.update({"lotacao": lot, "seguranca": seg, "ar_condicionado": ac[v] if R.random() < 0.92 else escolher(DIST_AC),
                          "relato_livre": ", ".join(R.choice(FRASES[t]) for t in tags[:2]) if tags and R.random() < 0.6 else "",
                          "tags": tags, "localizacao_confirmada": conf, "confianca": 1 if conf else 0.6, "qualificado": conf,
                          "pontos": 25 if conf else 5})
                regs.append(d)

            # atraso (GPS) e abandono nos buracos de intervalo
            for t0, stop, vs, met, nome in buracos:
                atraso = max(1, round((met.get("maior_intervalo_s", 900) - met.get("referencia_s", 400)) / 60))
                sid = next((s for s, ps in pontos.items() if any(p[1] == stop for p in ps)), None)
                if not sid:
                    continue
                ps = pontos[sid]; i = next(k for k, p in enumerate(ps) if p[1] == stop)
                for p in ps[max(0, i - 3): i + 2]:
                    d = base(t0 - R.randint(0, 300), p[1], p[2], (vs or [""])[-1], ps[-1][2], "atraso")
                    d.update({"atraso_min": max(1, atraso + R.randint(-3, 2)), "fonte": "gps_frota", "qualificado": True, "confianca": 0.95, "pontos": 0})
                    regs.append(d)
                for _ in range(R.randint(2, 6)):
                    p = R.choice(ps[max(0, i - 4): i + 2])
                    d = base(t0 + R.randint(-420, 240), p[1], p[2], (vs or [""])[-1], R.choice(ps[i:] or ps)[2], "abandono")
                    d.update({"tags": ["demora"], "relato_livre": R.choice(FRASES["demora"]) if R.random() < 0.4 else "",
                              "qualificado": True, "confianca": 0.8, "pontos": 5})
                    regs.append(d)
            # atrasos pequenos, abandonos e "não parou" ao acaso
            for _ in range(int(6 + 10 * emb / demanda_max)):
                m, v, sid, pct = R.choice(viagem)
                p = min(pontos[sid], key=lambda x: abs(x[0] - pct))
                tipo = R.choice(["atraso", "nao_parou", "nao_parou", "abandono"])
                d = base(m + R.randint(0, 59), p[1], p[2], v, pontos[sid][-1][2], tipo)
                if tipo == "atraso":
                    d.update({"atraso_min": R.randint(1, 4), "fonte": "gps_frota", "qualificado": True, "confianca": 0.95, "pontos": 0})
                elif tipo == "nao_parou":
                    ok = R.random() < 0.85
                    d.update({"qualificado": ok, "confianca": 0.85 if ok else 0.4, "pontos": 10 if ok else 0})
                else:
                    d.update({"qualificado": True, "confianca": 0.8, "pontos": 5})
                regs.append(d)
            for d in regs:
                fb.gravar(cur, d, "simulado_replay")
            total += len(regs)
            print(f"  {linha}: {len(regs)} feedbacks simulados")
    con.close()
    print(f"  total: {total} simulados + {len(EXEMPLOS)} exemplos")


if __name__ == "__main__":
    rodar()
