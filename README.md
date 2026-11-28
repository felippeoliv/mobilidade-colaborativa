# Mobilidade colaborativa · Builders Day Rio 2026

Trilha Prefeitura do Rio / SMTR (Desafio 10 do Desafio Rio): *quando o próximo ônibus chega, o que saiu do planejado e o que vale avisar ao passageiro*.

## Acesso à plataforma

**https://mobilidade.187.127.53.75.sslip.io**

| Login | Senha |
|---|---|
| `jurados` | `g7pnpeg2kdYicPRw` |

## Vídeo de apresentação (1 min)

**[Assistir no Google Drive](https://drive.google.com/file/d/1dpxCCNo79SyJGSS7Cnu7xOtJZt3BfylJ/view)**: console de operação (visão geral, frota, alertas, IA e aviso ao público, cidadão) e o fluxo do passageiro no WhatsApp com o bot Valeu.

A ideia: o cidadão contribui (WhatsApp, inclusive áudio) com o que vê no ponto e no ônibus; o relato é cruzado com o GPS da frota e vira alerta para a operação, que decide o que fazer e o que avisar. O ciclo fecha com a resposta ao cidadão.

- **`prototipo/`**: o produto. Console de operação com Frota e Alertas, Postgres + PostGIS, API e front. Comece pelo [README do protótipo](prototipo/README.md).
- `canvas.html` e `canvas-tecnico.html`: a ideia e o desenho técnico (bases de dados, glossário).
- `analise/`, `scripts/`, `dados/`: calibração dos detectores e extrações (Jaé, VLT).
- `diagramas/`: fichas dos diagramas dos canvas.

Protótipo de hackathon. Não é um sistema oficial da Prefeitura do Rio.
