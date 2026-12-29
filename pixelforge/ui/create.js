// Etapa Criar: pede o desenho a IA e entrega a imagem ao mesmo caminho de qualquer
// outra. Por isso tudo o que sai daqui abre, corrige e refaz como uma imagem solta na tela.

import { $, api, esc, icon, keep, toast } from './store.js';
import { thumb } from './view.js';

const KINDS = { personagem: 'Personagem, corpo inteiro', objeto: 'Bicho, objeto ou cenário', rosto: 'Rosto de personagem' };
// a frase que sai deles e montada no Python, em describe()
const FIELDS = { cabelo: ['Cabelo', 'ruivo, longo e solto'], roupa: ['Roupa', 'capa e botas'], segura: ['O que segura', 'uma lança'], material: ['Feito de', 'gelo'], cores: ['Cores principais', 'verde e marrom'] };
const HAS = { personagem: ['cabelo', 'roupa', 'segura', 'cores'], objeto: ['material', 'cores'], rosto: ['cabelo', 'roupa', 'cores'] };
const NAMES = { personagem: 'guerreira', objeto: 'espada', rosto: 'pirata' };
const OPTIONS = Object.entries(KINDS).map(([k, v]) => `<option value="${k}">${v}</option>`).join('');
const SAMPLES = [
  { kind: 'personagem', text: 'cavaleiro', roupa: 'armadura prateada e capa vermelha', segura: 'espada e escudo azul' },
  { kind: 'personagem', text: 'guerreira elfa', cabelo: 'ruivo e longo', roupa: 'armadura de couro', segura: 'um arco' },
  { kind: 'objeto', text: 'baú aberto cheio de ouro', material: 'madeira escura' },
  { kind: 'objeto', text: 'espada de fogo', cores: 'vermelho e dourado' },
];
const VIEWS = ['lado', 'costas'];
const NONE = Object.fromEntries(Object.keys(FIELDS).map((k) => [k, '']));
const M = { text: '', kind: 'personagem', cells: 64, count: 1, pal: '', ...NONE, ...JSON.parse(localStorage.make || '{}') };
const G = { missing: null, home: '', on: false, job: null };
const panel = $('#p-criar');
const cards = $('#cards');
let app;

panel.innerHTML = `
  <div class="group" id="nogen" hidden><h2>Falta instalar o gerador</h2>
    <p class="help">A IA roda no seu computador, de graça e sem mandar nada para a internet. Ela precisa de Windows, uma placa NVIDIA de 8 GB e 11 GB livres no disco.</p>
    <p class="help">No terminal, na pasta do PixelForge, rode:</p><p><code>python sprite.py baixar-ia</code></p>
    <p class="help">Vai para <code id="g-home"></code>.</p><button id="g-again">Já instalei, procurar de novo</button></div>
  <form class="group" id="make"><h2>Novo desenho</h2>
    <div class="field"><label for="m-kind">O que é</label><select id="m-kind">${OPTIONS}</select></div>
    <div class="field"><label for="m-text">O que desenhar</label>
      <textarea id="m-text" rows="2" maxlength="600" aria-describedby="h-text"></textarea>
      <p class="help" id="h-text">Só o nome costuma sair genérico. Preencha abaixo o que importa para você.</p></div>
    <div class="two" id="m-more"></div>
    <button type="button" class="small quiet" id="m-clear">Limpar estes campos</button>
    <div class="two"><div class="field"><label for="m-cells">Grade</label><select id="m-cells">${[32, 48, 64, 96, 128].map((n) => `<option value="${n}">${n} × ${n}</option>`).join('')}</select></div>
      <div class="field"><label for="m-count">Opções</label><select id="m-count"><option value="1">1 desenho</option><option value="2">2 desenhos</option><option value="4">4 desenhos</option></select></div></div>
    <div class="field"><label for="m-pal">Cores permitidas</label><select id="m-pal"></select></div>
    <p class="error" id="m-err" role="alert"></p>
    <button class="primary wide" id="m-go">Criar</button>
    <p class="help" id="m-wait" role="status"></p></form>
  <form class="group" id="turn"><h2>Virar ou mudar a pose</h2>
    <p class="help" id="t-who"></p>
    <div class="field" id="t-what"><label for="t-about">O que é este desenho</label><select id="t-kind" aria-label="Tipo deste desenho">${OPTIONS}</select>
      <input type="text" id="t-about" maxlength="600" placeholder="fada de vestido rosa com asas" aria-describedby="h-about">
      <p class="help" id="h-about">Sem isto, a IA pode perder partes, como as asas.</p></div>
    <div class="two"><button type="button" data-view="lado">De lado</button><button type="button" data-view="costas">De costas</button></div>
    <div class="field"><label for="t-pose">Outra pose</label><div class="row"><input type="text" id="t-pose" maxlength="200" placeholder="erguendo o escudo"><button>Fazer</button></div></div>
    <p class="help">Confira os detalhes: a IA às vezes esquece um acessório.</p></form>
  <div class="group" id="g-off"><p class="help">O gerador está ligado e ocupa a placa de vídeo. Parado, ele libera a memória em 10 minutos.</p><button>Desligar agora</button></div>`;

