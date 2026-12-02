# Detector: atraso e viagem que não saiu

Scripts em `scripts/detector/atraso/`. Todos os números foram medidos nos 3 sábados do histórico (10h às 11h30), com validação que deixa um dia de fora: a estatística vem de 2 sábados e é aplicada no 3º.

## Definições operacionais

**Atraso de percurso (trecho aberto).** O veículo passou no ponto A às tA (chegada observada, mesmo método do CHEGADAS.md), o GPS continua chegando (último registro há no máximo 3 min), ele está no traçado (até 60 m) e ainda não chegou ao ponto B, o seguinte. Vira candidato quando `T - tA - mediana(A→B) > 180 s` e também `> 5 sigma`, com `sigma = max(1,4826 × MAD, 15 s)`. O piso de 15 s corresponde ao ruído da própria chegada (p95 de 14 s). Para entrar, o trecho precisa ter pelo menos 8 passagens no histórico. O alerta sai sem esperar o veículo chegar a B, então a latência fica entre 20 e 60 s depois de cruzar o limiar.

**Viagem que não saiu.** Para um traçado com frequência programada no sábado (frequencies + calendar): nenhuma partida, isto é, nenhuma passagem pelos 3 primeiros pontos, há mais de `max(2 × headway, headway + 10 min)`, e nenhum veículo do serviço, com ou sem shape, a menos de 400 m do 1º ponto nos últimos 5 min. Na prática é um buraco medido na origem.

## Números medidos

Tempo de trecho entre pontos consecutivos: 196 mil pares, com mediana de 52 s e p95 de 162 s. Com o mínimo de 8 passagens, 61% a 66% dos pares do dia testado têm base histórica.

| Regra | % dos pares | Alertas de trecho/h na rede | Linhas |
| --- | --- | --- | --- |
| dt > p95 do trecho | 11,8% | 3.240 | 156 |
| z > 3 | 3,0% | 832 | 138 |
| z > 5 | 0,96% | 263 | 97 |
| z > 5 e excesso > 180 s (**escolhida**) | 0,34% | 93 | 46 |
| z > 5 e excesso > 300 s | 0,14% | 39 | 23 |

O p95 sozinho não serve (marca 1 em cada 9 trechos). Com a regra escolhida, juntando no mesmo evento os alertas do mesmo veículo em 15 min, ficam 59 a 81 eventos por hora fora de terminal na rede, com excesso mediano de 4,5 a 5 min. Entre 4% e 16% caem em terminal. Em 83% há outro veículo da linha com z > 3 a até 5 pontos e 30 min.

**Caso forte no exemplo 483:** no trecho Mourisco → Casas & Gourmet Shopping, 15 veículos diferentes geraram alerta entre 10h06 e 11h30. Em 21/11 o tempo mediano foi de 377 s, contra 79 s e 70 s nos outros sábados. Isso aponta para retenção na via, e não para um veículo com problema.

**Viagem que não saiu:**
- Comparar com o GTFS de forma ingênua (observado ≤ 50% do programado e pelo menos 2 partidas faltando) marca 46% dos traçados. A razão observada/programada na rede fica em 0,58 a 0,64 todo sábado. Isso é limite da medição (partida que não aparece nos 3 primeiros pontos, terminal sem GPS, falta de shape), e não cancelamento.
- Os veículos sem shape válido são 17% da rede. Nas linhas com mais de 20% dos veículos sem shape, a razão mediana cai para 0,08 (contra 0,67 nas linhas com menos de 5%), e 9 de 11 dessas linhas seriam falso positivo.
- Comparado com o próprio traçado em outros sábados, o resultado é estável (correlação de 0,86 a 0,91 entre dias). Observado ≤ 50% do histórico com pelo menos 2 partidas faltando dá 8 a 17 traçados por dia, de 232 com base.
- Nos exemplos, a regra ao vivo deu 1 candidato na 629 e 1 na 863 em 90 min.

## Confiança

- **Atraso:** `0,35 + 0,10 × log2(excesso/180)` (até +0,2), +0,10 se n ≥ 20, +0,10 se o GPS chega a cada 30 s ou menos (o veículo está sendo visto e não anda), +0,15 se outro veículo da linha teve alerta perto, −0,25 em trecho de terminal (regulagem). O resultado fica entre 0,05 e 0,95.
- **Viagem que não saiu:** `0,30 + 0,10 × (lacuna/headway − 2)` (até +0,3), +0,15 se a razão histórica do traçado for ≥ 0,8, −0,40 × a fração dos veículos do serviço sem shape naquele momento.

## Evidência gravada

Na passagem por A: o horário e os dois registros usados na interpolação. No último registro: o horário, a distância no traçado e a distância até B. Também entram os registros e o intervalo mediano dos últimos 5 min, quanto o veículo andou nesse tempo, o n, a mediana e o sigma do histórico, o z e os outros veículos afetados. Para viagem que não saiu: a última partida, o headway, quantos veículos do serviço estão sem shape e a razão histórica.

## Armadilhas

- Usar o próprio dia na estatística é vazamento (os exemplos são de 21/11, e o script exclui esse dia).
- Terminal e regulagem.
- Volta nova no traçado.
- Velocidade não é usada.
- Ausência de chegada não prova nada.
- Este detector se sobrepõe ao de buraco.
- A triagem deve agrupar os alertas por linha e trecho.
