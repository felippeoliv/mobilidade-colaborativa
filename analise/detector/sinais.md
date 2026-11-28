# Detector de eventos: arquitetura de sinais e ponte para a triagem

Builders Day Rio, trilha SMTR, nível 2 e entrada do nível 3. Código e esquemas em `scripts/detector/sinais/`.

## 1. Fontes que alimentam o detector

| Fonte | Latência | Confiabilidade | Papel no detector |
| --- | --- | --- | --- |
| GPS (API de frota ou replay) | 30 a 90 s (bloco de `minuto_utc` + envio atrasado) | Média: 22% sem `shape_id`, 4% repetidos, 0,4% com relógio 3 h errado, 1 em 10 intervalos acima de 27 s | Gera os eventos por regra (buraco, comboio, atraso, desvio, viagem que não saiu) |
| GTFS planejado | Estático | Alta para traçado e pontos; horário é por frequência (485 de 494 linhas) | Headway planejado, sequência de pontos, sentido pelo `shape_id` |
| Histórico (3 sábados, chegadas observadas) | Offline | Alta para padrão de trecho e hora; só 3 dias de 90 min | Mediana e p95 do intervalo e do tempo de trecho; diz se é anomalia |
| Relato do cidadão | Segundos (texto); +10 a 30 s (áudio transcrito) | Variável; depende de reputação, local e independência | Corrobora eventos do GPS e cria os que o GPS não vê |
| Jaé `bilhetagem.transacao` | Captura mediana de 5 min; versão final no lake cerca de 24 h depois (medido em 21/11, linha 629) | Alta para contagem de embarques; `sentido` pouco confiável; sem saída | Retroativo: confirma viagem, calibra parada e lotação típica |
| Jaé `monitoramento_viagem_transacao` | D+1 | Viagem apurada pela SMTR, com partida, chegada e `tipo_viagem` | Gabarito retroativo de viagem que não saiu e de ar inoperante |

Uso permitido do Jaé: só datas reais do histórico, para aprender por linha, trecho e horário. Nada de cruzar com os casos SA-/SB-.

## 2. Confiança única por evento

```
c = clamp( q · [1 − (1 − c_regra) · Π_k (1 − w_k)] · Π_j (1 − x_j) , 0,05 , 0,97 )
```

Noisy-OR: cada evidência independente "fecha" parte da dúvida que sobrou, sem passar de 1, e nenhuma evidência fraca sozinha domina. Implementado em `confianca.py`.

**c_regra = piso + ganho × força**, força em [0, 1]

| Tipo | Piso | Ganho | Força |
| --- | --- | --- | --- |
| buraco | 0,45 | 0,40 | razão intervalo/mediana, 2x = 0, 4x = 1 |
| comboio | 0,55 | 0,35 | 120 s = 0, 30 s = 1 |
| atraso | 0,40 | 0,40 | minutos sobre o p50, 5 = 0, 15 = 1 |
| viagem_nao_saiu | 0,30 | 0,40 | minutos sem partida / headway planejado − 1 |
| desvio | 0,30 | 0,45 | minutos seguidos a mais de 300 m, 2 = 0, 8 = 1 |
| passou_direto | 0,25 | 0,35 | velocidade mínima no raio de 30 m do ponto, 10 = 0, 25 km/h = 1 |
| lotacao | 0,20 | 0,40 | percentil histórico de embarques Jaé da linha e hora |

**A favor (w_k):** outro veículo com o mesmo padrão 0,35 cada; relato independente até 0,25 (× reputação × proximidade × frescor com meia-vida de 10 min); anomalia acima do p95 histórico 0,15; Jaé confirma (só no reprocessamento) 0,30.

**Contra (x_j):** GPS mostra passagem da linha no ponto quando o relato diz que não passou 0,50; relato independente contrário até 0,20; Jaé contradiz 0,30.

**Qualidade q (multiplica, piso 0,3):** GPS com mais de 90 s 0,85, mais de 180 s 0,60; sem `shape_id` 0,70; relógio suspeito 0,50; reenvio antigo 0,60; intervalo GPS longo 0,85; um veículo só 0,90.

**Teto:** evento só de cidadão fica em no máximo 0,75 até GPS ou operador confirmar.

Exemplos (saída de `python3 -I confianca.py`): buraco 3,4x só GPS 0,73; o mesmo com 2 relatos e acima do p95 0,82; desvio de 1 veículo com GPS espaçado 0,34; desvio de 2 veículos + relato 0,78; passou direto só com relatos 0,20, com GPS a 22 km/h no ponto 0,62; "não passou" desmentido pelo GPS 0,35.

## 3. Relato do cidadão

**Esquema mínimo** (`relato.schema.json`): `servico` (texto), `destino_ou_sentido`, `stop_id` ou `local_texto` ou lat/lon, `tipo`, `ocorrido_em`, `lotacao` (0 a 4, vira `OccupancyStatus` do GTFS-RT), `texto_original` e `transcricao`, `usuario_hash`, `campos_inferidos`, `confianca_extracao`, `modelo_extrator`.

**Extração.** Áudio passa por whisper local; o LLM A recebe a mensagem + memória do usuário (linhas e pontos habituais) + ponto mais próximo se houver localização, e devolve o JSON do esquema. O que veio da memória e não da mensagem vai para `campos_inferidos` e pesa menos. O agente faz no máximo uma pergunta de volta (de preferência "manda sua localização"). Ponto e linha são validados contra o GTFS: se o ponto não está no traçado da linha, a proximidade cai.

