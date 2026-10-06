// Horário da mensagem na home (estilo Discord)
document.querySelectorAll("[data-now]").forEach((el) => {
  const d = new Date();
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  el.textContent = "Hoje às " + hh + ":" + mm;
});

// Botões "Copiar"
document.querySelectorAll("[data-copy]").forEach((btn) => {
  const original = btn.textContent;
  btn.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(btn.dataset.copy);
      btn.textContent = "Copiado!";
    } catch (e) {
      btn.textContent = "Não foi possível copiar";
    }
    setTimeout(() => { btn.textContent = original; }, 1800);
  });
});

// Se a foto de perfil não carregar, mostra um círculo vermelho no lugar
document.querySelectorAll("img[data-avatar]").forEach((img) => {
  img.addEventListener("error", () => {
    img.removeAttribute("src");
    img.style.background = "radial-gradient(circle, #ff2d4a 0 35%, #1c0d12 36%)";
  });
});
