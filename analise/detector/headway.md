# Detector de comboio e buraco de intervalo (headway)

Medido em 28/11/2026 no histórico (3 sábados, 10h às 11h30, 4,5 h de rede, 155.798 intervalos entre passagens) e nos 5 exemplos de 21/11.

## Como medir

- Intervalo observado = diferença entre passagens consecutivas de veículos DIFERENTES da mesma linha, mesmo `direction_id` (vindo do `shape_id` via trips.txt) e mesmo ponto, nas chegadas observadas.
- Programado = `frequencies.txt` (S_REG, sábado) da viagem com aquele shape, deslocado pelo tempo relativo do ponto em `stop_times.txt`. Na janela 10h às 11h30 há 882 faixas de frequência em 338 linhas, uma por linha e sentido (um shape por sentido).
- No tempo real o detector não espera a passagem no ponto: projeta cada veículo no traçado e calcula `intervalo_atual = T - instante em que o líder passou pela posição atual do seguidor`. É o intervalo que os pontos entre os dois vão viver. Por isso o buraco sai antes de o passageiro sentir.

## Números do histórico

| Medida | Valor |
| --- | --- |
| Intervalo observado (p10 / p50 / p90) | 2,8 / 15,3 / 35,1 min |
| Observado / programado (p10 / p50 / p90) | 0,18 / 0,74 / 1,69 |
| Mediana por linha e sentido / programado (p10 / p50 / p90) | 0,43 / 0,84 / 1,60 |
| Linhas e sentidos com mediana < 0,5x programado / > 1,5x | 74 / 58 de 486 |
| Intervalos < 2 min, por posição no traçado | 2% no começo, 8% no meio, 11% no fim |

O programado não descreve bem o normal de várias linhas. A mediana histórica fica centrada (razão p50 0,99), mas é puxada para baixo nas linhas que andam em pares (867: referência 6 min contra 15 min programados). Por isso o limiar de buraco usa os dois.

Volume por hora na rede inteira (episódio = par de veículos consecutivos acima/abaixo do limiar em N pontos):

| Comboio | N>=1 | N>=3 | N>=5 | N>=8 |
| --- | --- | --- | --- | --- |
| < 30 s | 259 | 119 | 70 | 36 |
| < 60 s | 309 | 171 | 114 | 72 |
| < 90 s | 345 | 204 | 148 | 98 |
| < 120 s | 377 | 230 | 178 | 122 |

| Buraco | N>=1 | N>=3 | N>=5 | N>=8 |
| --- | --- | --- | --- | --- |
| > 2x programado e > 15 min | 549 | 112 | 75 | 60 |
| > 2,5x programado | 379 | 49 | 32 | 24 |
| > 2,5x mediana hist e > 2x prog e > 15 min | 258 | 66 | 49 | 40 |
| > 3x mediana hist e > 2x prog e > 15 min | 160 | 42 | 32 | 26 |

## Regras do protótipo (regra-headway-v1)

- Comboio: intervalo atual < 90 s (ou < 300 m e < 180 s), os dois veículos andando, a mais de 1 km de cada terminal, por 2 ciclos de 1 min. Par sem ordem (ultrapassagem não gera outro evento), não repete antes de 20 min.
- Buraco: intervalo atual > max(2,5x mediana histórica, 2x programado, 15 min) E distância/velocidade da linha > metade do limiar (sem isso, líder parado vira falso buraco). 2 ciclos. Também "buraco de cauda": ninguém saiu do início do traçado há mais que o limiar (confiança baixa, conversa com "viagem que não saiu").
- Disponibilidade: só registros com `datetime < T` e `minuto_utc` < minuto de T; descarta `datetime` fora de [minuto_utc - 10 min, minuto_utc + 2 min] e duplicados (veículo, datetime).

## Resultado nos 5 exemplos (conferido com as chegadas observadas DEPOIS da detecção)

| Tipo | Eventos | Conferíveis | Confirmados |
| --- | --- | --- | --- |
| Comboio | 69 | 48 | 42 (88%) |
| Buraco | 24 | 24 | 15 (62%); sem a 863: 13 de 14 |

A 863 (circular, 7 de 21 veículos com chegada) concentra os falsos buracos: um ônibus que a gente não vê fecha o buraco. A confiança dela já sai baixa (<= 0,4).

## Confiança

Base pela margem sobre o limiar (comboio 0,55 a 0,90; buraco 0,45 a 0,85), multiplicada por: cobertura da linha (veículos no traçado agora / veículos da linha vistos nos últimos 30 min), idade do registro mais velho do par (1,0 até 60 s; 0,85 até 3 min; 0,7 acima), persistência em ciclos, referência histórica existe (senão 0,85), ônibus da linha sem traçado dentro do buraco (0,5), intervalo pela trajetória do líder ou só por distância/velocidade (0,85).

## Armadilhas

- Falta de chegada não prova buraco: veículo sem shape (22% dos registros) preenche o intervalo sem aparecer.
- Líder parado (terminal, garagem, pane) gera intervalo enorme a poucos metros: exigir distância.
- Terminais: ônibus enfileirados não são comboio.
- Janela de 90 min censura intervalos longos e o começo do replay não tem histórico do líder (aquecimento de 20 min).
- Pares que andam juntos a janela inteira (ex.: 918, D86314 e D86295, 69 pontos a 10 s) parecem duplicata, mas a distância mediana é 92 m: é comboio real ou despacho em dupla.
