# Valeu · front-end (bot de WhatsApp + simulador)

Entrada do cidadão no Monitor Colaborativo. A pessoa escaneia o QR code no ponto de ônibus, conversa com o bot no WhatsApp
(qual ônibus, onde desce, como está a viagem) e cada relato vira uma linha na tabela `feedbacks` do banco `mobilidade`.

Node puro, sem framework.

## Fluxo

1. **QR code no ponto** → `/p/<stop_id>`: o site pega uma leitura de localização e abre o WhatsApp com um token.
2. **Qual ônibus?** Lista com as linhas do ponto, por botão, texto ou áudio.
3. **Onde vai descer?** Texto ou áudio; o bot confirma o endereço.
4. **Monitoramento pelo GPS do ônibus:**
   - **A · ônibus atrasou** (ETA + 2 min sem passar no ponto): o bot pede desculpas e registra `atraso`; se a pessoa desiste, registra `abandono`.
   - **B · ônibus passou no ponto:** "Conseguiu pegar?" → `checkin` (lotação, segurança, ar-condicionado, áudio livre, confirmação de localização) ou `nao_parou`.
5. **Pontos:** 500 pts = R$50 de crédito na passagem (simulado).

## Rodar

```bash
npm install
npm start          # só simulador, em http://localhost:3000 (celular simulado + painel do backend)
```

Gravando no banco do Monitor (o Postgres da VPS só escuta em 127.0.0.1):

```bash
cp vps.env.example vps.env   # preencha VPS_* e DATABASE_URL
npm run db-tunnel            # túnel SSH: localhost:5434 → VPS:5434 (deixe aberto)
npm run start:db             # em outro terminal
```

WhatsApp de verdade: `npm run waha` + `npm run live` (WAHA em Docker), ou `npm run baileys` (sem Docker). Ver `.env.example`.

## Ligação com o Monitor Colaborativo

Com `MONITOR_URL` e `MONITOR_TOKEN` (o mesmo `FEEDBACK_TOKEN` do Monitor), `monitor.js` liga o bot ao console:

- **Previsão real**: o próximo ônibus da linha no ponto vem de `GET /api/bot/previsao` (GPS ao vivo). O bot acompanha esse veículo a cada 30 s e dispara sozinho "passou no ponto", "atrasou" ou "saiu do trajeto".
- **Aviso do operador**: o bot busca `GET /api/bot/avisos`, entrega a quem relatou e a quem espera a linha no sentido afetado, e confirma em `POST /api/bot/avisos/entrega`.
- Sem as duas variáveis (ou com o Monitor fora do ar), a previsão é simulada e os botões do painel seguem valendo.

Na VPS: `deploy/publicar.sh` (compose em `deploy/compose.yml`). O WhatsApp sobe desligado; `VALEU_WHATSAPP=baileys` no `.env` liga.

## Formato gravado em `feedbacks`

Um registro por evento, com `tipo` ∈ `checkin` · `atraso` · `nao_parou` · `abandono`. O JSON inteiro vai em `payload` e
os campos também vão separados em colunas (`lotacao`, `seguranca`, `ar_condicionado`, `tags`, `confianca`, `pontos`...).
`origem` é `simulado` para o celular simulado e `whatsapp` para conversas reais.

## Arquivos

| Arquivo | O que faz |
|---|---|
| `bot.js` | máquina de estados da conversa, "AI receptora/avaliadora" (regras), pontos |
| `data.js` | ponto e linhas (GTFS real: BRS Santa Clara, linhas 483 e 557) e destinos reconhecidos |
| `db.js` | grava os relatos em `public.feedbacks` |
| `server.js` | HTTP, webhook (formato WAHA), eventos pro simulador |
| `wa-baileys.js` | transporte alternativo pro WhatsApp sem Docker |
| `whisper/server.py` | transcrição de áudio local (opcional) |
| `public/` | simulador (`index.html`), site do QR (`site.html`), confirmação (`confirm.html`), gerador de QR (`qr.html`) |

Segredos (`.env`, `vps.env`) ficam fora do git.
