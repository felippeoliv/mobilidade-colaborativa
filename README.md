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

- **`front-end/`**: o Valeu, bot de WhatsApp do passageiro (e celular simulado). Ver o [README do bot](front-end/README.md).
- **`prototipo/`**: o produto. Console de operação com Frota e Alertas, Postgres + PostGIS, API e front. Comece pelo [README do protótipo](prototipo/README.md).
- `canvas.html` e `canvas-tecnico.html`: a ideia e o desenho técnico (bases de dados, glossário, alertas e o pipeline ao vivo com o histórico).
- `analise/`, `scripts/`, `dados/`: calibração dos detectores e extrações (Jaé, VLT).
- `diagramas/`: fichas dos diagramas dos canvas.

Protótipo de hackathon. Não é um sistema oficial da Prefeitura do Rio.
