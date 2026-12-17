// Pede o código à Central neste PC. Só atende a página do Sankhya Pass; a Central só atende esta extensão.
const CENTRAL = "http://127.0.0.1:8766/api/pass/codigo";

chrome.runtime.onMessage.addListener((msg, de, responder) => {
  if (de.id !== chrome.runtime.id || de.origin !== "https://pass.snk.services" || msg?.tipo !== "codigo") return;
  fetch(CENTRAL, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-BPMS": "1" },
    body: JSON.stringify({ nome: String(msg.nome || "") }),
    signal: AbortSignal.timeout(10000),
  })
    .then(async (r) => responder(await r.json()))
    .catch(() => responder({ erro: "A Central não respondeu neste PC. Digite o código do celular." }));
  return true; // resposta assíncrona
});
