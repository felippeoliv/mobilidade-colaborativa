# Console da operação (Monitor Colaborativo)

Console de operação para a SMTR com duas telas, **Frota** e **Alertas**, para qualquer linha da rede. Replay real do GPS da SMTR (sábado 21/11/2026, 10h às 11h30) nas cinco linhas com dados de exemplo (483, 557, 629, 863 e 867), relatos de cidadão simulados na 629 e embarques reais do Jaé na 629.

Duas fontes, com seletor no topo da tela:

- **Ao vivo** (padrão): GPS da SMTR minuto a minuto (`its.mobilidade.rio`) nas cinco linhas, janela das últimas 3 h recalculada a cada minuto, traçados e pontos do GTFS. O Jaé não tem fonte em tempo real (horas de atraso no BigQuery) e entra por carga no lake; embarque só aparece quando a hora dele cai na janela do GPS. Relatos: os do bot de WhatsApp, conferidos no GPS e ligados aos alertas.
- **Replay 21/11**: a demo da trilha, como acima.

```
pipeline/  lê os dados, detecta eventos, faz a triagem e carrega no Postgres (o motor é o Crivo, ver abaixo)
backend/   API FastAPI (lê e escreve no Postgres, login, exportação da trilha, feed GTFS-Realtime, ontologia e MCP)
web/       front estático servido pela API (MapLibre + OpenFreeMap, sem build)
qa/        teste de ponta a ponta no Chrome headless
```

## Banco

Postgres 17 + PostGIS, serviço `banco` do `compose.yml` da raiz, base `mobilidade`, esquema em `backend/esquema.sql` (o console aplica ao subir). Para desenvolver, use o banco local do `compose.local.yml` (porta `127.0.0.1:15432`), nunca o de produção:

```bash
docker compose -f compose.yml -f compose.local.yml up -d banco   # na raiz do repo
cp .env.exemplo .env                                            # aqui em console/, com a APP_PASSWORD do .env da raiz
```

Tabelas: `linhas`, `tracados` (geometria, ida/volta), `pontos`, `linha_pontos`, `veiculos`, `estado_minuto` (estado de cada ônibus em cada minuto), `viagens`, `embarques`, `eventos`, `triagem`, `relatos`, `alerta_tipos`, `responsaveis`. O operador escreve em `decisoes` (aviso ao público) e `gestao_alertas` (ciclo de vida); a carga do pipeline nunca apaga essas duas. Acesso: `usuarios` e `sessoes`.

## Rodar local

```bash
uv venv .venv --python 3.12 && uv pip install --python .venv/bin/python -r requirements.txt python-dotenv
.venv/bin/python pipeline/rodar.py                       # todas as linhas de exemplos/ (ou --linhas 629,483)
.venv/bin/python backend/usuarios.py criar fulano "Nome" # mostra a senha uma vez
COOKIE_SEGURO=0 .venv/bin/uvicorn backend.app:app --port 8765
node qa/qa.cjs                                           # login, frota, veículo, aviso, lote; limpa no fim
```

URL: `?tela=frota|alertas&linhas=629,483&sentido=ida&t=11:02&sel=629-ev-0004`. Espaço toca ou pausa o replay.

## Pipeline

Um lake por linha em `lake/linhas/<linha>/{bruto,prata,ouro}`; a etapa 8 troca a linha inteira no banco numa transação. Ids recebem o prefixo da linha (`629-ev-0004`).

| # | Etapa | O que faz | Mock |
|---|---|---|---|
| 1 | `p1_ingerir` | GPS, chegadas, GTFS da linha, Jaé, relatos | relatos (`dados-simulados/relatos-whatsapp-<linha>.csv`) |
| 2 | `p2_preparar` | posição por veículo e minuto, distância ao traçado, garagem, intervalos | nada |
| 3 | `p2b_frota` | viagens por veículo, embarques do Jaé ligados à viagem | nada |
| 4 | `p3_detectar` | ônibus colados, intervalo longo, desvio, sem traçado, sem sinal | limiares calibrados no histórico (`analise/detector`); intervalo medido nas passagens por ponto, não pela trajetória do líder |
| 5 | `p3b_contexto` | chuva forte no traçado (camada de contexto) | no replay não há chuva gravada: a etapa não faz nada |
| 6 | `p4_relatos` | extração, conferência no GPS, ligação a eventos | extração por palavras-chave no replay (no ao vivo o relato já chega estruturado pelo bot) |
| 7 | `p5_triar` | confiança, aviso, texto, nível de comunicação, ação, prioridade e prazo (`catalogo_alertas.py`) | segunda leitura por modelo de linguagem desligada sem `MC_LLM_URL` |
| 8 | `p6_carregar` | grava a linha no Postgres | nada |

### Crivo

