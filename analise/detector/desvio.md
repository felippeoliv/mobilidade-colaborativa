# Detector de desvio de itinerário + camada de confiança do dado

Scripts em `scripts/detector/desvio/`:

| Arquivo | O que faz |
| --- | --- |
| `qualidade.py` | Camada de confiança reutilizável: achata o jsonl, marca flags `f_*`, corrige relógio de 3 h (`t_corr`), dá score `q` por registro, `limpa()`, `disponivel(df, T)` (regra do README) e `score_janela(df, T)` por veículo. `python3 qualidade.py GPS` imprime a medição. |
| `gtfs_shapes.py` | Traçados do GTFS densificados a cada 10 m com KD-tree; paradas projetadas no traçado; `projeta_df` dá `off_m` (ao próprio shape), `along_m` e `off_linha_m` (ao traçado mais próximo da mesma linha). |
| `desvio.py` | Detector. `python3 desvio.py GPS GTFS saida.csv` gera eventos no formato `modelo-eventos.csv`; `--calibra` gera a tabela de alertas por hora. |

Cache em `/tmp/mc-cache` (pickle do GPS achatado e dos traçados).

## 1. Camada de confiança (medido em 14/11/2026, 10h às 11h30, 1.156.191 registros, 4.083 veículos)

| Problema | Regra | Medido | Ação |
| --- | --- | --- | --- |
| Duplicata exata | todas as colunas iguais | 10.530 (0,91%) | descartar |
| Mesmo veículo + `datetime` | fica o primeiro recebido | 38.363 (3,32%) | descartar o repetido |
| Reenvio antigo | `minuto_utc - datetime > 10 min` (fora do caso 3 h) | 3.769 (0,33%), 276 veículos, mediana 17 min de atraso | descartar |
| Relógio de 3 h | atraso entre 2h45 e 3h15 | 31 registros, 2 veículos (183 com atraso > 2h45) | corrigir (`+3 h`), q x 0,7 |
| `datetime` no futuro | `datetime > minuto_utc + 2 min` | 22 | descartar |
| Fora do município | caixa lat -23,09..-22,74, lon -43,80..-43,09 | 2.277 (0,20%) | descartar |
| Atraso de recebimento 3 a 10 min | | 7.189 (0,62%) | q x 0,8 (pela regra de disponibilidade ele só entra tarde) |
| Velocidade nula | | 38.832 (3,36%), quase tudo VLT | não usar o campo; usar velocidade implícita |
| Velocidade > 100 | | 90 (0,01%) | q x 0,9, ignorar o campo |
| Salto impossível | > 120 km/h implícitos e > 200 m entre registros seguidos | 4.095 (0,35%) | q x 0,2 (não descarta: pode ser o registro anterior o errado) |
| Gap longo | > 60 s desde o registro anterior | 12.204 (1,06%); gap p50 10 s, p90 29 s, p99 61 s | q x 0,85 |
| Sem `shape_id` do GTFS | | 199.675 (17,3%) | q x 0,8; fora do detector de desvio |
| Troca de `servico` na janela | | 198 veículos (90.877 registros, 7,9%) | segmentar por servico; score do veículo x 0,7 |

Resultado: 4,73% descartados, q médio dos mantidos 0,96.

**Score por registro** `q = 0 se descarte; senão produto dos fatores acima` (0,7 relógio, 0,2 salto, 0,8 atraso médio, 0,85 gap, 0,8 sem shape, 0,9 velocidade absurda).

**Score por veículo-janela** (últimos 10 min disponíveis em T): `qv = média(q) x min(1, n/40) x (0,7 se trocou servico) x (0,5 se o último registro tem mais de 3 min)`. 40 = um registro a cada 15 s.

## 2. Distância ao traçado: o que é ruído

Dos 857.884 registros com traçado válido (ônibus, já limpos):

| Distância | ao próprio `shape_id` | ao traçado mais próximo da mesma linha |
| --- | --- | --- |
| > 60 m | 11,5% | 4,4% |
| > 150 m | 7,9% | 3,6% |
| > 300 m | 5,0% | 3,1% |
| > 500 m | 3,3% | 2,4% |

- **6,6% dos registros "fora do traçado" estão só no traçado do outro sentido** (shape_id trocado). Medir contra todos os traçados da linha corta mais da metade do falso desvio.
- **Metade dos registros a mais de 150 m está parada** (velocidade <= 3 e implícita <= 5 km/h): garagem, terminal, almoço. Nos exemplos isso aparecia como "concordância" falsa: 5 a 8 veículos da 867 e da 629 parados no mesmo ponto a 2 km do traçado (garagem). Por isso a concordância só conta veículos **em movimento** fora do traçado, e o episódio precisa ter vindo do traçado.

## 3. Detector

