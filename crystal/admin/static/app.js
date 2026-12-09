// Helpers compartilhados por todas as páginas do painel admin.

function debounce(fn, delay = 250) {
  let t;
  return (...args) => {
    clearTimeout(t);
    t = setTimeout(() => fn(...args), delay);
  };
}

function fmtDuration(seconds) {
  if (seconds <= 0) return "expirado";
  const d = Math.floor(seconds / 86400);
  const h = Math.floor((seconds % 86400) / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const partes = [];
  if (d) partes.push(`${d}d`);
  if (h) partes.push(`${h}h`);
  if (!d && m) partes.push(`${m}m`);
  return partes.length ? partes.join(" ") : "menos de 1m";
}

// Escapa texto vindo do banco antes de colocar em innerHTML (logs têm campos de usuário!)
function esc(v) {
  if (v === null || v === undefined) return "";
  return String(v).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function fmtNum(n) {
  return Number(n || 0).toLocaleString("pt-BR");
}

function userCell(u) {
  const av = u.avatar ? `<img src="${esc(u.avatar)}" style="width:22px;height:22px;border-radius:50%;vertical-align:middle;margin-right:6px;">` : "👤 ";
  return `${av}<b>${esc(u.username)}</b> <span style="color:var(--text-dim)">(${esc(u.user_id)})</span>`;
}

function fmtDate(ts) {
  if (!ts) return "-";
  return new Date(ts * 1000).toLocaleString("pt-BR");
}

function toast(msg, tipo = "ok") {
  let el = document.getElementById("crystal-toast");
  if (!el) {
    el = document.createElement("div");
    el.id = "crystal-toast";
    el.style.position = "fixed";
    el.style.bottom = "24px";
    el.style.right = "24px";
    el.style.padding = "12px 20px";
    el.style.borderRadius = "10px";
    el.style.fontWeight = "700";
    el.style.fontSize = "13px";
    el.style.zIndex = "999";
    el.style.transition = "opacity .2s";
    document.body.appendChild(el);
  }
  el.style.background = tipo === "erro" ? "#a3121f" : "#1e7d3c";
  el.style.color = "#fff";
  el.textContent = msg;
  el.style.opacity = "1";
  clearTimeout(el._timeout);
  el._timeout = setTimeout(() => (el.style.opacity = "0"), 2500);
}

/**
 * Liga um <input> a uma caixinha de sugestões (autocomplete). Aceita busca
 * tanto por ID quanto por nome — quem decide isso é o endpoint chamado.
 *
 * @param {HTMLInputElement} input
 * @param {HTMLElement} box - container onde as sugestões aparecem
 * @param {(q: string) => Promise<Array>} fetchFn - retorna a lista de resultados
 * @param {(item: any) => string} renderFn - HTML de cada item
 * @param {(item: any) => void} onSelect - chamado quando o usuário clica num item
 */
function setupAutocomplete(input, box, fetchFn, renderFn, onSelect) {
  const run = debounce(async () => {
    const q = input.value.trim();
    if (!q) {
      box.classList.remove("show");
      box.innerHTML = "";
      return;
    }
    const results = await fetchFn(q);
    if (!results.length) {
      box.classList.remove("show");
      box.innerHTML = "";
      return;
    }
    box.innerHTML = results.map((r, i) => `<div class="item" data-i="${i}">${renderFn(r)}</div>`).join("");
    box.classList.add("show");
    box.querySelectorAll(".item").forEach((el, i) => {
      el.addEventListener("click", () => {
        box.classList.remove("show");
        onSelect(results[i]);
      });
    });
  }, 250);

  input.addEventListener("input", run);
  document.addEventListener("click", (e) => {
    if (!box.contains(e.target) && e.target !== input) box.classList.remove("show");
  });
}

async function getJSON(url) {
  try {
    const r = await fetch(url);
    if (r.status === 401) { location.href = "/login?next=" + encodeURIComponent(location.pathname); return { ok: false }; }
    return await r.json();
  } catch (e) {
    return { ok: false, error: "falha de rede" };
  }
}

async function postJSON(url, body, method = "POST") {
  try {
    const r = await fetch(url, {
      method,
      headers: { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    return await r.json();
  } catch (e) {
    return { ok: false, error: "falha de rede" };
  }
}
