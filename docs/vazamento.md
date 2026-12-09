# Onde o dinheiro vaza

Tela do console (`?tela=vazamento`) que estima, por linha e no total, quanto do serviço de ônibus pago por quilômetro
o GPS mostra como não conforme, em reais. Feita para a reunião com a Secretaria de Transportes (15/12/2026). É estimativa
pelo GPS: não substitui a apuração oficial do subsídio e não prova falta da operadora.

Código: `console/backend/vazamento.py` (regras e consulta, `GET /api/vazamento?periodo=10d|limpo`),
`console/web/vazamento.js` (tela), `console/qa/test_vazamento.py` (testes das regras, sem banco).

## Como a Prefeitura paga

Fonte: <https://transportes.prefeitura.rio/subsidio/>.

- A SMTR conta pelo GPS as viagens realizadas e multiplica pelo km planejado de uma viagem:
  `km = nº de viagens validadas x km de uma viagem planejada`; `subsídio = km x valor por km`.
- Linha abaixo de 80% do serviço planejado no dia não recebe subsídio.
- Valores usados como padrão na tela (editáveis): Sistema Rio, tarifa de remuneração R$ 9,94/km (GTU lote A2,
  agosto de 2026); MobiRio/BRT R$ 6,42/km (junho de 2026, relatório SUBTT 055/2026). Os dois valores foram passados
  pela equipe; conferir no relatório antes de apresentar.
- Contexto: em 2026 várias quinzenas da MobiRio foram pagas pelo km informado pela operadora, sem apuração pelo GPS
  (cerca de R$ 14,8 milhões na 1ª quinzena de junho), com restituição de valores pagos a mais de janeiro a maio de
  2026. Mostrado como cartão de contexto, não entra na conta.

O backend devolve só km, viagens e minutos. O valor em reais é calculado na tela com o R$/km e o R$/hora digitados.

## Dados

| Fonte | Período | Uso |
| --- | --- | --- |
| `historico.posicoes` (GPS da SMTR por veículo e minuto, consolidado pelo coletor) | 29/11 a 08/12/2026 | paradas, km fora do trajeto, ruído |
| `historico.viagens` | idem | viagens completas, largadas, ruído |
| `historico.eventos` tipo `comboio` | idem | km em comboio |
| `vivo.tracados`, `public.tracados`, `*.linha_pontos` | GTFS carregado | km planejado da viagem, pontas do trajeto, espaçamento de pontos |
| `public.viagens` (replay de 21/11, 10h às 11h30, embarques reais do Jaé) | 90 min | embarques por km |

Linhas: 483, 557, 629 e 867 de 29/11 a 03/12; 565, 692, 862 e 880 de 03/12 a 08/12; 863 nos 10 dias (o coletor
trocou de linhas em 03/12). O dia 09/12 fica fora (dia incompleto). Desenvolvimento e conferência foram feitos numa
cópia local do banco (pg_dump só leitura dos schemas `historico` e `vivo`).

Períodos na tela: **10 dias** (29/11 a 08/12) e **só 07 e 08/12** (todo o período com o detector novo, ver abaixo).

## O que é ruído do detector

Antes de falar em perda, separamos o que é defeito do dado. Nada disso entra no valor defensável.

1. **"Sem traçado" até 06/12 às 18h.** Até essa hora o traçado de cada posição vinha do `shape_id` que o GPS manda,
   vazio em 28% a 72% dos registros conforme a linha (média de 54%). Resultado: 46% a 61% das posições por dia ficavam
   `sem_tracado`. Com a atribuição pelo movimento (`pipeline/tracado.py`, no ar desde 06/12 por volta das 18h), caiu
   para 24% em 07/12 e 11% em 08/12, e no detector novo é 17% das posições do período. Os km "sem traçado" do período
   antigo (cerca de 110 mil km) são ruído; as viagens largadas desse período ficam "a verificar".
2. **Pedaço de viagem** (`fragmento`): menos de 10 min e menos de 3 km. Em geral troca de traçado do detector.
3. **Viagem gravada duas vezes**: a janela do ao vivo anda a cada minuto e a chave da viagem é (linha, veículo,
   início); quando o início muda um minuto entre cargas, a viagem antiga fica gravada. 2.023 viagens nos 10 dias
   (9,6 mil km). Regra: viagens do mesmo veículo que se sobrepõem no tempo são uma só; fica a de maior km.
