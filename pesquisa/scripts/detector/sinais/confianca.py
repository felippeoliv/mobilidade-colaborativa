"""Confiança única por evento candidato, combinando sinais independentes.

Fórmula (noisy-OR com rebaixamento por qualidade):

    c = clamp( q * [1 - (1 - c_regra) * prod_k (1 - w_k)] * prod_j (1 - x_j) , 0.05, 0.97 )

    c_regra  base do detector por regra, função do tipo e da força do sinal
    w_k      peso de cada evidência a favor (outro veículo, relato, histórico, Jaé)
    x_j      peso de cada evidência contra (GPS mostra passagem, relato contrário)
    q        fator de qualidade do dado, em [0.3, 1]

Evento só de cidadão (sem regra): c_regra = 0 e teto de 0.75 até GPS ou operador confirmar.
Só biblioteca padrão. Rode `python3 -I confianca.py` para ver os exemplos.
"""
from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from dataclasses import dataclass, field

# ---------------------------------------------------------------- pesos iniciais
BASE_TIPO = {  # (piso, ganho): c_regra = piso + ganho * forca, forca em [0, 1]
    "buraco": (0.45, 0.40),
    "comboio": (0.55, 0.35),
    "atraso": (0.40, 0.40),
    "viagem_nao_saiu": (0.30, 0.40),  # inferido por ausência, começa baixo
    "desvio": (0.30, 0.45),
    # tipos que nascem do cidadão; a regra só corrobora
    "passou_direto": (0.25, 0.35),  # GPS cruzou o raio de 30 m do ponto sem parar
    "lotacao": (0.20, 0.40),        # prior: percentil de embarques Jaé da linha e hora
}
W_VEICULO = 0.35        # cada veículo extra que mostra o mesmo padrão
W_RELATO = 0.25         # relato independente perfeito (reputação 1, colado no traçado, agora)
W_HISTORICO = 0.15      # anomalia acima do p95 do histórico daquele trecho e horário
W_JAE = 0.30            # confirmação retroativa (só no reprocessamento, D+0 tarde ou D+1)
X_GPS_CONTRA = 0.50     # GPS mostra passagem da linha no ponto quando o relato diz que não passou
X_RELATO_CONTRA = 0.20  # relato independente dizendo o contrário
TETO_SO_CIDADAO = 0.75
MEIA_VIDA_RELATO_MIN = 10.0

PENALIDADE = {  # multiplica q
    "gps_idade_90s": 0.85,
    "gps_idade_180s": 0.60,
    "sem_shape": 0.70,
    "relogio_suspeito": 0.50,
    "reenvio_antigo": 0.60,
    "intervalo_gps_longo": 0.85,  # > 27 s entre registros do veículo
    "um_veiculo_so": 0.90,        # desvio ou parada sem segundo veículo
}


def forca(tipo: str, **m) -> float:
    """Força do sinal em [0, 1] a partir da métrica principal do tipo."""
    if tipo == "buraco":  # razão intervalo / mediana; 2x vira 0, 4x vira 1
        return _c01((m["razao"] - 2.0) / 2.0)
    if tipo == "comboio":  # segundos entre os dois veículos; 120 s vira 0, 30 s vira 1
        return _c01((120 - m["gap_s"]) / 90)
    if tipo == "atraso":  # minutos acima do p50 histórico; 5 vira 0, 15 vira 1
        return _c01((m["atraso_min"] - 5) / 10)
    if tipo == "viagem_nao_saiu":  # minutos sem partida além do intervalo planejado
        return _c01(m["min_sem_partida"] / max(m["headway_plan_min"], 1) - 1)
    if tipo == "desvio":  # minutos seguidos a mais de 300 m do traçado
        return _c01((m["min_fora"] - 2) / 6)
    if tipo == "passou_direto":  # velocidade mínima no raio do ponto; 10 km/h vira 0, 25 vira 1
        return _c01((m["vel_min_kmh"] - 10) / 15)
    if tipo == "lotacao":  # percentil histórico de embarques por viagem naquela linha e hora
        return _c01((m["percentil_jae"] - 0.5) / 0.45)
    raise ValueError(tipo)


@dataclass
class Relato:
    usuario: str
    minutos_atras: float
    reputacao: float = 0.5          # Beta(a, b): a / (a + b), começa em Beta(2, 2)
    dist_tracado_m: float | None = None
    ponto_no_tracado: bool = False  # citou um ponto que existe no traçado da linha
    texto: str = ""
    contra: bool = False


def peso_relato(r: Relato) -> float:
    if r.dist_tracado_m is not None:
        prox = 1.0 if r.dist_tracado_m <= 100 else _c01(1 - (r.dist_tracado_m - 100) / 900)
    else:
        prox = 0.7 if r.ponto_no_tracado else 0.4
    frescor = 0.5 ** (r.minutos_atras / MEIA_VIDA_RELATO_MIN)
    return W_RELATO * r.reputacao * prox * frescor