Crivo é o nome do motor (etapas 2 a 7): toda camada de dado passa pelas regras antes de virar alerta. O registro fica em `pipeline/crivo.py` e vai para o banco (`crivo_camadas`, `crivo_regras`); a tela **Crivo** mostra tudo.

- **Camadas**: GTFS programado, GPS da frota, embarques do Jaé, relatos do cidadão, chuva (Alerta Rio, 33 pluviômetros, a cada 5 min, acumulada em `contexto_chuva`) e decisões do operador. Estágio da cidade e ocorrências na via (COR) estão declaradas como previstas. Camada nova: uma função de coleta em `pipeline/contexto.py`, uma tabela e uma entrada em `crivo.CAMADAS`.
- **Regras**: cada uma tem etapa, versão (o texto gravado em `modelo_detector` e `modelo_triagem`), camadas que lê e natureza. Determinística: limiar, geometria, contagem. Não determinística: modelo de linguagem (escuta do relato no bot; segunda leitura da triagem em `pipeline/llm.py`, que não decide, só informa o operador) ou aprendizado (`retro-decisoes-v1`: a confiança de um tipo é ajustada pelo quanto o operador manteve as recomendações, a partir de 5 decisões).
- **Contexto no alerta**: `eventos.contexto` guarda a chuva da estação mais próxima na hora do alerta; chuva moderada ou mais entra na justificativa da triagem, e chuva forte muda a causa provável.
- **Nível de comunicação**: a triagem sugere `generica` (aviso da linha no feed público) ou `ativa` (feed e mensagem no WhatsApp a quem relatou ou espera no sentido); o operador aprova o nível na publicação (`decisoes.nivel_comunicacao`).
- **Sem fornecedor fixo** na segunda leitura: `MC_LLM_URL`, `MC_LLM_MODELO`, `MC_LLM_CHAVE` e `MC_LLM_API` (`openai` para qualquer serviço compatível com chat/completions, ou `anthropic`). Alerta com dado sensível e texto de relato nunca são enviados.

Regras dos detectores e pontos de troca (detector novo, extração por LLM, triagem por LLM, fontes ao vivo): ver docstrings de cada etapa.

### Ao vivo

Cada fonte é um schema do Postgres com as mesmas tabelas (`backend/esquema_dados.sql`): `public` é o replay, `vivo` é o ao vivo. O `historico` não é fonte da tela: é o acumulado do ao vivo. Usuários, sessões, catálogo e feedbacks ficam só no `public` (`backend/esquema.sql`).

```bash
.venv/bin/python pipeline/ao_vivo.py                         # coletor contínuo (na VPS é o serviço "coletor")
.venv/bin/python pipeline/ao_vivo.py --uma-volta             # uma volta e sai
.venv/bin/python pipeline/carga_jae.py --projeto <gcp> --vps root@<vps>   # Jaé de hoje no lake do coletor (precisa do bq)
```

O coletor grava o GPS bruto em `lake/vivo/<linha>/bruto/gps/<dia>.jsonl` (formato da organização; dia fora da janela vira `.jsonl.gz`), calcula as chegadas com o método do gabarito (`chegadas_observadas.py` da organização, em `evento/mobilidade/scripts/` da organização), roda as etapas 2 a 8 e troca a linha no schema `vivo`. Na primeira volta completa a janela com o histórico da API. No ao vivo os ids de alerta são estáveis (tipo, minuto, veículo ou ponto, sentido), para a decisão do operador seguir no mesmo alerta entre uma carga e outra. Variáveis: `MC_LINHAS` (880,862,863,565,692; trocar no `.env` e recriar o coletor, linha que sai some da tela ao vivo e fica no histórico), `MC_JANELA_MIN` (180), `MC_LAKE_VIVO`.

**Histórico.** O `vivo` guarda só a janela e é trocado a cada minuto; o schema `historico` (`backend/esquema_historico.sql`) acumula o que passou por ela. A carga consolida na mesma transação da troca (`p6_carregar.consolidar`), sem duplicar ao reprocessar:

| Tabela | Conteúdo | Entrada |
| --- | --- | --- |
| `posicoes` | veículo por minuto com sinal | 10 min depois do minuto, uma vez (cursor por linha em `consolidado`) |
| `viagens` | viagem por veículo e início | início a mais de 10 min da borda antiga da janela; atualiza até fechar |
| `eventos` | alerta com a triagem | detectado a mais de 30 min da borda; `voltas` conta em quantas cargas apareceu |
| `relatos` | relato conferido no GPS, sem contato | a cada volta; sem texto quando é dado sensível |
| `coleta` | registros e veículos que a API devolveu | a cada minuto baixado |
| `voltas` | duração e linhas com falha | a cada volta do coletor |

`historico.resumo_dia` resume por dia e linha. Falha na consolidação não derruba a carga do ao vivo (savepoint) e aparece no log do coletor. Coletor parado por mais tempo que a janela deixa lacuna no histórico (o log avisa); o GPS bruto do período pode ser baixado de novo da API. `MC_HISTORICO=0` desliga; `MC_HIST_MATURACAO_MIN` (10) ajusta a espera das posições.

