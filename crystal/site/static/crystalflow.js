/* Crystal Flow — editor visual em blocos (Blockly, visual estilo Scratch).
 * Depende de: GUILD_ID e showToast() (definidos no dashboard_guild.html).
 * Os blocos vêm da API (/x/flow/spec) — a mesma lista que o bot executa. */
(function () {
  'use strict';
  const BLOCKLY_CDN = 'https://cdn.jsdelivr.net/npm/blockly@10.4.3/';
  const API = () => `/api/dashboard/${GUILD_ID}/x/flow`;
  const $ = (id) => document.getElementById(id);

  let ws = null, spec = null, indice = [], toolboxPorTipo = {};
  let atual = null;            // nome do projeto aberto
  let lista = [];              // [{name, enabled}]
  let sujo = false, pronto = false, carregando = false, timerConsole = null, busca = '';

  const toast = (m, ok = true) => { try { showToast(m, ok); } catch (e) { console.log(m); } };

  function carregarScript(src) {
    return new Promise((res, rej) => {
      const s = document.createElement('script');
      s.src = src; s.onload = res; s.onerror = () => rej(new Error('Falha ao carregar ' + src));
      document.head.appendChild(s);
    });
  }

  async function api(path, opts) {
    const r = await fetch(API() + path, opts);
    let j = {};
    try { j = await r.json(); } catch (e) { /* vazio */ }
    if (!r.ok) throw new Error(j.error || ('Erro ' + r.status));
    return j;
  }
  const post = (path, body) => api(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });

  // ── helpers para montar exemplos ─────────────────────────────────────────
  function B(type, fields, inputs, next) {
    const b = { type };
    if (fields) b.fields = fields;
    if (inputs) {
      b.inputs = {};
      for (const k in inputs) {
        const v = inputs[k];
        if (typeof v === 'string') b.inputs[k] = { shadow: { type: 'shadow_text', fields: { TEXT: v } } };
        else if (typeof v === 'number') b.inputs[k] = { shadow: { type: 'shadow_num', fields: { NUM: v } } };
        else b.inputs[k] = { block: v };
      }
    }
    if (next) b.next = { block: next };
    return b;
  }
  function S(type, fields, inputs, stmts, next) {   // bloco com "dentro" (DO / ELSE)
    const b = B(type, fields, inputs, next);
    b.inputs = b.inputs || {};
    for (const k in (stmts || {})) b.inputs[k] = { block: stmts[k] };
    return b;
  }
  function projeto(...topo) {
    return { blocks: { languageVersion: 0, blocks: topo.map((b, i) => Object.assign({ x: 40, y: 40 + i * 260 }, b)) } };
  }

  const EXEMPLOS = {
    'Boas-vindas': () => projeto(
      B('evt_member_join', null, null,
        B('msg_send', null, { TEXT: 'Bem-vindo(a) {membro} ao **{servidor}**! 🎉 Agora somos {servidor.membros} membros.' }))),
    'Anti-link': () => projeto(
      B('evt_message', { MODE: 'any' }, { TEXT: '' }, S('ctl_if', null,
        { COND: B('tx_has_link', null, { T: B('ev_text') }) }, {
          DO: B('msg_delete_event', null, null,
            B('msg_send', null, { TEXT: '{membro}, links não são permitidos aqui! 🚫' }))
        }))),
    'Comando !ola': () => projeto(
      B('evt_command', { NAME: 'ola' }, null,
        B('msg_reply', null, { TEXT: 'Olá, {membro.nome}! Eu sou o Crystal Flow 💎' }))),
    'Cargo por botão': () => projeto(
      B('evt_command', { NAME: 'painel' }, null,
        B('msg_buttons', { STYLE: 'success' }, { TEXT: 'Clique para pegar o cargo:', LABEL: 'Pegar cargo', CH: '' })),
      B('evt_button', { ID: 'meu-botao' }, null,
        B('mb_role_toggle', null, { R: 'Membro', M: '' },
          B('msg_answer', { EPH: '1' }, { TEXT: 'Pronto! Cargo alternado ✅' })))),
    'Contador de mensagens': () => projeto(
      B('evt_message', { MODE: 'any' }, { TEXT: '' },
        B('mv_change', { NAME: 'mensagens' }, { M: '', VALUE: 1 })),
      B('evt_command', { NAME: 'msgs' }, null,
        B('msg_reply', null, { TEXT: B('tx_join', null, { A: 'Você já mandou ', B: B('mv_get', { NAME: 'mensagens' }, { M: '' }) }) }))),
  };

  // ── cores / tema ─────────────────────────────────────────────────────────
  function hue(h) { return Blockly.utils.colour.hsvToHex(h, 0.55, 0.92 * 255); }

  function montarTema(cats) {
    const blockStyles = { cf_sombra: { colourPrimary: '#ffffff', colourSecondary: '#ffffff', colourTertiary: '#d8d8e8' } };
    const categoryStyles = {};
    cats.forEach(c => {
      const h = hue(c.hue);
      blockStyles['cf_' + c.id] = { colourPrimary: h };
      categoryStyles['cf_' + c.id] = { colour: h };
    });
    return Blockly.Theme.defineTheme('crystalflow', {
      name: 'crystalflow', base: Blockly.Themes.Classic, blockStyles, categoryStyles,
      componentStyles: {
        workspaceBackgroundColour: '#0e0e16', toolboxBackgroundColour: '#14141f', toolboxForegroundColour: '#e7e7f3',
        flyoutBackgroundColour: '#1a1a28', flyoutForegroundColour: '#cfcfe0', flyoutOpacity: 0.97,
        scrollbarColour: '#4b4b63', scrollbarOpacity: 0.6, insertionMarkerColour: '#ffffff', insertionMarkerOpacity: 0.3,
        cursorColour: '#a78bfa',
      },
      fontStyle: { family: 'Inter, system-ui, sans-serif', weight: '700', size: 11 },
    });
  }

  // ── toolbox ──────────────────────────────────────────────────────────────
  function montarToolbox(cats) {
    const contents = [{ kind: 'category', name: '🔎 Busca', categorystyle: 'cf_util', custom: 'CF_SEARCH' }];
    cats.forEach(c => {
      if (c.id === 'variaveis') contents.push({ kind: 'category', name: c.name, categorystyle: 'cf_' + c.id, custom: 'CF_VARS' });
      else contents.push({ kind: 'category', name: c.name, categorystyle: 'cf_' + c.id, contents: c.blocks });
    });
    return { kind: 'categoryToolbox', contents };
  }

  function registrarCallbacks(cats) {
    const varCat = cats.find(c => c.id === 'variaveis');
    ws.registerButtonCallback('cfNovaVar', () => {
      Blockly.dialog.prompt('Nome da nova variável:', '', (nome) => {
        nome = (nome || '').trim();
        if (!nome) return;
        if (!/^[\p{L}\p{N}_ -]{1,40}$/u.test(nome)) { toast('Use letras, números, espaço, - e _ (até 40).', false); return; }
        ws.createVariable(nome);
        ws.getToolbox().refreshSelection();
      });
    });
    ws.registerToolboxCategoryCallback('CF_VARS', (w) => {
      const out = [{ kind: 'button', text: '➕ Criar variável', callbackKey: 'cfNovaVar' }];
      const vars = w.getAllVariables();
      varCat.blocks.forEach(b => {
        const copia = JSON.parse(JSON.stringify(b));
        if (vars.length && /^(var_)/.test(copia.type)) copia.fields = Object.assign({}, copia.fields, { VAR: { id: vars[0].getId() } });
        out.push(copia);
      });
      return out;
    });
    ws.registerToolboxCategoryCallback('CF_SEARCH', () => {
      const q = busca.trim().toLowerCase();
      if (!q) return [{ kind: 'label', text: 'Digite na caixa de busca acima para achar qualquer bloco.' }];
      const achados = indice.filter(i => i.texto.includes(q)).slice(0, 60);
      if (!achados.length) return [{ kind: 'label', text: 'Nenhum bloco encontrado para "' + busca + '".' }];
      return achados.map(a => JSON.parse(JSON.stringify(toolboxPorTipo[a.type])));
    });
  }

  // ── inicialização ────────────────────────────────────────────────────────
  async function iniciar() {
    if (pronto || carregando) return;
    carregando = true;
    $('cf-status').textContent = 'Carregando editor…';
    try {
      if (!window.Blockly) {
        await carregarScript(BLOCKLY_CDN + 'blockly.min.js');
        await carregarScript(BLOCKLY_CDN + 'msg/pt-br.js').catch(() => { });
      }
      spec = await api('/spec');
      Blockly.defineBlocksWithJsonArray(spec.definitions);
      spec.categories.forEach(c => c.blocks.forEach(b => { toolboxPorTipo[b.type] = b; }));
      indice = spec.definitions.filter(d => toolboxPorTipo[d.type]).map(d => ({
        type: d.type, texto: ((d.message0 || '') + ' ' + (d.tooltip || '') + ' ' + d.type).toLowerCase().replace(/%\d+/g, ''),
      }));
      ws = Blockly.inject('cf-workspace', {
        toolbox: montarToolbox(spec.categories), renderer: 'zelos', theme: montarTema(spec.categories),
        grid: { spacing: 26, length: 2, colour: 'rgba(255,255,255,.08)', snap: true },
        zoom: { controls: true, wheel: true, startScale: 0.85, maxScale: 1.6, minScale: 0.3, scaleSpeed: 1.15 },
        move: { scrollbars: true, drag: true, wheel: false }, trashcan: true, sounds: false, media: BLOCKLY_CDN + 'media/',
      });
      registrarCallbacks(spec.categories);
      ws.addChangeListener(e => { if (!e.isUiEvent && !carregando_ws) marcarSujo(); });
      window.addEventListener('resize', () => Blockly.svgResize(ws));
      window.addEventListener('beforeunload', e => { if (sujo) { e.preventDefault(); e.returnValue = ''; } });
      document.addEventListener('keydown', e => {
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's' && $('tab-crystalflow').classList.contains('active')) { e.preventDefault(); salvar(); }
      });
      $('cf-total').textContent = spec.total_blocos;
      pronto = true;
      await atualizarLista();
      if (lista.length) await abrir(lista[0].name); else novoVazio();
    } catch (e) {
      $('cf-status').textContent = '❌ ' + e.message;
      toast(e.message, false);
    } finally { carregando = false; }
  }
  let carregando_ws = false;

  function marcarSujo() { sujo = true; $('cf-dirty').style.display = 'inline'; }
  function limparSujo() { sujo = false; $('cf-dirty').style.display = 'none'; }

  function carregarWorkspace(estado) {
    carregando_ws = true;
    try {
      ws.clear();
      if (estado && Object.keys(estado).length) Blockly.serialization.workspaces.load(estado, ws);
    } finally { carregando_ws = false; }
    ws.scrollCenter();
    limparSujo();
  }

  // ── projetos ─────────────────────────────────────────────────────────────
  async function atualizarLista() {
    const j = await api('/projects');
    lista = j.projetos || [];
    const sel = $('cf-select');
    sel.innerHTML = '';
    lista.forEach(p => {
      const o = document.createElement('option');
      o.value = p.name; o.textContent = (p.enabled ? '🟢 ' : '⚪ ') + p.name;
      sel.appendChild(o);
    });
    if (atual) sel.value = atual;
    $('cf-limite').textContent = `${lista.length}/${j.limite}`;
    atualizarEstado();
  }

  function atualizarEstado() {
    const p = lista.find(x => x.name === atual);
    const on = !!(p && p.enabled);
    $('cf-status').textContent = atual ? (p ? (on ? '🟢 Ligado — rodando no servidor' : '⚪ Desligado') : '📝 Novo (não salvo)') : 'Nenhum projeto aberto';
    const b = $('cf-btn-toggle');
    b.textContent = on ? '■ Desligar' : '▶ Ligar';
    b.disabled = !p;
    $('cf-btn-del').disabled = !p;
  }

  async function abrir(nome) {
    if (sujo && !confirm('Há alterações não salvas. Descartar?')) { $('cf-select').value = atual || ''; return; }
    try {
      const j = await api('/projects/' + encodeURIComponent(nome));
      atual = j.name;
      carregarWorkspace(j.workspace);
      $('cf-select').value = atual;
      atualizarEstado();
    } catch (e) { toast(e.message, false); }
  }

  function novoVazio() { atual = null; carregarWorkspace(null); atualizarEstado(); }

  async function novo() {
    if (sujo && !confirm('Há alterações não salvas. Descartar?')) return;
    const nome = (prompt('Nome do novo projeto:', 'meu-fluxo') || '').trim();
    if (!nome) return;
    atual = nome; carregarWorkspace(null); atualizarEstado(); marcarSujo();
    toast('Projeto criado. Monte os blocos e clique em Salvar.');
  }

  async function salvar() {
    if (!pronto) return;
    if (!atual) { const n = (prompt('Nome do projeto:', 'meu-fluxo') || '').trim(); if (!n) return; atual = n; }
    const btn = $('cf-btn-save'); btn.disabled = true;
    try {
      await post('/projects/' + encodeURIComponent(atual), { workspace: Blockly.serialization.workspaces.save(ws) });
      limparSujo(); await atualizarLista();
      toast('Projeto salvo! O bot recarrega em segundos.');
    } catch (e) { toast(e.message, false); }
    btn.disabled = false;
  }

  async function alternar() {
    const p = lista.find(x => x.name === atual);
    if (!p) return;
    if (sujo) await salvar();
    try {
      await post('/projects/' + encodeURIComponent(atual) + '/toggle', { enabled: !p.enabled });
      await atualizarLista();
      toast(p.enabled ? 'Fluxo desligado.' : 'Fluxo ligado!');
    } catch (e) { toast(e.message, false); }
  }

  async function apagar() {
    if (!atual || !confirm(`Apagar o projeto "${atual}"? Isso não pode ser desfeito.`)) return;
    try {
      await api('/projects/' + encodeURIComponent(atual), { method: 'DELETE' });
      atual = null; limparSujo(); await atualizarLista();
      if (lista.length) await abrir(lista[0].name); else novoVazio();
      toast('Projeto apagado.');
    } catch (e) { toast(e.message, false); }
  }

  function exportar() {
    const blob = new Blob([JSON.stringify(Blockly.serialization.workspaces.save(ws), null, 1)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob); a.download = (atual || 'crystal-flow') + '.cflow.json'; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  }

  function importar(file) {
    const rd = new FileReader();
    rd.onload = () => {
      try { carregarWorkspace(JSON.parse(rd.result)); marcarSujo(); toast('Importado — clique em Salvar para guardar.'); }
      catch (e) { toast('Arquivo inválido: ' + e.message, false); }
    };
    rd.readAsText(file);
  }

  function usarExemplo(nome) {
    if (!nome || !EXEMPLOS[nome]) return;
    if (ws.getAllBlocks().length && !confirm('Isso substitui os blocos atuais. Continuar?')) return;
    carregarWorkspace(EXEMPLOS[nome]());
    marcarSujo();
    toast('Exemplo carregado. Ajuste e salve!');
  }

  // ── console ──────────────────────────────────────────────────────────────
  async function console_() {
    try {
      const j = await api('/console');
      const box = $('cf-console');
      const perto = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
      box.innerHTML = '';
      (j.linhas || []).forEach(l => {
        const d = document.createElement('div');
        d.className = 'pt-line ' + (l.nivel || 'log');
        const hora = new Date(l.ts * 1000).toLocaleTimeString('pt-BR');
        d.textContent = `[${hora}]${l.fluxo ? ' [' + l.fluxo + ']' : ''} ${l.texto}`;
        box.appendChild(d);
      });
      if (!j.linhas || !j.linhas.length) box.textContent = 'Sem mensagens ainda. Ligue um fluxo e dispare um evento.';
      if (perto) box.scrollTop = box.scrollHeight;
    } catch (e) { /* silencioso */ }
  }

  async function limparConsole() {
    await fetch(API() + '/console', { method: 'DELETE' });
    console_();
  }

  // ── entrada pública ──────────────────────────────────────────────────────
  window.cfEnter = async function () {
    await iniciar();
    if (ws) setTimeout(() => Blockly.svgResize(ws), 50);
    console_();
    clearInterval(timerConsole);
    timerConsole = setInterval(() => {
      if ($('tab-crystalflow').classList.contains('active') && !document.hidden) console_();
    }, 4000);
  };

  document.addEventListener('DOMContentLoaded', () => {
    const el = (id, ev, fn) => { const x = $(id); if (x) x.addEventListener(ev, fn); };
    el('cf-select', 'change', e => abrir(e.target.value));
    el('cf-btn-new', 'click', novo);
    el('cf-btn-save', 'click', salvar);
    el('cf-btn-toggle', 'click', alternar);
    el('cf-btn-del', 'click', apagar);
    el('cf-btn-export', 'click', () => pronto && exportar());
    el('cf-btn-import', 'click', () => $('cf-file').click());
    el('cf-file', 'change', e => { if (e.target.files[0]) importar(e.target.files[0]); e.target.value = ''; });
    el('cf-btn-clear', 'click', limparConsole);
    el('cf-examples', 'change', e => { usarExemplo(e.target.value); e.target.value = ''; });
    el('cf-search', 'input', e => {
      busca = e.target.value;
      if (!ws) return;
      const tb = ws.getToolbox();
      tb.selectItemByPosition(0);
      tb.refreshSelection();
    });
    const ex = $('cf-examples');
    if (ex) Object.keys(EXEMPLOS).forEach(n => { const o = document.createElement('option'); o.value = n; o.textContent = n; ex.appendChild(o); });
    document.querySelectorAll('[data-tab="crystalflow"]').forEach(i => i.addEventListener('click', () => window.cfEnter()));
  });
})();