4. **Progresso fora de escala**: 1.244 viagens com `inicio_pct`/`fim_pct` acima de 100 (o comprimento do traçado não
   estava no GTFS da carga e o progresso saiu em metros x 100). A situação completa/parcial dessas viagens não vale.
   Concentradas nas linhas 565 e 880, que rodam variantes de trajeto que o GTFS carregado não tem; nessas linhas a
   viagem largada e o km fora do trajeto ficam com confiança baixa.
5. **Viagem partida em duas**: viagem que não chegou ao fim, mas tem outra parte no mesmo traçado a até 20 min antes
   ou depois. É uma viagem só, cortada pelo detector (3.052 nos 10 dias).
6. **GPS falhando**: viagem com sinal em menos de 80% dos minutos.
7. **Parado no terminal** (até 300 m de uma ponta de traçado) ou **de madrugada** (0h a 4h59): regulagem de horário
   e recolhimento são normais.

## Os quatro vazamentos

### 1. Viagens que não chegaram ao fim e km fora do trajeto (confiança média)

- **Viagem largada**: viagem não completa, com GPS em 80% ou mais dos minutos, que cobriu menos de 70% do trajeto,
  durou 20 min ou mais, e não tem outra viagem do mesmo ônibus a até 10 min (isolada). Valor = viagens x km planejado
  do traçado x R$/km: é o que sai do caixa se ela for aceita como viagem (ou se o pagamento usar km informado).
- Viagem largada colada a uma viagem no outro sentido (a até 10 min) é **possível retorno antecipado**, mas também é a
  assinatura de troca de traçado do detector: fica "a verificar" (confiança baixa).
- **Km fora do trajeto**: soma do deslocamento minuto a minuto em `sem_tracado` (longe de todos os traçados da linha
  por mais de 20 min e fora de garagem), sem saltos acima de 1,5 km/min. Só no detector novo e só em linhas sem
  variantes fora do GTFS; o resto fica "a verificar" ou é ruído.
- Ação sugerida: glosar e auditar; conferir se essas viagens entraram no km pago e exigir que km informado bata com GPS.

### 2. Comboio (confiança média)

- Alerta `comboio` do detector (dois ônibus da mesma linha passando nos mesmos pontos com intervalo mediano curto).
  O mesmo par a menos de 30 min é um episódio só (fica o de mais pontos: conservador).
- Km = (pontos seguidos - 1) x espaçamento médio entre pontos da linha (comprimento do traçado / nº de pontos - 1).
  Conta só o km de um dos dois ônibus.
- Ação sugerida: ajustar despacho (saída regular do terminal) nas linhas com mais comboio e medir de novo.

### 3. Ônibus parado fora da garagem e do terminal (confiança média; o valor usa custo suposto)

- 10 minutos ou mais seguidos com velocidade até 3 km/h e deslocamento até 60 m por minuto, fora da garagem
  detectada, a mais de 300 m das pontas do traçado, entre 5h e meia-noite. Minuto sem sinal interrompe a contagem.
- Local onde 3 ou mais ônibus diferentes ficam parados em 2 ou mais dias (célula de cerca de 200 m) = provável pátio
  ou ponto de apoio não mapeado: fica "a verificar".
- Valor = horas x custo por hora (padrão R$ 50/h, **suposição** de motorista e diesel ligado, editável). É custo da
  operadora, não pagamento direto da Prefeitura; entra na conta da tarifa de remuneração no longo prazo.
- Ação sugerida: fiscalizar os locais da lista (a tela mostra as 6 paradas isoladas mais longas, com link de mapa).

### 4. Ônibus quase vazio (confiança baixa)

- Embarques do Jaé por km de viagem no replay de 21/11 (10h às 11h30, linhas 483, 557, 629, 863 e 867). Viagem
  quase vazia: 2 km ou mais e menos de 1 embarque a cada 2 km.
- Uma manhã de sábado de 90 minutos, fora do período do GPS: mostra o método, não serve para cortar frota.
- Ação sugerida: pedir o Jaé dos 10 dias e rever frota no vale das linhas com menos embarques por km.

## Números de referência (R$ 9,94/km, R$ 50/h, 10 dias)