**Deduplicação e peso.**
- Mesmo usuário, mesma linha, 15 min: conta uma vez (o relato mais forte).
- Texto quase igual entre usuários (assinatura normalizada): corrente de WhatsApp, conta uma vez.
- Agrupamento: (servico, sentido, trecho de ±3 pontos ou 500 m no traçado, tipo, janela de 15 min).
- Reputação Beta(2, 2): sobe quando o GPS ou o operador confirma, desce quando contradiz. Novo usuário = 0,5.
- Proximidade: até 100 m do traçado = 1, cai linear até 0 em 1 km; sem localização mas ponto do traçado = 0,7; nada = 0,4.

**O que o cidadão vê e o GPS não:** lotação, ônibus que passou direto pelo ponto (o GPS só vê que não houve parada), ar-condicionado, segurança, condução perigosa, acessibilidade (elevador), letreiro diferente da linha que o GPS informa.

**Tipos novos:** vale incluir `lotacao` e `passou_direto` no `eventos.csv` (com `modelo_detector` = `relato-cidadao-v1` + a regra de corroboração), porque têm evidência rastreável e cruzamento com GPS e Jaé. `ar_condicionado` entra só para o operador (a SMTR já marca `Detectado com ar inoperante` no D+1, então dá para validar). `seguranca` fica fora do CSV público e nunca vira aviso automático.

## 4. O que o Jaé agrega (linha 629, sábado 21/11/2026, 10h às 11h30)

Consultas em `jae_629_consultas.sql` (dry run de 4 a 104 MB), resultados agregados em CSV na mesma pasta.

- **1.356 embarques** em 90 min, 29 veículos, 0 sem posição. Sentido 0: 791 (527 às 10h, 264 até 11h30); sentido 1: 565.
- **26 viagens** apuradas partindo no intervalo (16 ida `pttw`, 10 volta `ue02`). GTFS de sábado planeja cerca de 12 e 9: houve oferta igual ou acima do plano, então nenhum candidato a viagem que não saiu nessa janela.
- **Embarques por viagem:** mediana 54 na ida (28 a 123) e 29 na volta (12 a 69). Taxa mediana de 0,65 e 0,42 embarque por minuto de viagem. Isso dá o percentil de lotação típica e o tempo extra de parada por embarque para o nível 1.
- **Headway realizado** na partida: mediana 6,4 min (ida) e 6,1 min (volta), máximo 14 e 17 min.
- **Ar inoperante:** 2 viagens marcadas pela SMTR (B27149 ida 09:37, que teve o maior número de embarques, 123; B27224 volta 10:32). É o gabarito para validar relatos de ar.
- **Cuidados:** o `sentido` do Jaé fica "preso" em alguns veículos (27001 e 27146 trocam de viagem e o sentido não muda); cruzar pelo horário da viagem apurada, não pelo `sentido`. O prefixo do veículo varia (B27091 e C27091), então tirar a letra. O veículo 27243 aparece com 6 embarques e sem viagem apurada: exemplo do tipo de divergência que o Jaé revela.

Atraso de horas: o Jaé não entra no alerta de 2 min. Ele entra em (a) priors por linha e hora, (b) reprocessamento retroativo que confirma ou derruba eventos e atualiza a reputação dos usuários, (c) calibração do tempo de parada.

## 5. Ponte para a triagem

**Pacote** (`pacote_triagem.example.json`): evento (tipo, linha, sentido, veículo, ponto, pontos afetados, `modelo_detector`); métricas observado x histórico x planejado; confiança e decomposição; evidências numeradas em texto, cada uma com arquivo, veículo e horário; qualidade do dado; contexto da linha (veículos ativos, eventos abertos, lotação típica, assinantes afetados); as 3 últimas decisões do operador em eventos parecidos (few-shot que puxa a concordância para 85%); política do tipo; formato da resposta.

**Modelos:** detector por regras; extrator de relato = LLM A; triador = LLM B de outro fornecedor ou modelo. Como o relato extraído pelo LLM A entra na confiança, o triador não pode ser o LLM A. Prompt em `prompt_triagem.txt`.

**Política** (`politica_aviso.json`): buraco e atraso avisam a partir de 0,60 com impacto mínimo; viagem que não saiu e desvio a partir de 0,70; comboio só vira aviso se gerar buraco; lotação responde a quem pergunta; passou direto, ar e segurança só para o operador.

**Roteamento:** recebe quem tem a linha na memória, ponto habitual a jusante no mesmo sentido (até 15 pontos) e horário habitual ±60 min, ou quem consultou a linha nos últimos 30 min. No máximo 1 aviso por linha a cada 20 min, opt-out com "parar".

**MCP** (`mcp_tools.json`): `buscar_ponto`, `previsao_chegada`, `alertas_ativos`, `lotacao_estimada`, `enviar_relato`, `posicoes_veiculos`, `assinar_alertas` (agente de WhatsApp), `eventos_candidatos` e `registrar_decisao` (operador). Os mesmos dados alimentam o GTFS-RT: TripUpdates, VehiclePositions com `occupancy_status` e ServiceAlerts com o `efeito_gtfs_rt` do triador.

## 6. Riscos

- No replay não há relatos reais. Relatos de demonstração têm que ser marcados como simulados na evidência, senão o jurado lê como dado.
- Pesos iniciais são chute informado; só três sábados de histórico e nenhum gabarito de eventos. Calibrar pela concordância com o operador.
- Ausência de GPS não é viagem que não saiu (22% sem traçado). Por isso o piso baixo e o limiar 0,70.
- Relato pode ser manipulado (vários números, corrente). Reputação, independência e teto de 0,75 limitam, mas não eliminam.
- Privacidade: guardar só `usuario_hash`; localização do relato serve para casar com o traçado e não fica exposta no MCP público.
- Jaé: o `sentido` não é confiável e o lake se atualiza por cerca de 24 h; não usar em tempo real.
