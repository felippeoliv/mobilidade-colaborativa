// IA do Valeu (Claude): entende cada mensagem do cidadão no contexto da etapa da conversa
// e escreve a interpretação de cada relato (coluna feedbacks.interpretacao do Monitor).
// Sem ANTHROPIC_API_KEY, fica desligada e o bot usa só as regras.
const Anthropic = require("@anthropic-ai/sdk");

const MODEL = process.env.AI_MODEL || "claude-opus-5-5";
const ON = !!process.env.ANTHROPIC_API_KEY;
const client = ON ? new (Anthropic.default || Anthropic)({ timeout: 20000, maxRetries: 1 }) : null;

// Opus 5.5 pode recusar por classificador de segurança: "default" manda pro modelo de reserva no mesmo pedido.
const BASE = {
  model: MODEL,
  betas: ["server-side-fallback-2026-07-01"],
  fallbacks: "default",
};

async function askJSON({ system, user, schema, effort = "low", maxTokens = 2000 }) {
  const res = await client.beta.messages.create({
    ...BASE,
    max_tokens: maxTokens,
    system,
    messages: [{ role: "user", content: user }],
    output_config: { effort, format: { type: "json_schema", schema } },
  });
  if (res.stop_reason === "refusal" || res.stop_reason === "max_tokens") throw new Error("IA parou: " + res.stop_reason);
  const txt = res.content.filter((b) => b.type === "text").map((b) => b.text).join("");
  return JSON.parse(txt);
}

// ---------- 1. entender a mensagem ----------
const SYSTEM_INTERPRETAR = `Você é o "ouvido" do Valeu, um bot de WhatsApp da cidade do Rio de Janeiro que coleta relatos de quem anda de ônibus.
Você NÃO conversa direto com a pessoa: recebe a etapa atual da conversa e a última mensagem dela (texto digitado ou transcrição de áudio, que pode ter erros de transcrição, gírias cariocas, abreviações e erros de digitação) e devolve o que ela quis dizer, em JSON.

Campos:
- "opcao": se a mensagem corresponde a uma das "opcoes" da etapa, copie o texto EXATO dessa opção (ex.: "tá lotadão" → "🔴 Lotado / apertado"; "peguei sim" → "✅ Peguei!"; "pode ser" na confirmação → "✅ Isso"). Se nenhuma corresponder, "".
- "destino": se a pessoa diz onde vai descer e o lugar está em "destinos_da_linha", copie o nome EXATO da lista (considere apelidos, pontos de referência, nomes parciais e erros de transcrição: "saens pena" → "Saens Peña"). Senão, "".
- "destino_fora_da_lista": se ela cita um lugar que não está na lista, escreva o lugar limpo (sem "vou descer no"). Senão, "".
- "embarcou": true só se a pessoa disser que já entrou/pegou o ônibus.
- "pular": true se ela não quiser responder esta etapa ("deixa pra lá", "não quero", "pula").
- "resposta": só se ela fizer uma pergunta, reclamar de algo fora do roteiro ou disser algo que pede reação. Uma ou duas frases curtas, informais, gentis, em português do Rio, sem inventar dados: use só o que estiver no contexto (ex.: "previsao_do_onibus") e sem prometer o que o bot não faz. Senão, "".
- "relato": tudo que ela contou de útil sobre a viagem ou o ônibus (lotação, atraso, segurança, motorista, ar, estado do ônibus), reescrito de forma limpa. Senão, "".`;

const SCHEMA_INTERPRETAR = {
  type: "object",
  additionalProperties: false,
  required: ["opcao", "destino", "destino_fora_da_lista", "embarcou", "pular", "resposta", "relato"],
  properties: {
    opcao: { type: "string" },
    destino: { type: "string" },
    destino_fora_da_lista: { type: "string" },
    embarcou: { type: "boolean" },
    pular: { type: "boolean" },
    resposta: { type: "string" },
    relato: { type: "string" },
  },
};

async function interpret(ctx, mensagem) {
  if (!ON) return null;
  const user = JSON.stringify({ ...ctx, mensagem }, null, 1);
  const r = await askJSON({ system: SYSTEM_INTERPRETAR, user, schema: SCHEMA_INTERPRETAR });
  // só aceita opção/destino que existem de verdade
  if (r.opcao && !(ctx.opcoes || []).includes(r.opcao)) r.opcao = "";
  if (r.destino && !(ctx.destinos_da_linha || []).includes(r.destino)) { r.destino_fora_da_lista ||= r.destino; r.destino = ""; }
  return r;
}

// ---------- 2. interpretar o relato pronto (vai pra feedbacks.interpretacao) ----------
const SYSTEM_ANALISAR = `Você analisa relatos de passageiros de ônibus do Rio de Janeiro para a equipe da prefeitura que decide onde colocar recursos (mais ônibus, fiscalização, segurança, manutenção).
Recebe o relato estruturado (respostas de botão) e tudo o que a pessoa escreveu ou falou. Devolva JSON:
- "resumo": uma frase objetiva, em português, do que aconteceu (sem dados pessoais).
- "categorias": temas presentes, entre: superlotacao, atraso, nao_parou, seguranca, assedio, direcao_perigosa, ar_condicionado, manutencao, acessibilidade, tarifa, elogio, outro.
- "gravidade": "baixa" | "media" | "alta" ("alta" para risco à integridade: assédio, violência, direção perigosa, porta aberta, superlotação extrema).
- "acao_sugerida": uma ação curta e concreta para o operador, ou "".
- "requer_atencao_imediata": true só para risco à integridade em andamento.
- "coerente": false se as respostas se contradizem ou parecem trote.`;

const SCHEMA_ANALISAR = {
  type: "object",
  additionalProperties: false,
  required: ["resumo", "categorias", "gravidade", "acao_sugerida", "requer_atencao_imediata", "coerente"],
  properties: {
    resumo: { type: "string" },
    categorias: { type: "array", items: { type: "string", enum: ["superlotacao", "atraso", "nao_parou", "seguranca", "assedio", "direcao_perigosa", "ar_condicionado", "manutencao", "acessibilidade", "tarifa", "elogio", "outro"] } },
    gravidade: { type: "string", enum: ["baixa", "media", "alta"] },
    acao_sugerida: { type: "string" },
    requer_atencao_imediata: { type: "boolean" },
    coerente: { type: "boolean" },
  },
};

async function analyze(relato, falas) {
  if (!ON) return null;
  const r = await askJSON({ system: SYSTEM_ANALISAR, user: JSON.stringify({ relato, falas }, null, 1), schema: SCHEMA_ANALISAR, effort: "medium" });
  return { ...r, modelo: MODEL, gerado_em: new Date().toISOString() };
}

module.exports = { ON, MODEL, interpret, analyze };
