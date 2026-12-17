// Ao marcar o autenticador do PC (ex.: SK-Pass-Auto), preenche o código. Nunca clica em Entrar.
(() => {
  const ehRadio = (e) => e instanceof HTMLInputElement && e.type === "radio";
  const campo = () => [...document.querySelectorAll("input")].find((e) =>
    !["hidden", "radio", "checkbox", "submit", "button", "password", "email"].includes(e.type) && e.offsetParent !== null);
  const nomeDe = (radio) => (radio.labels?.[0]?.textContent || radio.nextElementSibling?.textContent || "").trim();
  const telaDoCodigo = () => /c[óo]digo de verifica|one-time code|verification code/i.test(document.body.innerText);

  let preenchido = "";   // último código posto por esta extensão
  let pedido = 0;        // troca de opção invalida o pedido anterior
  let relogio = null;

  function aviso(texto) {
    let el = document.getElementById("central-bpms-aviso");
    if (!el) {
      el = document.createElement("div");
      el.id = "central-bpms-aviso";
      el.setAttribute("role", "status");
      el.style.cssText = "font-size:13px;margin-top:6px;color:#00694a";
      campo()?.insertAdjacentElement("afterend", el);
    }
    el.textContent = texto;
  }

  function escrever(valor) {
    const c = campo();
    if (!c) return;
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(c, valor);
    c.dispatchEvent(new Event("input", { bubbles: true }));
    c.dispatchEvent(new Event("change", { bubbles: true }));
  }

  async function preencher(radio, renovacoes = 10) {
    const meu = ++pedido;
    clearTimeout(relogio);
    const r = await chrome.runtime.sendMessage({ tipo: "codigo", nome: nomeDe(radio) }).catch(() => null);
    if (meu !== pedido || !radio.checked || !campo()) return;
    if (r?.outro) {                       // não é o autenticador do PC: limpa só o que a extensão pôs
      if (preenchido && campo().value === preenchido) escrever("");
      preenchido = "";
      aviso("");
      return;
    }
    if (!r?.codigo) return aviso(r?.erro || "Não consegui o código. Digite o código do celular.");
    if (campo().value && campo().value !== preenchido) return;   // a pessoa já está digitando
    preenchido = r.codigo;
    escrever(r.codigo);
    aviso("Código preenchido pela Central. Clique em Entrar.");
    // O código vence a cada 30 s: troca pelo novo se a pessoa ainda não entrou nem mexeu no campo.
    relogio = setTimeout(() => {
      if (campo()?.value !== preenchido) return;
      if (renovacoes > 0) return preencher(radio, renovacoes - 1);
      escrever("");
      preenchido = "";
      aviso("O código venceu. Marque a opção de novo ou recarregue a página.");
    }, (r.segundos + 1) * 1000);
  }

  document.addEventListener("change", (e) => {
    if (ehRadio(e.target) && e.target.checked && telaDoCodigo()) preencher(e.target);
  });
  // Opção já marcada ao abrir a tela. Depois de um código recusado, não repete sozinho (erros seguidos bloqueiam a conta).
  const marcado = [...document.querySelectorAll("input[type=radio]")].find((e) => e.checked);
  if (marcado && telaDoCodigo() && !/inv[áa]lid/i.test(document.body.innerText)) preencher(marcado);
})();