| | Valor |
| --- | --- |
| Defensável (confiança média) | R$ 46,6 mil |
| 1. Viagens largadas (42) e km fora do trajeto (257 km) | R$ 15,4 mil |
| 2. Comboio (644 episódios, 2.809 km) | R$ 27,9 mil |
| 3. Parado (65 h) | R$ 3,3 mil |
| A verificar (confiança baixa) | R$ 323 mil |
| Número cru do detector, sem limpeza (não usar) | R$ 2,2 milhões |

No período limpo (07 e 08/12, 5 linhas) o defensável é R$ 34,1 mil em 2 dias; os 10 dias somam linhas diferentes e
detector antigo, então não comparar por dia. Com R$ 6,42/km o defensável dos 10 dias cai para R$ 31,3 mil.

Conferência por SQL direto no banco local (mesmos filtros): 872 alertas de comboio no período viram 644 episódios
após juntar o mesmo par a menos de 30 min; 5.116 paradas de 10 min ou mais somam 97.175 minutos antes de separar
terminal, madrugada e local recorrente (o mesmo total da API); 2.023 viagens sobrepostas a outra do mesmo veículo
(o mesmo número de duplicadas da API); 1.244 viagens com progresso fora de escala.

## Limites conhecidos

- **Não é a apuração da SMTR.** A SMTR valida viagens com algoritmo próprio; não temos a lista de viagens validadas nem
  o km pago por linha no período. Sem isso não dá para dizer o que foi efetivamente pago a mais, só o que não deveria
  ser pago se fosse.
- **Regra dos 80%** não é avaliada: não temos o km planejado do dia por linha no console.
- **Garagem** é detectada pelo próprio GPS (célula com 3 ou mais ônibus parados longe do trajeto); garagem pequena ou
  pátio não detectado vira "local recorrente" e sai da conta defensável, mas pode haver casos isolados.
- **GPS congelado** (mesma posição repetida com o ônibus andando) parece parado e não é separado.
- **Espaçamento de pontos** é a média da linha; comboio em trecho de pontos próximos fica superestimado, e em trecho de
  pontos distantes, subestimado.
- **Linhas com variante de trajeto** (565, 880): o GTFS carregado não tem todos os traçados; parte do que parece viagem
  largada ou km fora do trajeto é o ônibus na variante.
- **Jaé** só tem 90 minutos de 21/11; não há embarques no histórico do ao vivo.
- **Cache** de 10 min no backend: no ar, o número muda conforme o histórico cresce.
- Valores de R$/km e o caso MobiRio foram fornecidos pela equipe e devem ser conferidos nos relatórios citados.

## Correções sugeridas no detector (fora deste branch)

1. Chave estável da viagem no histórico (ou apagar a versão antiga quando o início muda) para acabar com duplicadas.
2. Usar o comprimento do traçado do GTFS completo da linha (todas as variantes) em `p2b_frota.py`; hoje
   `comp.get(sid) or 1` gera progresso em metros x 100.
3. Juntar viagem partida no mesmo traçado com intervalo curto antes de classificar a situação.
4. Cadastro de garagens e pontos de apoio oficiais, em vez de só a detecção por agrupamento.

## Rodar local

Sem Docker (como foi feito aqui): Postgres 17 + PostGIS do conda-forge (micromamba), banco na porta 15432.

```bash
# cópia só leitura do histórico da produção (precisa da chave da VPS)
ssh root@<vps> 'docker exec mobilidade-colaborativa-banco-1 sh -c "pg_dump -U \$POSTGRES_USER -d mobilidade -n historico -n vivo -Fc"' > hist.dump
createdb mobilidade && psql -d mobilidade -c 'create extension postgis'
pg_restore -d mobilidade --no-owner --no-acl hist.dump
# papel da aplicação dono dos schemas, console/.env com DATABASE_URL local (ver console/.env.exemplo)
cd console && .venv/bin/python pipeline/rodar.py            # replay de 21/11 (traçados das linhas antigas e Jaé)
.venv/bin/python backend/usuarios.py criar fulano "Nome"
COOKIE_SEGURO=0 .venv/bin/uvicorn backend.app:app --port 8765
# http://localhost:8765/?tela=vazamento
.venv/bin/python -m backend.vazamento 10d                    # mesmos números em JSON, sem servidor
.venv/bin/python -m pytest qa/test_vazamento.py
```

Com Docker: `docker compose -f compose.yml -f compose.local.yml up -d`, restaurar o dump no banco local
(`127.0.0.1:15432`) e abrir `http://localhost:8765/?tela=vazamento`.