/** Primeira palavra que diz alguma coisa: o nome tambem e o do arquivo. */
const nameOf = (text) => text.toLowerCase().split(/[\s,.;]+/).find((w) => w && !/^(um|uma|o|a|os|as)$/.test(w)) || 'desenho';
const lock = (it) => (it?.text ? { pal: 'file', palfile: { name: `${it.name}.sprite`, text: it.text } } : {});

/** So os campos do tipo escolhido: os outros continuam guardados, mas nao vao no pedido. */
const details = () => Object.fromEntries(HAS[M.kind].map((k) => [k, M[k].trim()]).filter(([, v]) => v));
const save = () => { localStorage.make = JSON.stringify(M); $('#m-clear').hidden = !Object.keys(details()).length; };

/** Um pedido por vez, porque a placa so faz um; os prontos ja aparecem. */
async function draw({ family, key, text, kind, view = '', of, count = 1, ask, name, opts }) {
  if (G.job) return;
  const job = (G.job = { family, text, view, count, done: 0, since: Date.now(), cold: !G.on });
  const clock = setInterval(wait, 500);
  $('#m-err').textContent = '';
  app.render();
  let first = null;
  try {
    while (job.done < job.count) {
      const seed = crypto.getRandomValues(new Uint32Array(1))[0] >>> 1;
      const r = await api('draw', { text, kind, view, seed, ...ask });
      const it = app.blank(name);
      Object.assign(it, { src: r.image, gen: { family, key, text: r.text, kind, view, of, seed } });
      Object.assign(it.opts, { bg: 'pick', bgColor: r.bg, cols: r.cells, rows: r.cells, smooth: true, colors: r.colors, ...opts });
      app.put(it);
      Object.assign(job, { done: job.done + 1, since: Date.now(), cold: false });
      G.on = true;
      app.retrace(it);
      // so o primeiro: quem ja esta olhando uma opcao nao pode ser puxado para outra
      if (!first && app.S.tab === 'criar') app.select(it);
      first ||= it;
    }
  } catch (e) {
    $('#m-err').textContent = e.message;
    if (app.S.tab !== 'criar') toast(e.message, { bad: true });
    await look();
  } finally {
    clearInterval(clock);
    G.job = null;
    app.render();
  }
  if (first && app.S.tab !== 'criar') toast(`${first.name} ficou pronto`, { action: 'Ver', run: () => app.go('criar').then(() => app.select(first)) });
}

function turn(view) {
  const it = app.S.cur;
  const family = it.gen?.family || it.id;
  const of = it.gen?.of || it.name;  // virar o que ja foi virado nao vira heroi-lado-costas
  draw({
    family, key: it.gen?.key, text: it.gen?.text || it.about || '', kind: it.gen?.kind || it.kind || 'personagem', view, of, name: `${of}-${VIEWS.includes(view) ? view : 'pose'}`,
    ask: { sprite: it.sprite }, opts: lock(it),  // as mesmas cores, com os mesmos simbolos
  });
}

