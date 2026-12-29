/* Crystal — Importar / Exportar embed e container na dashboard.
 * Formato idêntico ao do /criar do bot:
 *   {"embeds":[{title, description, color:"#hex", footer, thumbnail, image, fields:[{name,value,inline}]}]}
 *   {"containers":[{accent_color:"#hex", blocks:[{tipo:"texto"|"imagem"|"separador", ...}]}]}
 * Também aceita um único objeto de embed solto.
 * Depende de: showToast() e embedFields (definidos no dashboard_guild.html). */
(function () {
  'use strict';

  const MAX_BYTES = 200 * 1024;
  const MAX_FIELDS = 25;
  const MAX_EMBEDS = 10, MAX_CONTAINERS = 3, MAX_BLOCKS = 6;
  const LIM = { title: 256, description: 4000, footer: 2048, name: 256, value: 1024 };

  const $ = (id) => document.getElementById(id);
  const toast = (m, ok = true) => { try { showToast(m, ok); } catch (e) { alert(m); } };

  // ── mapeamento de ids por editor ───────────────────────────────────────────
  function ids(p) {
    if (p === 'am') return { title: 'am-e-title', description: 'am-e-desc', color: 'am-e-color',
      footer: 'am-e-footer', thumbnail: 'am-e-thumb', image: 'am-e-image', colorLabel: null };
    const b = p + '-embed-';
    return { title: b + 'title', description: b + 'desc', color: b + 'color', footer: b + 'footer',
      thumbnail: b + 'thumbnail', image: b + 'image', colorLabel: b + 'color-label' };
  }
  const isUrl = (s) => /^https?:\/\/\S+$/i.test(s || '');
  const clip = (s, n) => String(s == null ? '' : s).slice(0, n);

  function normColor(c) {
    if (typeof c === 'number' && c >= 0 && c <= 0xFFFFFF) return '#' + c.toString(16).padStart(6, '0');
    if (typeof c === 'string') {
      let t = c.trim();
      if (/^#?[0-9a-f]{6}$/i.test(t)) return (t[0] === '#' ? t : '#' + t).toLowerCase();
      if (/^#?[0-9a-f]{3}$/i.test(t)) { t = t.replace('#', ''); return '#' + t.split('').map(x => x + x).join('').toLowerCase(); }
    }
    return null;
  }

  // ── ler / escrever editor ──────────────────────────────────────────────────
  function lerEmbed(p) {
    const m = ids(p), g = (k) => { const el = $(m[k]); return el ? (el.value || '').trim() : ''; };
    const e = {};
    if (g('title')) e.title = g('title');
    if (g('description')) e.description = g('description');
    e.color = normColor(g('color')) || '#5865f2';
    if (g('footer')) e.footer = g('footer');
    const th = g('thumbnail');
    if (th) { if (isUrl(th)) e.thumbnail = th; else e.thumbnail_token = th; }  // user_avatar / guild_icon / video_thumb
    if (g('image')) e.image = g('image');
    let f = [];
    try { f = (typeof embedFields !== 'undefined' && embedFields[p]) || []; } catch (x) { /* sem fields */ }
    if (f.length) e.fields = f.map(x => ({ name: x.name, value: x.value, inline: !!x.inline }));
    return e;
  }

  function setVal(id, v) {
    const el = $(id); if (!el) return;
    el.value = v;
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
  }

  function aplicarEmbed(p, e) {
    const m = ids(p), avisos = [];
    setVal(m.title, clip(e.title, LIM.title));
    setVal(m.description, clip(e.description, LIM.description));
    setVal(m.footer, clip(e.footer, LIM.footer));
    const cor = normColor(e.color != null ? e.color : e.accent_color) || '#5865f2';
    setVal(m.color, cor);
    if (m.colorLabel && $(m.colorLabel)) $(m.colorLabel).textContent = cor.toUpperCase();
    setVal(m.image, isUrl(e.image) ? e.image : '');
    // thumbnail: pode ser <select> com tokens
    const thEl = $(m.thumbnail);
    if (thEl) {
      const want = e.thumbnail_token || e.thumbnail || '';
      if (thEl.tagName === 'SELECT') {
        const opts = Array.from(thEl.options).map(o => o.value);
        if (opts.includes(want)) setVal(m.thumbnail, want);
        else { setVal(m.thumbnail, ''); if (want) avisos.push('thumbnail ignorada (este editor só aceita as opções da lista)'); }
      } else setVal(m.thumbnail, (isUrl(want) || !want) ? want : '');
    }
    // fields
    if (typeof embedFields !== 'undefined' && $(p + '-embed-fields-list')) {
      const fs = (Array.isArray(e.fields) ? e.fields : []).slice(0, MAX_FIELDS)
        .filter(f => f && f.name && f.value)
        .map(f => ({ name: clip(f.name, LIM.name), value: clip(f.value, LIM.value), inline: !!f.inline }));
      embedFields[p] = fs;
      renderFields(p);
      if (Array.isArray(e.fields) && e.fields.length && !fs.length) avisos.push('fields inválidos ignorados');
    } else if (Array.isArray(e.fields) && e.fields.length) avisos.push('este editor não tem fields — ignorados');
    if (e.author_name) avisos.push('author não é suportado aqui — ignorado');
    return avisos;
  }

  // ── validação do JSON ──────────────────────────────────────────────────────
  function parse(texto) {
    if (!texto || !texto.trim()) throw new Error('JSON vazio.');
    if (texto.length > MAX_BYTES) throw new Error('JSON grande demais (máx. 200 KB).');
    let d; try { d = JSON.parse(texto); } catch (x) { throw new Error('JSON inválido: ' + x.message); }
    if (!d || typeof d !== 'object' || Array.isArray(d)) throw new Error('O JSON precisa ser um objeto.');
    return d;
  }
  function extrairEmbeds(d) {
    if (Array.isArray(d.embeds)) return d.embeds.filter(x => x && typeof x === 'object').slice(0, MAX_EMBEDS);
    if (d.title || d.description || d.fields || d.image) return [d];   // embed solto
    return null;
  }
  // Container (Components V2) → embed, para os editores que só suportam embed.
  // texto → descrição (a 1ª linha "# Título" vira o título); 1ª imagem → imagem; separadores são ignorados.
  function containerParaEmbed(c) {
    const textos = [], imgs = [];
    for (const b of (Array.isArray(c.blocks) ? c.blocks : [])) {
      if (!b) continue;
      if (b.tipo === 'texto' && b.conteudo) textos.push(String(b.conteudo));
      else if (b.tipo === 'imagem' && isUrl(b.url)) imgs.push(b.url);
    }
    const e = { color: normColor(c.accent_color) || '#5865f2' };
    if (textos.length) {
      const m = textos[0].match(/^\s*#{1,3}\s+(.+?)\s*(?:\n([\s\S]*))?$/);
      if (m) { e.title = m[1]; textos[0] = (m[2] || '').trim(); }
      const desc = textos.filter(Boolean).join('\n\n');
      if (desc) e.description = desc;
    }
    if (imgs.length) e.image = imgs[0];
    return e;
  }
  function extrairContainers(d) {
    if (Array.isArray(d.containers)) return d.containers.filter(x => x && typeof x === 'object');
    if (Array.isArray(d.blocks)) return [d];            // um container solto
    return null;
  }

  function validarContainers(d) {
    const out = [];
    for (const c of (d.containers || []).slice(0, MAX_CONTAINERS)) {
      if (!c || typeof c !== 'object') continue;
      const blocks = (Array.isArray(c.blocks) ? c.blocks : []).slice(0, MAX_BLOCKS)
        .filter(b => b && ['texto', 'imagem', 'separador'].includes(b.tipo));
      out.push(Object.assign({}, c, { blocks }));
    }
    return out;
  }

  // ── download / clipboard ───────────────────────────────────────────────────
  function baixar(nome, texto) {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([texto], { type: 'application/json' }));
    a.download = nome; document.body.appendChild(a); a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 500);
  }
  async function copiar(texto) {
    try { await navigator.clipboard.writeText(texto); return true; } catch (e) { return false; }
  }

  // ── modal de importação ────────────────────────────────────────────────────
  let _modal = null;
  function abrirImport(titulo, aoAplicar) {
    if (_modal) _modal.remove();
    const ov = document.createElement('div');
    ov.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.6);z-index:9999;display:flex;align-items:center;justify-content:center;padding:16px';
    ov.innerHTML = `<div style="background:var(--bg-card,#1e1f2b);border:1px solid rgba(255,255,255,.1);border-radius:14px;padding:20px;width:min(640px,100%);max-height:90vh;overflow:auto">
      <h3 style="margin:0 0 6px">${titulo}</h3>
      <div class="form-hint" style="margin-bottom:10px">Cole o JSON (mesmo formato do <code>/criar</code>) ou escolha um arquivo <code>.json</code>.</div>
      <textarea class="form-textarea" rows="12" spellcheck="false" style="width:100%;font-family:monospace" id="eio-text" placeholder='{"embeds":[{"title":"...","description":"..."}]}'></textarea>
      <div id="eio-err" style="color:#f87171;margin:8px 0;min-height:1em;font-size:.9em"></div>
      <div style="display:flex;gap:8px;flex-wrap:wrap">
        <input type="file" id="eio-file" accept=".json,application/json" style="display:none">
        <button type="button" class="chip" id="eio-pick">📂 Escolher arquivo</button>
        <button type="button" class="btn-save" id="eio-ok">✅ Aplicar</button>
        <button type="button" class="chip" id="eio-cancel">Cancelar</button>
      </div></div>`;
    document.body.appendChild(ov); _modal = ov;
    const T = ov.querySelector('#eio-text'), E = ov.querySelector('#eio-err');
    const fechar = () => { ov.remove(); _modal = null; };
    ov.addEventListener('mousedown', (ev) => { if (ev.target === ov) fechar(); });
    ov.querySelector('#eio-cancel').onclick = fechar;
    ov.querySelector('#eio-pick').onclick = () => ov.querySelector('#eio-file').click();
    ov.querySelector('#eio-file').onchange = (ev) => {
      const f = ev.target.files[0]; if (!f) return;
      if (f.size > MAX_BYTES) { E.textContent = 'Arquivo grande demais (máx. 200 KB).'; return; }
      const r = new FileReader(); r.onload = () => { T.value = String(r.result || ''); E.textContent = ''; };
      r.readAsText(f);
    };
    ov.querySelector('#eio-ok').onclick = () => {
      try { const msg = aoAplicar(T.value); fechar(); toast(msg || 'Importado! Revise e salve.'); }
      catch (x) { E.textContent = x.message; }
    };
    T.focus();
  }

  // ── toolbar ────────────────────────────────────────────────────────────────
  function toolbar(onExp, onImp) {
    const bar = document.createElement('div');
    bar.className = 'eio-bar';
    bar.style.cssText = 'display:flex;gap:8px;flex-wrap:wrap;margin:0 0 12px';
    const mk = (t, fn) => { const b = document.createElement('button'); b.type = 'button'; b.className = 'chip'; b.textContent = t; b.onclick = fn; bar.appendChild(b); };
    mk('📤 Exportar embed', onExp);
    mk('📥 Importar embed/container', onImp);
    return bar;
  }

  function plugarEmbed(p, nome) {
    const t = $(ids(p).title);
    if (!t) return;
    const grid = t.closest('.embed-builder-grid') || t.closest('.form-group');
    if (!grid || !grid.parentNode) return;
    if (grid.previousElementSibling && grid.previousElementSibling.classList.contains('eio-bar')) return;
    const bar = toolbar(
      async () => {
        const txt = JSON.stringify({ embeds: [lerEmbed(p)] }, null, 2);
        baixar(`embed-${nome}.json`, txt);
        toast((await copiar(txt)) ? 'Embed exportada (arquivo baixado e copiada).' : 'Embed exportada (arquivo baixado).');
      },
      () => abrirImport('📥 Importar embed ou container', (txt) => {
        const d = parse(txt);
        let arr = extrairEmbeds(d), eraContainer = false;
        if (!arr || !arr.length) {
          const cs = extrairContainers(d);
          if (!cs || !cs.length) throw new Error('Nenhuma embed ou container encontrado no JSON.');
          // editor com modo container (painel de ticket): mantém como CONTAINER, sem converter
          const jt = $(p + '-json-text');
          if (jt && window.tpMsgModo) {
            jt.value = JSON.stringify({ containers: validarContainers({ containers: cs }) }, null, 2);
            window.tpMsgModo('json');
            return 'Container importado como container! Revise e salve.';
          }
          arr = cs.map(containerParaEmbed); eraContainer = true;
        }
        const av = aplicarEmbed(p, arr[0]);
        if (eraContainer) av.unshift('container convertido em embed (texto → descrição, 1ª imagem → imagem; separadores ignorados)');
        let msg = (eraContainer ? 'Container importado como embed!' : 'Embed importada!') + ' Revise e salve.';
        if (arr.length > 1) msg += ' (usada só a 1ª de ' + arr.length + ')';
        if (av.length) msg += ' Avisos: ' + av.join('; ') + '.';
        return msg;
      })
    );
    bar.classList.add('eio-bar');
    grid.parentNode.insertBefore(bar, grid);
  }

  function plugarJsonVerif(id, arquivo) {
    id = id || 'verif-json-text'; arquivo = arquivo || 'mensagem-verificacao.json';
    const ta = $(id);
    if (!ta || ta.parentNode.querySelector('.eio-bar')) return;
    const bar = toolbar(
      async () => {
        const txt = (ta.value || '').trim();
        const d = parse(txt);
        if (!d.embeds && !d.containers) throw new Error('nada');
        const out = JSON.stringify(d, null, 2);
        baixar(arquivo, out);
        toast((await copiar(out)) ? 'Exportado (arquivo baixado e copiado).' : 'Exportado (arquivo baixado).');
      },
      () => abrirImport('📥 Importar embed / container', (txt) => {
        const d = parse(txt);
        let out;
        if (Array.isArray(d.blocks)) out = { containers: validarContainers({ containers: [d] }) };
        else if (Array.isArray(d.containers)) out = { containers: validarContainers(d) };
        else { const arr = extrairEmbeds(d); if (!arr) throw new Error('JSON sem "embeds" nem "containers".'); out = { embeds: arr }; }
        if (!(out.containers || out.embeds).length) throw new Error('Nada válido para importar.');
        ta.value = JSON.stringify(out, null, 2);
        ta.dispatchEvent(new Event('input', { bubbles: true }));
        return (out.containers ? 'Container' : 'Embed') + ' importado! Revise e salve.';
      })
    );
    const [bExp, bImp] = bar.children;
    bExp.textContent = '📤 Exportar embed/container'; bImp.textContent = '📥 Importar embed/container';
    // exportar com tratamento de erro
    const orig = bExp.onclick;
    bExp.onclick = async () => { try { await orig(); } catch (x) { toast(x.message === 'nada' ? 'JSON sem embeds/containers.' : x.message, false); } };
    ta.parentNode.insertBefore(bar, ta);
  }

  function init() {
    const editores = { wc: 'boas-vindas', wd: 'boas-vindas-dm', lv: 'saida', xp: 'xp', yt: 'youtube',
      tp: 'ticket', pt: 'parceria', cc: 'comando', verif: 'verificacao', am: 'mensagem-automatica' };
    Object.keys(editores).forEach(p => plugarEmbed(p, editores[p]));
    plugarJsonVerif();
    plugarJsonVerif('tp-json-text', 'painel-ticket.json');
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();

  window.CrystalEmbedIO = { lerEmbed, aplicarEmbed, parse, extrairEmbeds, extrairContainers, containerParaEmbed, validarContainers, normColor };
})();