1. `off_ref` = distância ao traçado mais próximo da mesma linha (ou ao próprio shape se a linha não casa com `trip_short_name`).
2. Episódio = registros seguidos do mesmo veículo e servico com `off_ref > D`, sem buraco > 180 s.
3. Confirmação com N registros e M segundos; `detectado_em` = instante em que o registro que confirma fica disponível (`max(datetime+1 s, minuto_utc+60 s)`).
4. Corte: deslocamento >= 200 m durante a confirmação, >= 50% dos registros em movimento, veículo esteve no traçado antes (senão é garagem/deslocamento).
5. Concordância: outros veículos da mesma linha com registros em movimento fora do traçado nas mesmas células de 250 m (3x3) na última hora.
6. Pontos não atendidos: paradas do traçado entre o `along` de saída e o de retorno, e quantos outros veículos passaram nesse trecho nos 30 min anteriores.
7. Confiança: 0,35 + 0,15 por veículo concordante (até 0,30) + 0,05/0,10 pela distância + 0,05 se > 5 min + 0,10 se ninguém atendeu os pontos pulados (-0,10 se outros atenderam) - 0,10 perto do terminal; vezes o q médio dos registros.

Parâmetros padrão: D = 300 m, N = 4, M = 60 s, concordância >= 1 (alerta individual) e >= 2 para "desvio da linha".

## 4. Calibração (alertas por hora, 14/11)

Rede inteira, 1,67 h de dados. Filtro bruto (sem movimento/saída) dá 4 a 8 vezes mais alertas, com 58% a 81% de veículos que nunca estiveram no traçado (garagem). Tabela completa em `analise/detector/desvio-calibracao-2026-11-14.csv`. Latência medida do primeiro registro fora do traçado até `detectado_em`.

| D | N | M | conc | alertas | por_hora | linhas | veiculos | lat_p50_s | lat_p90_s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 150 | 4 | 60 | 1 | 181 | 108.7 | 78 | 159 | 119 | 161 |
| 150 | 4 | 60 | 2 | 110 | 66.0 | 40 | 97 | 116 | 165 |
| 150 | 4 | 60 | 3 | 82 | 49.2 | 29 | 75 | 122 | 167 |
| 300 | 3 | 30 | 1 | 102 | 61.2 | 56 | 90 | 94 | 135 |
| 300 | 3 | 30 | 2 | 47 | 28.2 | 18 | 45 | 93 | 134 |
| 300 | 3 | 30 | 3 | 37 | 22.2 | 16 | 35 | 99 | 141 |
| 300 | 4 | 60 | 1 | 139 | 83.5 | 62 | 121 | 117 | 158 |
| 300 | 4 | 60 | 2 | 81 | 48.6 | 26 | 71 | 112 | 159 |
| 300 | 4 | 60 | 3 | 64 | 38.4 | 21 | 57 | 113 | 164 |
| 300 | 4 | 120 | 1 | 140 | 84.1 | 56 | 121 | 174 | 214 |
| 300 | 4 | 120 | 2 | 91 | 54.6 | 26 | 79 | 173 | 214 |
| 300 | 4 | 120 | 3 | 67 | 40.2 | 20 | 59 | 172 | 215 |
| 300 | 8 | 240 | 1 | 91 | 54.6 | 42 | 83 | 295 | 337 |
| 300 | 8 | 240 | 2 | 62 | 37.2 | 20 | 57 | 284 | 330 |
| 300 | 8 | 240 | 3 | 48 | 28.8 | 17 | 45 | 284 | 332 |
| 500 | 4 | 60 | 1 | 99 | 59.4 | 49 | 81 | 114 | 153 |
| 500 | 4 | 60 | 2 | 52 | 31.2 | 18 | 45 | 106 | 143 |
| 500 | 4 | 60 | 3 | 38 | 22.8 | 15 | 35 | 98 | 135 |

**Escolha: D = 300 m, N = 4, M = 60 s.** Latência p50 117 s e p90 158 s (M = 120 s passa da meta de 2 min no p50). Volume: 84 alertas/h individuais na rede; com concordância >= 2, 49/h em 26 linhas; com >= 3, 38/h em 21 linhas. Proposta de faixas: concordância >= 3 vai para triagem como desvio da linha; 2 como provável; 1 só como candidato de baixa prioridade (agrupar por linha e trecho antes do operador).


## 5. Exemplos (21/11, D=300, N=4)

Sem filtro de movimento: 19 eventos nas 5 linhas, quase todos garagem (veículos parados a 2 km do traçado, "concordantes" entre si). Com o filtro: 2 eventos (483 B31067, 629 B27243), ambos isolados, em movimento a 50 km/h, 600 a 900 m fora de qualquer traçado da linha. O B31067 antes rodava no traçado do outro sentido (along caindo em bh49 com 9 m do traçado da linha). Eventos dos 5 exemplos (M = 60 s) em `analise/detector/desvio-eventos-exemplos.csv`.

## 6. Relato do cidadão

Um relato ("o ônibus tá desviando pela Presidente Vargas por causa de obra"), transcrito (whisper) e extraído por LLM em {linha, logradouro, motivo, hora}, vira um "veículo concordante" a mais: geocodifica o logradouro, cruza com as células do episódio e com a janela de 60 min. Se casa, sobe a confiança (como +1 veículo, e o motivo vai para a descrição do alerta). Serve exatamente no caso que o GPS deixa em dúvida: um só veículo fora do traçado, sem outro da linha passando ali para confirmar.