## API

Tudo exige login (cookie de sessão), menos `/login` e `/api/login`. O operador gravado nas decisões é o usuário logado.

- `GET /api/meta`, `/api/rede`, `/api/frota/movimento`, `/api/frota/veiculos`, `/api/frota/veiculo/{linha}/{id}`, `/api/alertas`, `/api/alertas/{id}`
- `POST /api/decisoes`, `/api/alertas/lote`, `/api/limpar`
- Entregas da trilha: `GET /api/export/eventos.csv`, `/api/export/decisoes.csv`, `/api/export/gestao.csv`
- Fonte: header `X-Fonte` ou `?fonte=` com `vivo` ou `replay`; sem nada, `replay`.

- Onde o dinheiro vaza (`backend/vazamento.py`, tela `?tela=vazamento`): `GET /api/vazamento?periodo=10d|limpo`, km e minutos não conformes por linha a partir do `historico`, separando ruído do detector; método em [docs/vazamento.md](../docs/vazamento.md)
- Crivo: `GET /api/crivo` (camadas com a última leitura, regras, feeds, chuva agora), `GET /api/ontologia`
- GTFS-Realtime, público e sem login (`backend/gtfs_rt.py`): `GET /gtfs-rt` (índice), `/gtfs-rt/vehicle-positions`, `/gtfs-rt/trip-updates`, `/gtfs-rt/service-alerts`. Protocol Buffers; `?formato=json` para conferir. Sempre do ao vivo.
- Agentes: `POST /mcp` (MCP sobre HTTP, Bearer `MCP_TOKEN`), ferramentas `ontologia` e `consultar`
- Bot de WhatsApp (Bearer `CONSOLE_TOKEN`, sempre ao vivo): `POST /api/feedbacks`, `GET /api/bot/previsao?ponto=&linha=&veiculo=`, `GET /api/bot/avisos`, `POST /api/bot/avisos/entrega`

No ao vivo, os feedbacks do bot na janela entram no pipeline como relatos já estruturados: a etapa 4 confere no GPS e liga aos alertas.

Regra de segurança: alerta de assédio nunca vira aviso público (a API recusa texto) e o relato fica protegido na tela.

### GTFS-Realtime

Os três componentes saem do schema `vivo`, com as chaves do GTFS programado da SMTR (`route_id`, `stop_id`, `stop_sequence`, `direction_id`). As linhas são programadas por frequência, então a viagem vai com `trip_id` (a viagem do GTFS que usa o traçado, do tipo de dia), `start_date` e `start_time` (início da viagem realizada).

- **Vehicle Positions**: todo ônibus com sinal nos últimos 3 min. Sem traçado informado, vai só com `route_id`.
- **Trip Updates**: chegada prevista em cada ponto à frente, para ônibus em viagem com traçado. Previsão = distância pelo traçado / velocidade média das viagens da linha nos últimos 90 min (o mesmo cálculo do bot). Ônibus que não informa o traçado fica fora: é a maior parte da frota em vários horários.
- **Service Alerts**: só os avisos que o operador publicou (aceitou ou ajustou, com texto), enquanto o alerta não é resolvido. Causa `WEATHER` quando há chuva forte no contexto.
- O conteúdo muda a cada minuto, que é quando o GPS da SMTR fecha. Trip Modifications não é gerado.

### Ontologia e agentes

O schema `ontologia` (`backend/esquema_ontologia.sql`) tem uma visão por entidade da operação, com nomes do negócio: linha, traçado, ponto, veículo, posição, viagem, embarque, relato, leitura de chuva, alerta, decisão, tratamento, camada, regra e as versões acumuladas (`_historico`). `backend/ontologia.py` descreve processos, entidades e relações; as colunas são lidas do banco. Não há contato de cidadão nem texto de relato sensível.

Um agente entra por `POST /mcp` e tem duas ferramentas: `ontologia` (o que existe e como se liga) e `consultar` (um SELECT por vez). A consulta roda em transação só de leitura, com o papel `mobilidade_leitura`, que só enxerga o schema `ontologia`, com limite de tempo e de linhas.

```bash
.venv/bin/python backend/ontologia.py preparar      # uma vez: cria o papel de leitura (precisa de DATABASE_ADMIN_URL)
claude mcp add --transport http monitor https://<domínio>/mcp --header "Authorization: Bearer <MCP_TOKEN>"
```

## Deploy

Pelo `publicar.sh` da raiz (`./publicar.sh console`). A imagem deste `Dockerfile` roda o `console` (API e front) e o `coletor` (ao vivo, com `dados/lake` e `evento/` montados), atrás do Traefik na VPS. Ver o README da raiz.
