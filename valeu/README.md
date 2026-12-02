# Valeu (bot de WhatsApp + simulador)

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

Gravando no banco local (o do `compose.local.yml`; nunca o de produção):

```bash
docker compose -f compose.yml -f compose.local.yml up -d banco console   # na raiz do repo
cp .env.exemplo .env         # aqui em valeu/: DATABASE_URL local, CONSOLE_URL=http://localhost:8765 e CONSOLE_TOKEN
npm run start:banco
```

Ou tudo no Docker, já ligado ao console e ao banco locais: `docker compose -f compose.yml -f compose.local.yml up -d` na raiz (simulador em http://localhost:3000).

WhatsApp de verdade: `npm run waha` + `npm run live` (WAHA em Docker), ou `npm run baileys` (sem Docker). Ver `.env.exemplo`.

Scripts que mexem no banco (`sortear-ponto`, `reset:whatsapp`) usam o `DATABASE_URL` do `.env`. Para rodar na produção, rode dentro do container, na VPS:
`cd /docker/mobilidade-colaborativa && docker compose exec valeu node scripts/reset-whatsapp.js`.

## Ligação com o console

Com `CONSOLE_URL` e `CONSOLE_TOKEN` (o mesmo valor do console), `monitor.js` liga o bot ao console:

- **Previsão real**: o próximo ônibus da linha no ponto vem de `GET /api/bot/previsao` (GPS ao vivo). O bot acompanha esse veículo a cada 30 s e dispara sozinho "passou no ponto", "atrasou" ou "saiu do trajeto".
- **Aviso do operador**: o bot busca `GET /api/bot/avisos`, entrega a quem relatou e a quem espera a linha no sentido afetado, e confirma em `POST /api/bot/avisos/entrega`.
- Sem as duas variáveis (ou com o Monitor fora do ar), a previsão é simulada e os botões do painel seguem valendo.

Na VPS: `./publicar.sh valeu` na raiz do repo. O WhatsApp liga com `VALEU_WHATSAPP=baileys` no `.env` da VPS.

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

Segredos (`.env`) ficam fora do git.
