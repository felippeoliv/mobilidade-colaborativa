# Monitor Colaborativo: protótipo

Console de operação para a SMTR com duas telas, **Frota** e **Alertas**, para qualquer linha da rede. Replay real do GPS da SMTR (sábado 21/11/2026, 10h às 11h30) nas cinco linhas com dados de exemplo (483, 557, 629, 863 e 867), relatos de cidadão simulados na 629 e embarques reais do Jaé na 629.

Duas fontes, com seletor no topo da tela:

- **Ao vivo** (padrão): GPS da SMTR minuto a minuto (`its.mobilidade.rio`) nas cinco linhas, janela das últimas 3 h recalculada a cada minuto, traçados e pontos do GTFS. O Jaé não tem fonte em tempo real (horas de atraso no BigQuery) e entra por carga no lake; embarque só aparece quando a hora dele cai na janela do GPS. Relatos: os do bot de WhatsApp, conferidos no GPS e ligados aos alertas.
- **Replay 21/11**: a demo da trilha, como acima.

```
pipeline/  lê os dados, detecta eventos, faz a triagem e carrega no Postgres
backend/   API FastAPI (lê e escreve no Postgres, login, exportação no formato da trilha)
web/       front estático servido pela API (MapLibre + OpenFreeMap, sem build)
qa/        teste de ponta a ponta no Chrome headless
```

## Banco

Postgres 17 + PostGIS na VPS, banco `mobilidade`, esquema em `backend/esquema.sql`. Escuta só em `127.0.0.1:5434` da VPS: o app em produção entra pela rede docker `mobilidade`; para desenvolver, abra um túnel.

```bash
ssh -N -L 15434:127.0.0.1:5434 root@<vps>      # deixa aberto
cp .env.exemplo .env                           # e preencha as senhas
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

Um lake por linha em `lake/linhas/<linha>/{bruto,prata,ouro}`; a etapa 7 troca a linha inteira no banco numa transação. Ids recebem o prefixo da linha (`629-ev-0004`).

| # | Etapa | O que faz | Mock |
|---|---|---|---|
| 1 | `p1_ingerir` | GPS, chegadas, GTFS da linha, Jaé, relatos | relatos (`dados-simulados/relatos-whatsapp-<linha>.csv`) |
| 2 | `p2_cruzar` | posição por veículo e minuto, distância ao traçado, garagem, intervalos | nada |
| 3 | `p2b_frota` | viagens por veículo, embarques do Jaé ligados à viagem | nada |
| 4 | `p3_detectar` | ônibus colados, intervalo longo, desvio, sem traçado, sem sinal | limiares calibrados no histórico (`analise/detector`); intervalo medido nas passagens por ponto, não pela trajetória do líder |
| 5 | `p4_relatos` | extração, conferência no GPS, ligação a eventos | extração por palavras-chave (no produto, LLM com transcrição) |
| 6 | `p5_triar` | confiança, aviso, texto, ação, prioridade e prazo (`catalogo_alertas.py`) | triagem por regras (no produto, LLM de outro modelo) |
| 7 | `p6_carregar` | grava a linha no Postgres | nada |

Regras dos detectores e pontos de troca (detector novo, extração por LLM, triagem por LLM, fontes ao vivo): ver docstrings de cada etapa.

### Ao vivo

Cada fonte é um schema do Postgres com as mesmas tabelas (`backend/esquema_dados.sql`): `public` é o replay, `vivo` é o ao vivo. O `historico` não é fonte da tela: é o acumulado do ao vivo. Usuários, sessões, catálogo e feedbacks ficam só no `public` (`backend/esquema.sql`).

```bash
.venv/bin/python pipeline/ao_vivo.py                         # coletor contínuo (na VPS é o serviço "coletor")
.venv/bin/python pipeline/ao_vivo.py --uma-volta             # uma volta e sai
.venv/bin/python pipeline/carga_jae.py --projeto <gcp> --vps root@<vps>   # Jaé de hoje no lake do coletor (precisa do bq)
```

O coletor grava o GPS bruto em `lake/vivo/<linha>/bruto/gps/<dia>.jsonl` (formato da organização; dia fora da janela vira `.jsonl.gz`), calcula as chegadas com o método do gabarito (`scripts/chegadas_observadas.py` da organização), roda as etapas 2 a 7 e troca a linha no schema `vivo`. Na primeira volta completa a janela com o histórico da API. No ao vivo os ids de alerta são estáveis (tipo, minuto, veículo ou ponto, sentido), para a decisão do operador seguir no mesmo alerta entre uma carga e outra. Variáveis: `MC_LINHAS`, `MC_JANELA_MIN` (180), `MC_LAKE_VIVO`.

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

- Bot de WhatsApp (Bearer `FEEDBACK_TOKEN`, sempre ao vivo): `POST /api/feedbacks`, `GET /api/bot/previsao?ponto=&linha=&veiculo=`, `GET /api/bot/avisos`, `POST /api/bot/avisos/entrega`

No ao vivo, os feedbacks do bot na janela entram no pipeline como relatos já estruturados: a etapa 4 confere no GPS e liga aos alertas.

Regra de segurança: alerta de assédio nunca vira aviso público (a API recusa texto) e o relato fica protegido na tela.

## Deploy

Imagem do `Dockerfile` na VPS, em `/docker/monitor-colaborativo`, na rede `mobilidade` com rótulos do Traefik (HTTPS automático). Ver `deploy/`. A mesma imagem roda o `app` (API e front) e o `coletor` (ao vivo, com `./lake` e `./org` montados). `deploy/publicar.sh` envia tudo numa conexão ssh só.
