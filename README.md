# Mobilidade colaborativa · Builders Day Rio 2026

Trilha Prefeitura do Rio / SMTR (Desafio 10 do Desafio Rio): *quando o próximo ônibus chega, o que saiu do planejado e o que vale avisar ao passageiro*.

## Acesso à plataforma

**https://mobilidade.187.127.53.75.sslip.io**

| Login | Senha |
|---|---|
| `jurados` | `g7pnpeg2kdYicPRw` |

## Vídeo de apresentação (1 min)

**[Assistir no Google Drive](https://drive.google.com/file/d/1dpxCCNo79SyJGSS7Cnu7xOtJZt3BfylJ/view)**: console de operação (visão geral, frota, alertas, IA e aviso ao público, cidadão) e o fluxo do passageiro no WhatsApp com o bot Valeu.

A ideia: o cidadão contribui (WhatsApp, inclusive áudio) com o que vê no ponto e no ônibus; o relato passa pelo Crivo (o motor que confere cada dado com o GPS da frota, o planejado e o contexto da cidade, como a chuva) e vira alerta para a operação, que decide o que fazer e o que avisar. O ciclo fecha com a resposta ao cidadão.

Como as partes se ligam (tudo ao vivo, GPS da SMTR minuto a minuto):

1. **Bot → passageiro**: a previsão do próximo ônibus no ponto vem do GPS ao vivo do Monitor, e é o GPS que dispara "seu ônibus passou" ou "atrasou".
2. **Passageiro → operação**: cada relato do bot é conferido no GPS e vira alerta no console (intervalo longo reforçado, lotação, ar-condicionado, direção perigosa, não parou no ponto).
3. **Operação → passageiro**: o aviso publicado pelo operador chega no WhatsApp de quem relatou e de quem espera a linha naquele sentido, e o alerta mostra a quantas pessoas chegou.

## Estrutura

```
console/       console da operação (Monitor Colaborativo): API, front, pipeline e coletor ao vivo
valeu/         Valeu, bot de WhatsApp do passageiro (e celular simulado), com o whisper/ de transcrição
banco/         init do Postgres + PostGIS (cria o usuário da aplicação num banco novo)
pesquisa/      análise, scripts e dados de calibração dos detectores (Jaé, VLT) e rascunhos
docs/          canvas da ideia, canvas técnico e as fichas dos diagramas
scripts/       baixar-evento.sh: dados públicos da organização (GTFS, exemplos) em evento/
compose.yml    todos os serviços: banco, console, coletor, valeu, whisper
compose.local.yml   ambiente local (banco próprio, portas no 127.0.0.1, sem Traefik)
publicar.sh    deploy do commit atual na VPS
```

Comece pelo [README do console](console/README.md) e pelo [README do Valeu](valeu/README.md).

## Ambientes

| | Onde | Banco | Como sobe |
|---|---|---|---|
| **Local** | Mac ou Hermes | próprio, volume `mobilidade-colaborativa_banco` | `docker compose -f compose.yml -f compose.local.yml up -d` |
| **Produção** | VPS, `/docker/mobilidade-colaborativa` | volume `mobilidade-db_dados` | `./publicar.sh [console\|valeu\|tudo]` |

Primeira vez no local:

```bash
cp .env.exemplo .env          # troque as senhas e o CONSOLE_TOKEN
scripts/baixar-evento.sh      # GTFS e exemplos da organização em evento/
docker compose -f compose.yml -f compose.local.yml up -d
# replay de 21/11 no banco local:
docker compose -f compose.yml -f compose.local.yml run --rm console python pipeline/rodar.py
docker compose -f compose.yml -f compose.local.yml exec console python backend/usuarios.py criar fulano "Nome"
```

Console em http://localhost:8765, celular simulado do Valeu em http://localhost:3000. O coletor local também lê o GPS ao vivo da SMTR.

Regras: o GitHub é a fonte única. Mudança entra por branch e o deploy sai de um commit da `main` (o `publicar.sh` recusa se houver mudança sem commit). Ninguém desenvolve contra o banco de produção. Na VPS, o `publicar.sh` mantém o `.env` e a pasta `dados/` e guarda a versão anterior em `anterior/`; o commit publicado fica em `VERSAO`.

Protótipo de hackathon. Não é um sistema oficial da Prefeitura do Rio.