def independentes(relatos: list[Relato]) -> list[Relato]:
    """Um relato por usuário (o mais forte) e um por texto repetido (corrente de WhatsApp)."""
    por_usuario: dict[str, Relato] = {}
    for r in relatos:
        if r.usuario not in por_usuario or peso_relato(r) > peso_relato(por_usuario[r.usuario]):
            por_usuario[r.usuario] = r
    vistos, saida = set(), []
    for r in sorted(por_usuario.values(), key=peso_relato, reverse=True):
        h = _assinatura(r.texto) if len(r.texto) > 40 else None
        if h and h in vistos:
            continue
        vistos.add(h)
        saida.append(r)
    return saida


@dataclass
class Sinais:
    tipo: str
    forca: float | None = None       # None quando o evento nasce só de relato
    veiculos_extra: int = 0
    relatos: list[Relato] = field(default_factory=list)
    acima_p95_historico: bool = False
    jae_confirma: bool | None = None  # None = ainda não chegou
    gps_contra: bool = False
    flags: list[str] = field(default_factory=list)


def confianca(s: Sinais) -> dict:
    c_regra = 0.0 if s.forca is None else BASE_TIPO[s.tipo][0] + BASE_TIPO[s.tipo][1] * s.forca
    a_favor = [W_VEICULO] * s.veiculos_extra
    contra = []
    rel = independentes(s.relatos)
    for r in rel:
        (contra if r.contra else a_favor).append(
            peso_relato(r) * (X_RELATO_CONTRA / W_RELATO if r.contra else 1))
    if s.acima_p95_historico:
        a_favor.append(W_HISTORICO)
    if s.jae_confirma is True:
        a_favor.append(W_JAE)
    elif s.jae_confirma is False:
        contra.append(W_JAE)
    if s.gps_contra:
        contra.append(X_GPS_CONTRA)
    q = max(0.3, math.prod(PENALIDADE[f] for f in s.flags))
    bruto = 1 - (1 - c_regra) * math.prod(1 - w for w in a_favor)
    c = q * bruto * math.prod(1 - x for x in contra)
    if s.tipo in ("passou_direto", "lotacao") or s.forca is None:
        c = min(c, TETO_SO_CIDADAO)
    c = round(min(0.97, max(0.05, c)), 2)
    return {
        "confianca": c,
        "decomposicao": {
            "c_regra": round(c_regra, 3), "q": round(q, 3),
            "a_favor": [round(w, 3) for w in a_favor], "contra": [round(x, 3) for x in contra],
            "relatos_independentes": len(rel), "relatos_recebidos": len(s.relatos),
        },
    }


def _c01(x: float) -> float:
    return max(0.0, min(1.0, x))


def _assinatura(texto: str) -> str:
    t = unicodedata.normalize("NFKD", texto.lower())
    t = re.sub(r"[^a-z0-9 ]", "", t.encode("ascii", "ignore").decode())
    return hashlib.sha1(" ".join(t.split()).encode()).hexdigest()[:12]


if __name__ == "__main__":
    import json

    exemplos = {
        "buraco 3,4x a mediana, só GPS": Sinais("buraco", forca("buraco", razao=3.4)),
        "buraco 3,4x + 2 relatos no ponto": Sinais(
            "buraco", forca("buraco", razao=3.4), acima_p95_historico=True,
            relatos=[Relato("u1", 3, 0.8, 40), Relato("u2", 6, 0.5, ponto_no_tracado=True)]),
        "desvio 1 veículo, sem shape em parte": Sinais(
            "desvio", forca("desvio", min_fora=4), flags=["um_veiculo_so", "intervalo_gps_longo"]),
        "desvio 2 veículos + relato": Sinais(
            "desvio", forca("desvio", min_fora=6), veiculos_extra=1, relatos=[Relato("u3", 2, 0.7, 80)]),
        "passou direto, só 3 relatos (1 repetido)": Sinais("passou_direto", None, relatos=[
            Relato("u4", 1, 0.6, 30), Relato("u4", 2, 0.6, 30), Relato("u5", 4, 0.5, ponto_no_tracado=True)]),
        "passou direto, 2 relatos + GPS a 22 km/h": Sinais(
            "passou_direto", forca("passou_direto", vel_min_kmh=22),
            relatos=[Relato("u4", 1, 0.6, 30), Relato("u5", 4, 0.5, ponto_no_tracado=True)]),
        "lotação, 3 relatos, Jaé p90 na hora": Sinais(
            "lotacao", forca("lotacao", percentil_jae=0.9),
            relatos=[Relato("u6", 2, 0.7, 20), Relato("u7", 5, 0.5, 60), Relato("u8", 8, 0.5)]),
        "não passou, mas GPS mostra passagem": Sinais(
            "viagem_nao_saiu", forca("viagem_nao_saiu", min_sem_partida=22, headway_plan_min=8),
            gps_contra=True),
    }
    for nome, s in exemplos.items():
        print(f"{nome:42s}", json.dumps(confianca(s), ensure_ascii=False))