async function look(more = {}) {
  try {
    const r = await api('generator', more);
    Object.assign(G, { missing: r.missing, on: r.on, home: r.home });
  } catch (e) { $('#m-err').textContent = e.message; }
  create.render();
}

function wait() {
  const { job } = G;
  $('#m-wait').textContent = !job ? '' : `${job.cold ? 'Ligando o gerador. O primeiro desenho leva uns 40 segundos' : job.count > 1 ? `Desenhando ${Math.min(job.done + 1, job.count)} de ${job.count}` : 'Desenhando'}: ${Math.round((Date.now() - job.since) / 1000)} s`;
}

function gallery() {
  const { items, cur } = app.S;
  const groups = new Map();
  const add = (family, it) => (groups.get(family) || groups.set(family, []).get(family)).push(it);
  const roots = new Set(items.map((i) => i.gen?.family));
  for (const it of items) if (it.gen || roots.has(it.id)) add(it.gen?.family || it.id, it);
  const { job } = G;
  if (job) { const g = groups.get(job.family) || []; groups.delete(job.family); groups.set(job.family, g); }
  const left = job ? job.count - job.done : 0;
  const focus = document.activeElement?.closest?.('#cards button')?.dataset;
  cards.innerHTML = [...groups].reverse().map(([family, list]) => `<section><h2>${esc(list[0]?.gen?.text || list[0]?.name || job.text)}</h2><ul>
    ${list.map((it) => `<li class="card" aria-current="${it === cur}"><button class="face" data-id="${it.id}" aria-label="Escolher ${esc(it.name)}"><canvas aria-hidden="true"></canvas></button>
      <div class="row"><b title="${esc(it.name)}">${esc(it.name)}</b><button class="small" data-edit="${it.id}" ${it.sprite ? '' : 'disabled'}>Editar</button>
      <button class="icon small quiet" data-close="${it.id}" title="Fechar" aria-label="Fechar ${esc(it.name)}">${icon('x')}</button></div></li>`).join('')}
    ${job?.family === family ? '<li class="card soon"><div class="face"><span class="spin"></span></div></li>'.repeat(left) : ''}</ul></section>`).join('')
    || `<div class="hello"><h2>Descreva, e a IA desenha</h2><p>O resultado já abre como grade, para você corrigir pixel por pixel.</p>
      <div class="row">${G.missing?.length ? '' : SAMPLES.map((s, i) => `<button data-sample="${i}">${esc(s.text)}</button>`).join('')}</div></div>`;
  for (const c of cards.querySelectorAll('canvas')) {
    const it = items.find((i) => i.id === c.closest('[data-id]').dataset.id);
    if (it.sprite) thumb(c, app.bmpOf(it));
  }
  for (const [k, v] of Object.entries(focus || {})) cards.querySelector(`[data-${k}="${CSS.escape(v)}"]`)?.focus();
}

export const create = {
  start(tools) { app = tools; },
  enter() { if (!G.job) look(); },
  render() {
    if (app.S.tab !== 'criar') return;
    const { cur, items } = app.S;
    const gone = !!G.missing?.length;
    $('#nogen').hidden = !gone;
    $('#g-home').textContent = G.home;
    $('#make').hidden = gone;
    $('#turn').hidden = gone || !cur?.sprite;
    $('#g-off').hidden = !G.on || !!G.job;
    if ($('#m-more').dataset.kind !== M.kind) {  // refazer sempre perderia o cursor de quem digita enquanto a IA desenha
      $('#m-more').dataset.kind = M.kind;
      $('#m-more').innerHTML = HAS[M.kind].map((k) => `<div class="field"><label for="m-${k}">${FIELDS[k][0]}</label><input type="text" id="m-${k}" maxlength="160" placeholder="${FIELDS[k][1]}"></div>`).join('');
      $('#m-text').placeholder = NAMES[M.kind];
    }
    for (const k of ['text', 'kind', 'cells', 'count', ...HAS[M.kind]]) if ($(`#m-${k}`) !== document.activeElement) $(`#m-${k}`).value = M[k];
    if ($('#m-pal') !== document.activeElement) {
      if (!items.some((i) => i.id === M.pal)) M.pal = '';
      $('#m-pal').innerHTML = `<option value="">Qualquer cor</option>${items.filter((i) => i.sprite).map((i) => `<option value="${i.id}">As de ${esc(i.name)}</option>`).join('')}`;
      $('#m-pal').value = M.pal;
    }
    $('#t-what').hidden = !!cur?.gen?.text;  // so quem veio de um arquivo nao tem descricao
    $('#t-kind').value = cur?.kind || 'personagem';
    if ($('#t-about') !== document.activeElement) $('#t-about').value = cur?.about || '';
    $('#t-who').innerHTML = cur ? `A IA usa <b>${esc(cur.name)}</b> como modelo, do jeito que está agora, com as suas correções.` : '';
    const { job } = G;
    const more = job && job.count - job.done > 1;
    $('#m-go').textContent = !job ? 'Criar' : more ? 'Parar depois deste' : 'Desenhando';
    $('#m-go').disabled = !!job && !more;
    for (const b of $('#turn').querySelectorAll('button')) b.disabled = !!job;
    save();
    wait();
    gallery();
  },
};

panel.addEventListener('input', (e) => {
  const own = { 't-about': 'about', 't-kind': 'kind' }[e.target.id];
  if (own) { app.S.cur[own] = e.target.value; return keep(app.S.cur); }
  const key = e.target.id.replace('m-', '');
  if (!(key in M)) return;
  M[key] = key === 'cells' || key === 'count' ? +e.target.value : e.target.value;
  save();
  if (key === 'kind') create.render();
});
$('#m-text').addEventListener('keydown', (e) => { if (e.key === 'Enter' && e.ctrlKey) { e.preventDefault(); if (!G.job) $('#make').requestSubmit(); } });
panel.addEventListener('submit', (e) => {
  e.preventDefault();
  if (e.target.id === 'turn') {
    const pose = $('#t-pose').value.trim();
    return pose ? turn(pose) : $('#t-pose').focus();
  }
  if (G.job) { G.job.count = G.job.done + 1; return create.render(); }
  const text = M.text.trim().replace(/\s+/g, ' ');
  if (!text) { $('#m-err').textContent = 'Escreva o que desenhar.'; return $('#m-text').focus(); }
  const more = details();
  const key = JSON.stringify([text, M.kind, more]);  // o mesmo pedido de novo entra no mesmo grupo
  const again = app.S.items.find((i) => i.gen?.key === key);
  draw({ family: again?.gen.family || crypto.randomUUID(), key, text, kind: M.kind, count: M.count, name: nameOf(text), ask: { cells: M.cells, details: more }, opts: lock(app.S.items.find((i) => i.id === M.pal)) });
});
panel.addEventListener('click', (e) => {
  const b = e.target.closest('button');
  if (b?.dataset.view) turn(b.dataset.view);
  if (b?.id === 'm-clear') { for (const k of HAS[M.kind]) M[k] = $(`#m-${k}`).value = ''; save(); create.render(); $(`#m-${HAS[M.kind][0]}`).focus(); }
  if (b?.id === 'g-again') look();
  if (b?.closest('#g-off')) look({ off: true });
});
cards.addEventListener('click', async (e) => {
  const { id, edit, close, sample } = e.target.closest('button')?.dataset || {};
  const it = app.S.items.find((i) => i.id === (id || edit || close));
  if (sample) {
    Object.assign(M, NONE, SAMPLES[sample]);
    save();
    document.activeElement?.blur();  // o campo em foco nao e reescrito
    create.render();
    $('#m-text').focus();
  }
  if (close) return app.close(it);
  if (it) app.select(it);
  if (edit) app.go('editar');
});
cards.addEventListener('dblclick', (e) => { if (e.target.closest('[data-id]') && app.S.cur?.sprite) app.go('editar'); });
