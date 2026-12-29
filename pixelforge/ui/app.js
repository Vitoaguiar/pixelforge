import { $, $$, api, ask, debounce, esc, fail, icon, keep, loadAll, readAs, remove, sentence, setup, toast } from './store.js';
import { Pane, along, bitmap, drawOriginal, drawSprite, thumb } from './view.js';
import { anim } from './anim.js';
import { create } from './create.js';

const prefs = JSON.parse(localStorage.prefs || '{}');
const S = {
  items: [], cur: null, tab: 'imagem', tool: 'pencil', sym: null, mode: 'pixels',
  cam: { x: 8, y: 8, s: 20 }, hover: null, left: 'original', diff: false, symbols: false,
  lines: prefs.lines ?? true, bg: prefs.bg || 'check',
  out: { kind: 'sprite', scale: 8, outline: '', color: '#000000', anim: '', also: new Set(), folder: prefs.folder || '' },
};
const savePrefs = () => { localStorage.prefs = JSON.stringify({ lines: S.lines, bg: S.bg, folder: S.out.folder }); };
const sizeOf = (sp) => [sp.grid[0].length, sp.grid.length];
const colorsOf = (sp) => new Set(sp.palette.filter((p) => p.c !== 'none').map((p) => p.c)).size;
const bmpOf = (it) => (it.bmp ||= bitmap(it.sprite.grid, it.sprite.palette));

// ================================================================ desenhos abertos
function unique(name) {
  const base = name.trim() || 'sprite';
  const names = new Set(S.items.map((i) => i.name));
  let out = base;
  for (let n = 2; names.has(out); n++) out = `${base}-${n}`;
  return out;
}

function put(item) {
  Object.assign(item, { undo: [], redo: [] });
  S.items.push(item);
  return item;
}

const blank = (name) => ({
  id: crypto.randomUUID(), at: Date.now() + S.items.length / 1000, name: unique(name), src: null, sprite: null, edits: 0, info: null, pinned: null, error: '',
  opts: { bg: 'auto', bgColor: '#ffffff', colors: '', cols: '', rows: '', smooth: null, pal: '' },
});

async function openFiles(files) {
  if (!(await leaveText())) return;
  let first = null;
  const work = [];
  for (const f of files) {
    const stem = f.name.replace(/\.[^.]+$/, '');
    if (/\.sprite$/i.test(f.name)) {
      try {
        const it = await openText(await readAs(f, 'readAsText'), stem);  // um de cada vez, para o nome nao repetir
        first ||= it;
      } catch (e) { fail(new Error(`${f.name}: ${e.message}`)); }
    } else if (/\.(gpl|hex)$/i.test(f.name)) {
      if (S.cur?.src) await usePaletteFile(f); else toast('Abra uma imagem antes de escolher a paleta dela.', { bad: true });
    } else {
      const it = put({ ...blank(stem), src: await readAs(f, 'readAsDataURL') });
      first ||= it;
      work.push(retrace(it));
    }
  }
  if (first) select(first);
  await Promise.all(work.map((w) => w.catch(fail)));
  if (first && S.cur !== first && !S.cur) select(first);
  render();
}

async function openText(text, name) {
  const it = blank(name);
  take(it, await api('open', { text, name: it.name }));
  put(it);
  select(it);
  keep(it);
  return it;
}

function select(it) {
  S.cur = it;
  S.hover = null;
  S.sym = null;
  S.left = 'original';
  S.diff = false;
  S.out.also.clear();
  anim.reset();
  if (it && !it.src && S.tab === 'imagem') S.tab = 'editar';
  if (it) localStorage.last = it.id;
  if (it?.src && !it.img) {
    it.img = new Image();
    it.img.onload = paint;
    it.img.src = it.src;
  }
  rawFill();
  render();
  fit();
}

async function close(it) {
  const at = S.items.indexOf(it);
  S.items.splice(at, 1);
  await remove(it.id);
  if (S.cur === it) select(S.items[Math.min(at, S.items.length - 1)] || null); else render();
  toast(`${it.name} foi fechado`, { action: 'Desfazer', run: () => { S.items.splice(at, 0, it); keep(it); select(it); } });
}

// ================================================================ mudar o desenho
/** Guarda a resposta do servidor. */
function take(it, r) {
  Object.assign(it, { sprite: r.sprite, text: r.text, frames: r.frames, bmp: null });
  if (it.name) it.sprite.name = it.name;
}

/** Tudo o que o desfazer devolve: refazer a imagem muda a grade e os ajustes junto. */
const snap = (it, sprite = it.sprite) => structuredClone({ sprite, xs: it.xs, ys: it.ys, info: it.info, used: it.used, edits: it.edits });

function remember(it, before) {
  S.offer?.remove();  // o "Desfazer" de um aviso antigo desfaria outra coisa
  it.undo.push(snap(it, before));
  if (it.undo.length > 200) it.undo.shift();
  it.redo = [];
}

const later = new Map();
/** Um relogio por desenho: mudar outro logo em seguida nao pode cancelar este. */
function sync(it) {
  clearTimeout(later.get(it));
  later.set(it, setTimeout(() => { later.delete(it); check(it); }, 120));
}

async function check(it) {
  const sent = it.stamp;
  try {
    const r = await api('sync', { sprite: it.sprite });
    if (sent !== it.stamp) return;  // ja mudou de novo; a proxima resposta vale
    it.text = r.text;
    it.frames = r.frames;
    keep(it);
    if (it === S.cur) { rawFill(); anim.render(); preview(); }
  } catch (e) { fail(e); }
}

function touched(it) {
  it.stamp = (it.stamp || 0) + 1;
  it.bmp = null;
  sync(it);
  render();
}

/** Mudanca feita na tela: vale na hora, o servidor confere depois. */
function change(fn, before) {
  const it = S.cur;
  remember(it, before);
  fn(it.sprite);
  it.edits++;
  touched(it);
}

/** Mudanca que o servidor precisa aceitar antes. */
async function tryChange(action, data) {
  const it = S.cur;
  const stamp = it.stamp;
  const r = await api(action, data);
  if (it.stamp !== stamp) return r;
  remember(it);
  take(it, r);
  it.edits++;
  it.stamp = (it.stamp || 0) + 1;
  keep(it);
  rawFill();
  render();
  preview();
  return r;
}

function step(from, to) {
  const it = S.cur;
  if (textDirty()) return rawFill();  // primeiro desfaz o que foi digitado e nao aplicado
  if (!it?.[from]?.length) return;
  S.offer?.remove();
  it[to].push(snap(it));
  const [w, h] = sizeOf(it.sprite);
  Object.assign(it, it[from].pop());
  if (it.used) it.opts = structuredClone(it.used);
  it.sprite.name = it.name;
  it.error = '';
  touched(it);
  if (String(sizeOf(it.sprite)) !== String([w, h])) fit();
}

// ================================================================ imagem -> grade
async function retrace(it) {
  const o = structuredClone(it.opts);
  const turn = (it.turn = (it.turn || 0) + 1);
  it.busy = true;
  render();
  try {
    const r = await api('trace', {
      image: it.src, name: it.name, cols: o.cols, rows: o.rows, smooth: o.smooth ?? null, colors: o.colors,
      bg: { auto: 'auto', keep: '', pick: o.bgColor }[o.bg], palette: paletteOf(o.pal, it),
    });
    if (turn !== it.turn) return;
    const old = it.sprite && String(sizeOf(it.sprite));
    if (it.sprite) remember(it);
    take(it, r);
    if (r.smooth) { o.smooth = true; it.opts.smooth ??= true; }  // quem percebeu foi o programa
    Object.assign(it, { xs: r.xs, ys: r.ys, used: o, edits: 0, error: '', info: { cell: r.cell, ms: r.ms, warnings: r.warnings } });
    it.stamp = (it.stamp || 0) + 1;
    keep(it);
    if (it === S.cur) {
      rawFill();
      if (old !== String(sizeOf(it.sprite))) fit();
    }
  } catch (e) {
    if (turn === it.turn) {
      it.error = e.message;
      if (!it.sprite) fail(e);  // sem desenho a tela fica vazia, e o aviso do canto passa despercebido
    }
  } finally {
    if (turn === it.turn) { it.busy = false; render(); }
  }
}

function paletteOf(key, it) {
  if (!key) return null;
  if (key === 'file') return it.opts.palfile;
  const from = S.items.find((i) => i.id === key);
  return from?.text ? { name: 'paleta.sprite', text: from.text } : null;
}

async function usePaletteFile(f) {
  S.cur.opts.palfile = { name: f.name, text: await readAs(f, 'readAsText') };
  S.cur.opts.pal = 'file';
  render();
  retune(S.cur);
}

const retune = debounce(async (it) => {
  if (!S.items.includes(it)) return;
  if (it.edits > 0) {
    const n = it.edits;
    const ok = await ask('Refazer a partir da imagem?', `<p>Você fez ${n} ${n === 1 ? 'mudança' : 'mudanças'} à mão em <b>${esc(it.name)}</b>. Refazer com os novos ajustes apaga ${n === 1 ? 'essa mudança' : 'essas mudanças'}. Dá para voltar com Ctrl+Z.</p>`, 'Refazer');
    if (!ok) {
      it.opts = structuredClone(it.used || it.opts);
      document.activeElement?.blur();  // o campo em foco nao e reescrito, e ficaria com o valor recusado
      return render();
    }
  }
  retrace(it);
}, 350);

$('#p-imagem').innerHTML = `
  <div class="group" id="res"></div>
  <div class="group" id="tune">
    <h2>Ajustes</h2>
    <div class="field"><label for="o-bg">Fundo</label>
      <div class="row"><select id="o-bg" data-o="bg"><option value="auto">Tirar sozinho</option><option value="keep">Manter</option><option value="pick">Tirar esta cor</option></select>
      <input type="color" data-o="bgColor" aria-label="Cor do fundo"></div>
      <p class="help">O xadrez cinza mostra o que ficou transparente.</p></div>
    <div class="field"><label for="o-colors">Máximo de cores</label>
      <input type="number" id="o-colors" data-o="colors" min="1" max="49" placeholder="todas" aria-describedby="h-colors">
      <p class="help" id="h-colors">Vazio usa todas as cores que o desenho tem.</p></div>
    <div class="field"><span class="label">Tamanho da grade</span>
      <div class="two"><input type="number" data-o="cols" min="1" max="512" placeholder="colunas" aria-label="Colunas"><input type="number" data-o="rows" min="1" max="512" placeholder="linhas" aria-label="Linhas"></div>
      <label class="check"><input type="checkbox" data-o="smooth" aria-describedby="h-grid">Imagem lisa, sem blocos</label>
      <p class="help" id="h-grid"></p></div>
    <div class="field"><label for="o-pal">Cores permitidas</label>
      <select id="o-pal" data-o="pal"></select>
      <p class="help">Trava o desenho nas cores do seu jogo.</p></div>
  </div>`;

function renderImage(it) {
  $('#tune').hidden = !it.src;
  if (it.src) {
    const others = S.items.filter((i) => i !== it && i.sprite);
    $('#o-pal').innerHTML = `<option value="">As da própria imagem</option>${others.map((i) => `<option value="${i.id}">As de ${esc(i.name)}</option>`).join('')}
      ${it.opts.palfile ? `<option value="file">${esc(it.opts.palfile.name)}</option>` : ''}<option value="open">Abrir .gpl, .hex ou .sprite…</option>`;
    for (const el of $$('[data-o]', $('#tune'))) {
      if (el.type === 'checkbox') el.checked = !!it.opts[el.dataset.o];
      else if (el !== document.activeElement) el.value = it.opts[el.dataset.o] ?? '';
    }
    $('#h-grid').textContent = it.opts.smooth ? 'Para foto ou ilustração comum. Preencha só um lado para manter a proporção; vazio usa 64 no maior.'
      : 'Vazio mede os blocos na imagem. Preencha se a medida sair errada.';
    $('[data-o=bgColor]').hidden = it.opts.bg !== 'pick';
  }
  const sp = it.sprite;
  const facts = sp ? [['Grade', `${sizeOf(sp).join(' × ')}`], ['Cores', colorsOf(sp)],
    ...(it.info ? [[it.used?.smooth ? 'Bloco' : 'Bloco medido', `${(Math.abs(it.info.cell[0] - it.info.cell[1]) > 1 ? it.info.cell : [it.info.cell[0]]).join(' × ').replaceAll('.', ',')} px`], ['Tempo', `${(it.info.ms / 1000).toFixed(1).replace('.', ',')} s`]] : [])] : [];
  $('#res').innerHTML = `<h2>Resultado</h2>
    ${it.error ? `<div class="note">${icon('alert')}<p>${esc(it.error)}</p></div>` : ''}
    <dl class="facts num">${facts.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join('')}</dl>
    ${(it.info?.warnings || []).map((w) => `<div class="note">${icon('alert')}<p>${esc(sentence(w))}</p></div>`).join('')}
    ${it.src ? '' : '<p class="help">Este desenho não veio de uma imagem, então não há o que ajustar aqui.</p>'}`;
}

$('#tune').addEventListener('input', (e) => {
  const key = e.target.dataset.o;
  if (!key) return;
  if (key === 'pal' && e.target.value === 'open') { $('#palfile').click(); e.target.value = S.cur.opts.pal; return; }
  S.cur.opts[key] = e.target.type === 'checkbox' ? e.target.checked : e.target.value;
  if (key === 'bg') $('[data-o=bgColor]').hidden = e.target.value !== 'pick';
  if (e.target.checkValidity()) retune(S.cur);
});

// ================================================================ comparar
function changed(it) {
  const pin = it.pinned;
  if (!pin || !S.diff || String(sizeOf(pin.sprite)) !== String(sizeOf(it.sprite))) return null;
  const color = (sp) => { const m = new Map(sp.palette.map((p) => [p.s, p.c])); return (x, y) => m.get(sp.grid[y][x]); };
  const [a, b] = [color(pin.sprite), color(it.sprite)];
  // duas medianas do mesmo tom diferem em 1 ou 2 niveis, e isso nao e mudanca
  const near = (p, q) => p === q || (p !== 'none' && q !== 'none' && [1, 3, 5].every((i) => Math.abs(parseInt(p.slice(i, i + 2), 16) - parseInt(q.slice(i, i + 2), 16)) <= 6));
  const out = [];
  it.sprite.grid.forEach((row, y) => { for (let x = 0; x < row.length; x++) if (!near(a(x, y), b(x, y))) out.push([x, y]); });
  return out;
}

$('#pin').onclick = () => {
  const it = S.cur;
  it.pinned = { sprite: structuredClone(it.sprite), xs: it.xs, ys: it.ys };
  it.pinbmp = null;
  S.left = 'pinned';
  S.diff = true;
  keep(it);
  render();
  toast('Resultado fixado. Mude um ajuste para ver a diferença.');
};
$('#diff').onclick = () => { S.diff = !S.diff; render(); };

// ================================================================ editar
function renderEdit(it) {
  if (S.mode === 'text') {
    $('#p-editar').innerHTML = `<div class="group"><h2>Como ler o arquivo</h2><dl class="legend">
      <dt>@palette</dt><dd>Uma cor por linha: o símbolo e depois a cor. O que vem depois de <code>;</code> é comentário.</dd>
      <dt>@grid</dt><dd>Cada caractere é um pixel, e o ponto é vazio.</dd>
      <dt>@mirror</dt><dd>Só a metade esquerda está escrita. A direita é a cópia dela.</dd>
      <dt>@anim</dt><dd>Um quadro por linha: quanto dura e o que se move. <code>2 y0-8:0,1</code> dura 2 e desce 1 pixel das linhas 0 a 8.</dd></dl></div>`;
    return;
  }
  const sp = it.sprite;
  const count = {};
  for (const row of sp.grid) for (const c of row) count[c] = (count[c] || 0) + 1;
  const lum = (p) => (p.c === 'none' ? 999 : [0.21, 0.72, 0.07].reduce((t, k, i) => t + k * parseInt(p.c.slice(1 + i * 2, 3 + i * 2), 16), 0));
  const pal = [...sp.palette].sort((a, b) => lum(a) - lum(b));
  if (!sp.palette.some((p) => p.s === S.sym)) {
    S.sym = pal.filter((p) => p.c !== 'none').sort((a, b) => (count[b.s] || 0) - (count[a.s] || 0))[0]?.s || '.';
  }
  const focus = document.activeElement?.dataset?.k;
  $('#p-editar').innerHTML = `
    <div class="group"><div class="row"><h2>Cores</h2><button class="small" id="addcolor">${icon('plus')}Nova cor</button></div>
      <div class="colors">${pal.map((p) => {
    const on = p.s === S.sym;
    const n = count[p.s] || 0;
    const side = p.c === 'none' || on ? '<span></span>'
      : n ? `<button class="icon" data-merge="${esc(p.s)}" title="Juntar ${esc(p.s)} em ${esc(S.sym)}" aria-label="Trocar todos os pixels ${esc(p.s)} por ${esc(S.sym)}">${icon('merge')}</button>`
        : `<button class="icon" data-drop="${esc(p.s)}" title="Remover cor sem uso" aria-label="Remover cor sem uso ${esc(p.s)}">${icon('trash')}</button>`;
    return `<div class="color${on ? ' on' : ''}">
        ${p.c === 'none' ? '<span class="none"></span>' : `<input type="color" data-color="${esc(p.s)}" data-k="c${esc(p.s)}" value="${p.c.slice(0, 7)}" aria-label="Mudar a cor de ${esc(p.s)}">`}
        <button class="pick" data-sym="${esc(p.s)}" data-k="s${esc(p.s)}" aria-pressed="${on}" title="${esc(p.note || 'Pintar com esta cor')}"><b>${esc(p.s)}</b>${p.c === 'none' ? 'vazio' : p.c}</button>
        <span class="count num">${n}</span>${side}</div>`;
  }).join('')}</div>
      <p class="help">Clique no quadrado para mudar a cor em todos os pixels dela. ${icon('merge').replace('<svg', '<svg style="width:14px;height:14px;vertical-align:-2px"')} junta uma cor na que está escolhida.</p>
    </div>
    <div class="group"><h2>Atalhos</h2><p class="help">B lápis, E borracha, G balde, I conta-gotas.<br>Botão direito pega a cor do pixel.<br>Roda do mouse aproxima; espaço + arrastar move.<br>Com o desenho em foco, setas andam e Enter pinta.</p></div>`;
  if (focus) $(`[data-k="${CSS.escape(focus)}"]`)?.focus();
}

let tint = null;  // desenho antes de comecar a arrastar no seletor de cor
$('#p-editar').addEventListener('input', (e) => {
  const s = e.target.dataset.color;
  if (!s) return;
  tint ||= structuredClone(S.cur.sprite);
  S.cur.sprite.palette.find((p) => p.s === s).c = e.target.value;
  S.cur.bmp = null;
  paint();
});
$('#p-editar').addEventListener('change', (e) => {
  if (!e.target.dataset.color) return;
  const before = tint;
  tint = null;
  if (before) change(() => {}, before);
});
$('#p-editar').addEventListener('click', (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  const { sym, merge, drop } = b.dataset;
  if (sym) { S.sym = sym; if (S.tool === 'eraser' || S.tool === 'pick') S.tool = 'pencil'; render(); }
  if (merge) {
    change((sp) => {
      sp.grid = sp.grid.map((r) => r.replaceAll(merge, () => S.sym));
      sp.palette = sp.palette.filter((p) => p.s !== merge);
    });
  }
  if (drop) change((sp) => { sp.palette = sp.palette.filter((p) => p.s !== drop); });
  if (b.id === 'addcolor') {
    const s = [...setup.ramp].find((c) => !S.cur.sprite.palette.some((p) => p.s === c));
    if (!s) return toast('Não há mais símbolos livres para uma cor nova.', { bad: true });
    S.sym = s;
    change((sp) => sp.palette.push({ s, c: '#ffffff', note: '' }));
    $(`[data-color="${CSS.escape(s)}"]`)?.focus();
  }
});

$('#mirror').onclick = async () => {
  const it = S.cur;
  try {
    const r = await tryChange('mirror', { sprite: it.sprite, off: it.sprite.mirror });
    if (r.changed) S.offer = toast(`${r.changed} pixels da direita mudaram para ficar iguais à esquerda`, { action: 'Desfazer', run: () => step('undo', 'redo') });
  } catch (e) { fail(e); }
};

function plot(sp, x, y, ch) {
  const w = sp.grid[0].length;
  const set = (i) => { sp.grid[y] = sp.grid[y].slice(0, i) + ch + sp.grid[y].slice(i + 1); };
  if (y < 0 || y >= sp.grid.length || x < 0 || x >= w) return false;
  if (sp.grid[y][x] === ch && (!sp.mirror || sp.grid[y][w - 1 - x] === ch)) return false;
  set(x);
  if (sp.mirror) set(w - 1 - x);
  return true;
}

function flood(sp, x, y, ch) {
  const from = sp.grid[y][x];
  if (from === ch) return;
  const stack = [[x, y]];
  while (stack.length) {
    const [i, j] = stack.pop();
    if (sp.grid[j]?.[i] !== from) continue;
    plot(sp, i, j, ch);
    stack.push([i + 1, j], [i - 1, j], [i, j + 1], [i, j - 1]);
  }
}

const ink = () => (S.tool === 'eraser' ? '.' : S.sym);
function grab(cell) {
  const ch = S.cur.sprite.grid[cell[1]]?.[cell[0]];
  if (ch) { S.sym = ch; S.tool = 'pencil'; render(); }
}

// texto cru
function rawFill() {
  $('#raw').value = S.cur?.text || '';
  $('#rawerr').textContent = '';
}
const textDirty = () => S.tab === 'editar' && S.mode === 'text' && $('#raw').value !== (S.cur?.text || '');
/** Antes de trocar de tela ou de desenho: o que foi digitado nao pode sumir. */
const leaveText = async () => !textDirty() || rawApply();
async function rawApply() {
  if ($('#raw').value === S.cur.text) return true;
  try {
    const [w, h] = sizeOf(S.cur.sprite);
    const r = await tryChange('open', { text: $('#raw').value });
    if (String([w, h]) !== String(r.size)) fit();
    const named = /^@name\s+(.+)$/m.exec($('#raw').value)?.[1].trim();
    if (named && named !== S.cur.name) { S.cur.name = ''; S.cur.name = S.cur.sprite.name = unique(named); touched(S.cur); }
    toast('Texto aplicado');
    return true;
  } catch (e) { $('#rawerr').textContent = e.message; return false; }
}
$('#apply').onclick = rawApply;
$('#raw').addEventListener('keydown', (e) => { if (e.key === 'Enter' && e.ctrlKey) rawApply(); });

// ================================================================ palco
const marksNow = { list: null };
function leftCam(it) {
  const [w, h] = sizeOf(it.sprite), [pw, ph] = sizeOf(it.pinned.sprite);
  return { x: (S.cam.x * pw) / w, y: (S.cam.y * ph) / h, s: (S.cam.s * w) / pw };
}
const base = () => ({ bg: S.bg, lines: S.lines, hover: S.hover });

const A = new Pane($('#a'), (ctx, w, h) => {
  const it = S.cur;
  if (!it?.sprite) return;
  if (S.tab === 'animar') return drawSprite(ctx, w, h, bmpOf(it), S.cam, { ...base(), ruler: true, region: anim.region });
  if (S.left === 'pinned' && it.pinned) {
    it.pinbmp ||= bitmap(it.pinned.sprite.grid, it.pinned.sprite.palette);
    const same = String(sizeOf(it.pinned.sprite)) === String(sizeOf(it.sprite));
    return drawSprite(ctx, w, h, it.pinbmp, leftCam(it), { ...base(), hover: same && S.hover, marks: marksNow.list });
  }
  if (it.img?.complete && it.img.width && it.xs) drawOriginal(ctx, w, h, it.img, it.xs, it.ys, S.cam, base());
});
const B = new Pane($('#b'), (ctx, w, h) => {
  const it = S.cur;
  if (!it?.sprite) return;
  if (S.tab === 'animar') return drawSprite(ctx, w, h, anim.bmp(it) || bmpOf(it), S.cam, { ...base(), hover: null });
  drawSprite(ctx, w, h, bmpOf(it), S.cam, {
    ...base(), marks: S.tab === 'imagem' && marksNow.list, symbols: S.tab === 'editar' && S.symbols && it.sprite.grid,
    axis: S.tab === 'editar' && it.sprite.mirror, ruler: S.tab === 'editar',
  });
});

let queued = false;
export function paint() {
  if (queued) return;
  queued = true;
  requestAnimationFrame(() => {
    queued = false;
    A.paint();
    B.paint();
    $('#zoom').textContent = `${Math.round(S.cam.s * 100) / 100 >= 10 ? Math.round(S.cam.s) : S.cam.s.toFixed(1).replace('.', ',')}×`;
    where();
  });
}

function where() {
  const it = S.cur;
  const [x, y] = S.hover || [];
  const ch = it?.sprite?.grid[y]?.[x];
  const p = ch && it.sprite.palette.find((q) => q.s === ch);
  $('#where').innerHTML = p ? `x ${x}, y ${y} &nbsp; <code>${esc(ch)}</code> &nbsp; ${p.c === 'none' ? 'vazio' : p.c}` : '&nbsp;';
}

function fit() {
  // enquadra o desenho, nao a grade: imagem de IA tem muita margem vazia
  requestAnimationFrame(() => {
    const it = S.cur;
    if (!it?.sprite) return;
    const [w, h] = B.size;
    if (!w) return;
    const g = it.sprite.grid;
    let [x0, y0, x1, y1] = [Infinity, Infinity, -1, -1];
    g.forEach((r, y) => { for (let x = 0; x < r.length; x++) if (r[x] !== '.') { x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = y; } });
    if (x1 < 0 || S.tab !== 'imagem') [x0, y0, x1, y1] = [0, 0, g[0].length - 1, g.length - 1];
    const edge = S.tab === 'imagem' ? 24 : 34;
    S.cam = { x: (x0 + x1 + 1) / 2, y: (y0 + y1 + 1) / 2, s: Math.max(0.5, Math.min(64, (w - edge * 2) / (x1 - x0 + 1), (h - (S.tab === 'imagem' ? 84 : edge * 2 + 10)) / (y1 - y0 + 1))) };
    paint();
  });
}

function zoom(k, at) {
  const c = S.cam;
  const s = Math.max(0.5, Math.min(96, c.s * k));
  const [x, y] = at || [c.x, c.y];
  S.cam = { x: x + ((c.x - x) * c.s) / s, y: y + ((c.y - y) * c.s) / s, s };
  paint();
}

/** Celula debaixo do ponteiro; no lado original, segue as linhas tortas. */
function cellAt(pane, ev) {
  const it = S.cur;
  let [x, y] = pane.at(ev, S.cam);
  if (pane === A && S.tab === 'imagem' && S.left === 'original' && it.img && it.xs) {
    const r = A.el.getBoundingClientRect();
    const k = (S.cam.s * (it.xs.length - 1)) / it.img.width;
    const find = (cuts, p) => cuts.findLastIndex((c) => c <= p);
    x = find(it.xs, (ev.clientX - r.left - r.width / 2) / k + along(it.xs, S.cam.x));
    y = find(it.ys, (ev.clientY - r.top - r.height / 2) / k + along(it.ys, S.cam.y));
  }
  const cell = [Math.floor(x), Math.floor(y)];
  return { cell, inside: it.sprite.grid[cell[1]]?.[cell[0]] !== undefined };
}

let space = false;
for (const pane of [A, B]) {
  const el = pane.el;
  let drag = null;
  el.addEventListener('wheel', (e) => { if (!S.cur?.sprite) return; e.preventDefault(); zoom(e.deltaY < 0 ? 1.18 : 1 / 1.18, pane.at(e, S.cam)); }, { passive: false });
  el.addEventListener('contextmenu', (e) => e.preventDefault());
  el.addEventListener('pointerdown', (e) => {
    if (!S.cur?.sprite) return;
    el.focus({ preventScroll: true });
    el.setPointerCapture(e.pointerId);
    const { cell, inside } = cellAt(pane, e);
    const paints = S.tab === 'editar' && pane === B;
    const marks = S.tab === 'animar' && pane === A;
    if (e.button === 1 || space || (!paints && !marks)) {
      drag = { pan: [e.clientX, e.clientY], cam: { ...S.cam } };
      el.classList.add('grab');
      return;
    }
    if (marks) { if (inside) { drag = { from: cell }; anim.mark(cell, cell); } return; }
    if (e.button === 2 || S.tool === 'pick') return grab(cell);
    if (S.tool === 'fill') {
      if (inside && S.cur.sprite.grid[cell[1]][cell[0]] !== S.sym) change((sp) => flood(sp, ...cell, S.sym));
      return;
    }
    drag = { before: structuredClone(S.cur.sprite), last: cell, dirty: false };
    drag.dirty = plot(S.cur.sprite, ...cell, ink());
    S.cur.bmp = null;
    paint();
  });
  el.addEventListener('pointermove', (e) => {
    if (!S.cur?.sprite) return;
    const { cell, inside } = cellAt(pane, e);
    S.hover = inside ? cell : null;
    if (drag?.pan) {
      S.cam = { ...drag.cam, x: drag.cam.x - (e.clientX - drag.pan[0]) / S.cam.s, y: drag.cam.y - (e.clientY - drag.pan[1]) / S.cam.s };
    } else if (drag?.from) {
      const [w, h] = sizeOf(S.cur.sprite);
      anim.mark(drag.from, [Math.max(0, Math.min(w - 1, cell[0])), Math.max(0, Math.min(h - 1, cell[1]))]);
    } else if (drag) {
      // o ponteiro pula celulas quando anda rapido: liga os pontos
      const [x0, y0] = drag.last;
      const n = Math.max(Math.abs(cell[0] - x0), Math.abs(cell[1] - y0));
      for (let i = 1; i <= n; i++) {
        if (plot(S.cur.sprite, Math.round(x0 + ((cell[0] - x0) * i) / n), Math.round(y0 + ((cell[1] - y0) * i) / n), ink())) drag.dirty = true;
      }
      drag.last = cell;
      S.cur.bmp = null;
    }
    paint();
  });
  const end = () => {
    if (drag?.dirty) change(() => {}, drag.before);
    drag = null;
    el.classList.remove('grab');
  };
  el.addEventListener('pointerup', end);
  el.addEventListener('pointercancel', end);
  el.addEventListener('pointerleave', () => { S.hover = null; paint(); });
  el.addEventListener('keydown', (e) => {
    const d = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
    if (!S.cur?.sprite) return;
    const [w, h] = sizeOf(S.cur.sprite);
    if (d) {
      e.preventDefault();
      const [x, y] = S.hover || [Math.floor(w / 2), Math.floor(h / 2)];
      S.hover = [Math.max(0, Math.min(w - 1, x + d[0])), Math.max(0, Math.min(h - 1, y + d[1]))];
      paint();
    } else if (e.key === 'Enter' && S.tab === 'editar' && pane === B && S.hover) {
      const at = [...S.hover];
      if (S.tool === 'pick') grab(at);
      else change((sp) => (S.tool === 'fill' ? flood(sp, ...at, S.sym) : plot(sp, ...at, ink())));
    }
  });
}

// ================================================================ exportar
const KINDS = {
  sprite: ['Arquivo .sprite', 'Texto para editar à mão e guardar no git.'],
  png: ['Imagem PNG', 'O desenho parado, sem fundo.'],
  gif: ['GIF animado', 'Para mostrar a animação a alguém.'],
  sheet: ['Folha para o Godot', 'PNG com todos os quadros, mais .json e .tres prontos para o AnimatedSprite2D.'],
};

function renderExport(it) {
  const o = S.out;
  const anims = it.sprite.anims;
  if (o.kind === 'gif' && !anims.length) o.kind = 'sprite';
  if (!anims.some((a) => a.name === o.anim)) o.anim = anims[0]?.name || '';
  const others = S.items.filter((i) => i !== it && i.sprite);
  const focus = document.activeElement?.dataset?.k;
  $('#p-exportar').innerHTML = `
    <div class="group"><h2>O que gravar</h2><div class="kinds" role="radiogroup" aria-label="O que gravar">
      ${Object.entries(KINDS).map(([k, [t, d]]) => {
    const off = k === 'gif' && !anims.length;
    return `<label class="kind"><input type="radio" name="kind" data-k="k${k}" value="${k}" ${o.kind === k ? 'checked' : ''} ${off ? 'disabled' : ''}><span><b>${t}</b><small>${off ? 'Crie uma animação na etapa Animar primeiro.' : d}</small></span></label>`;
  }).join('')}</div></div>
    ${o.kind === 'sprite' ? '' : `<div class="group"><h2>Opções</h2>
      ${o.kind === 'gif' ? `<div class="field"><label for="e-anim">Animação</label><select id="e-anim" data-e="anim" data-k="anim">${anims.map((a) => `<option ${a.name === o.anim ? 'selected' : ''}>${esc(a.name)}</option>`).join('')}</select></div>` : ''}
      ${o.kind === 'sheet' ? '' : `<div class="field"><label for="e-scale">Tamanho de cada pixel</label><input type="number" id="e-scale" data-e="scale" data-k="scale" min="1" max="64" value="${o.scale}"><p class="help">1 é o tamanho real, para usar no jogo.</p></div>`}
      <div class="row"><label class="check push"><input type="checkbox" data-e="outline" data-k="outline" ${o.outline ? 'checked' : ''}>Contorno em volta</label>${o.outline ? `<input type="color" data-e="color" data-k="color" value="${o.color}" aria-label="Cor do contorno">` : ''}</div>
      ${o.kind === 'sheet' && others.length ? `<div class="field"><span class="label">Juntar na mesma folha</span>${others.map((i) => `<label class="check"><input type="checkbox" data-also="${i.id}" data-k="${i.id}" ${o.also.has(i.id) ? 'checked' : ''}>${esc(i.name)}</label>`).join('')}</div>` : ''}
    </div>`}
    <div class="group"><h2>Onde</h2>
      <div class="field"><label for="e-name">Nome do arquivo</label><input type="text" id="e-name" data-e="name" data-k="name" value="${esc(it.name)}" spellcheck="false"></div>
      <div class="field"><label for="e-folder">Pasta</label><input type="text" id="e-folder" data-e="folder" data-k="folder" value="${esc(o.folder)}" placeholder="C:\\meu_jogo\\arte" spellcheck="false">
        <button id="folder">${icon('folder')}Escolher pasta</button></div>
      <p class="error" id="outerr" role="alert"></p>
      <button class="primary wide" id="save" ${o.folder ? '' : 'disabled'}>Gravar na pasta</button>
      <button class="wide" id="down">Baixar pelo navegador</button>
      <div id="done"></div>
    </div>`;
  if (focus) $(`#p-exportar [data-k="${CSS.escape(focus)}"]`)?.focus();
}

const order = (more) => ({
  kind: S.out.kind, name: S.cur.name, scale: S.out.scale, outline: S.out.outline && S.out.color, anim: S.out.anim,
  sprites: [S.cur, ...(S.out.kind === 'sheet' ? S.items.filter((i) => S.out.also.has(i.id)) : [])].map((i) => i.sprite), ...more,
});

const preview = debounce(async () => {
  if (S.tab !== 'exportar' || !S.cur?.sprite) return;
  const box = $('#preview');
  if (S.out.kind === 'sprite') { box.className = 'preview'; box.innerHTML = `<pre>${esc(S.cur.text)}</pre>`; return; }
  try {
    const r = await api('export', order());
    if (S.tab !== 'exportar') return;
    const im = new Image();
    im.src = `data:image/${S.out.kind === 'gif' ? 'gif' : 'png'};base64,${r.preview}`;
    await im.decode();
    const k = Math.max(1, Math.floor(Math.min((box.clientWidth - 48) / im.width, (box.clientHeight - 48) / im.height, 12)));
    im.width = im.naturalWidth * k;
    im.alt = `Prévia de ${r.file}`;
    box.className = 'preview squares';
    box.replaceChildren(im);
    $('#outerr').textContent = '';
  } catch (e) { box.replaceChildren(); $('#outerr').textContent = e.message; }
}, 150);

$('#p-exportar').addEventListener('input', (e) => {
  const o = S.out;
  const el = e.target;
  if (el.name === 'kind') { o.kind = el.value; renderExport(S.cur); }
  if (el.dataset.also) o.also[el.checked ? 'add' : 'delete'](el.dataset.also);
  const k = el.dataset.e;
  if (k === 'scale') { if (el.checkValidity() && el.value) o.scale = +el.value; }
  if (k === 'anim' || k === 'color') o[k] = el.value;
  if (k === 'outline') { o.outline = el.checked; renderExport(S.cur); }
  if (k === 'folder') { o.folder = el.value.trim().replace(/^"|"$/g, ''); $('#save').disabled = !o.folder; savePrefs(); return; }
  if (k === 'name') return;
  preview();
});
$('#p-exportar').addEventListener('change', (e) => {
  if (e.target.dataset.e !== 'name') return;
  const it = S.cur;
  const want = e.target.value.trim();
  if (!want || want === it.name) { e.target.value = it.name; return; }
  it.name = '';  // o proprio nome antigo nao conta como repetido
  it.name = it.sprite.name = unique(want);
  touched(it);
});
$('#p-exportar').addEventListener('click', async (e) => {
  const id = e.target.closest('button')?.id;
  const o = S.out;
  try {
    if (id === 'folder') {
      const b = $('#folder');
      b.disabled = true;
      b.textContent = 'Escolha na janela que abriu';
      const r = await api('folder', { start: o.folder }).finally(() => renderExport(S.cur));
      if (r.folder) { o.folder = r.folder; savePrefs(); renderExport(S.cur); }
    }
    if (id === 'down') {
      const r = await api('export', order());
      const a = document.createElement('a');
      a.href = URL.createObjectURL(new Blob([Uint8Array.from(atob(r.data), (c) => c.charCodeAt(0))]));
      a.download = r.file;
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
      toast(`${r.file} foi baixado`);
    }
    if (id === 'save') {
      let r = await api('export', order({ folder: o.folder }));
      if (r.exists) {
        const ok = await ask('Gravar por cima?', `<p>Já ${r.exists.length > 1 ? 'existem' : 'existe'} <b>${r.exists.map(esc).join(', ')}</b> em ${esc(r.folder)}. O que está lá será perdido.</p>`, 'Gravar por cima');
        if (!ok) return;
        r = await api('export', order({ folder: o.folder, force: true }));
      }
      $('#outerr').textContent = '';
      $('#done').innerHTML = `<div class="note ok">${icon('check')}<p>Gravado em ${esc(o.folder)}: <b>${r.saved.map((p) => esc(p.split(/[\\/]/).pop())).join(', ')}</b>.${o.kind === 'sheet' ? ' No Godot, arraste o .tres para Sprite Frames de um AnimatedSprite2D.' : ''}</p></div>`;
    }
  } catch (err) { $('#outerr').textContent = err.message; }
});

// ================================================================ tela inteira
function renderList() {
  const focus = document.activeElement?.closest?.('#list button')?.dataset.id;
  $('#list').innerHTML = S.items.map((it) => `<li><button class="item" data-id="${it.id}" aria-current="${it === S.cur}">
      <canvas aria-hidden="true"></canvas><span><b title="${esc(it.name)}">${esc(it.name)}</b><small class="num">${it.busy ? 'medindo…' : it.sprite ? `${sizeOf(it.sprite).join('×')}, ${colorsOf(it.sprite)} cores` : 'não deu certo'}</small></span></button>
    <button class="icon small quiet close" data-close="${it.id}" title="Fechar" aria-label="Fechar ${esc(it.name)}">${icon('x')}</button></li>`).join('');
  $$('#list canvas').forEach((c, i) => { if (S.items[i].sprite) thumb(c, bmpOf(S.items[i])); });
  if (focus) $(`#list [data-id="${focus}"]`)?.focus();
}

export function render() {
  const it = S.cur;
  const ready = !!it?.sprite;
  document.body.dataset.tab = S.tab;
  document.body.dataset.mode = S.mode;
  const making = S.tab === 'criar';  // e a unica etapa que nao precisa de um desenho aberto
  document.body.classList.toggle('nothing', !it && !making);
  $('#empty').hidden = !!it || making;
  for (const el of $$('[data-show]')) el.hidden = !ready && !making && !(S.tab === 'imagem' && it && el.id === 'p-imagem') ? true : !el.dataset.show.split(' ').includes(S.tab);
  for (const b of $$('[data-go]')) {
    const on = b.dataset.go === S.tab;
    b.setAttribute('aria-selected', on);
    b.tabIndex = on ? 0 : -1;
    b.disabled = !ready && !['criar', 'imagem'].includes(b.dataset.go);
  }
  $('#bar').hidden = !ready || making || S.tab === 'exportar';
  $('#undo').disabled = !it?.undo?.length;
  $('#redo').disabled = !it?.redo?.length;
  renderList();

  const text = S.tab === 'editar' && S.mode === 'text';
  $('#panes').hidden = !it || text || making || S.tab === 'exportar';
  $('#cards').hidden = !making;
  $('#textpane').hidden = !ready || !text;
  $('#preview').hidden = !ready || S.tab !== 'exportar';
  $('.status').hidden = !ready || text || making || S.tab === 'exportar';
  $('#work').hidden = !it?.busy;
  create.render();
  if (!it) return paint();
  if (S.tab === 'imagem') renderImage(it);
  if (!ready) return paint();

  const pressed = (el, on) => el.setAttribute('aria-pressed', !!on);
  const pinned = S.tab === 'imagem' && S.left === 'pinned' && it.pinned;
  $('#fa').hidden = S.tab === 'editar' || (S.tab === 'imagem' && !it.src && !it.pinned);
  marksNow.list = S.tab === 'imagem' ? changed(it) : null;
  const same = it.pinned && String(sizeOf(it.pinned.sprite)) === String(sizeOf(it.sprite));
  $('#ca').textContent = S.tab === 'animar' ? 'Desenho: arraste para marcar uma parte' : pinned ? `Fixado, ${sizeOf(it.pinned.sprite).join(' × ')}` : 'Original';
  $('#cb').innerHTML = S.tab === 'animar' ? 'Animação' : S.tab === 'editar' ? esc(it.name)
    : `Agora, ${sizeOf(it.sprite).join(' × ')}${marksNow.list ? ` <em>${marksNow.list.length} pixels mudaram</em>` : S.diff && it.pinned && !same ? ' <em>grade de outro tamanho</em>' : ''}`;
  for (const b of $$('[data-left]')) { pressed(b, b.dataset.left === S.left); b.disabled = b.dataset.left === 'pinned' ? !it.pinned : !it.src; }
  for (const b of $$('[data-tool]')) pressed(b, b.dataset.tool === S.tool);
  for (const b of $$('[data-mode]')) pressed(b, b.dataset.mode === S.mode);
  for (const b of $$('[data-bg]')) pressed(b, b.dataset.bg === S.bg);
  pressed($('#diff'), S.diff);
  $('#diff').disabled = !it.pinned;
  pressed($('#mirror'), it.sprite.mirror);
  pressed($('#symbols'), S.symbols);
  pressed($('#grid'), S.lines);
  if (S.tab === 'editar') renderEdit(it);
  if (S.tab === 'exportar') renderExport(it);
  anim.render();
  paint();
}

async function go(tab) {
  if (!(await leaveText())) return;
  S.tab = tab;
  if (tab === 'criar') create.enter();
  render();
  fit();
  preview();
}

$('.tabs').addEventListener('click', (e) => { const t = e.target.closest('[data-go]'); if (t) go(t.dataset.go); });
$('.tabs').addEventListener('keydown', (e) => {
  const d = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
  if (!d) return;
  const all = $$('[data-go]').filter((b) => !b.disabled);
  const to = all[(all.findIndex((b) => b.dataset.go === S.tab) + d + all.length) % all.length];
  go(to.dataset.go).then(() => to.focus());
});
$('#list').addEventListener('click', async (e) => {
  const b = e.target.closest('button');
  const it = b && S.items.find((i) => i.id === (b.dataset.id || b.dataset.close));
  if (it && (it === S.cur && b.dataset.close || await leaveText())) (b.dataset.close ? close : select)(it);
});
$('#bar').addEventListener('click', async (e) => {
  const d = e.target.closest('button')?.dataset;
  if (!d) return;
  if (d.left) S.left = d.left;
  else if (d.tool) S.tool = d.tool;
  else if (d.mode === 'pixels' && S.mode === 'text') { if (!(await leaveText())) return; S.mode = 'pixels'; fit(); }
  else if (d.mode) S.mode = d.mode;
  else return;
  render();
});
$('#symbols').onclick = () => { S.symbols = !S.symbols; if (S.symbols && S.cam.s < 14) zoom(14 / S.cam.s); render(); };
$('#grid').onclick = () => { S.lines = !S.lines; savePrefs(); render(); };
$('.swatches').addEventListener('click', (e) => { const b = e.target.dataset.bg; if (b) { S.bg = b; savePrefs(); render(); } });
$('#in').onclick = () => zoom(1.25);
$('#out').onclick = () => zoom(0.8);
$('#fit').onclick = fit;
$('#undo').onclick = () => step('undo', 'redo');
$('#redo').onclick = () => step('redo', 'undo');
$('#make2').onclick = () => go('criar');
$('#open').onclick = $('#open2').onclick = () => $('#file').click();
$('#file').onchange = (e) => { openFiles([...e.target.files]).catch(fail); e.target.value = ''; };
$('#palfile').onchange = (e) => { if (e.target.files[0]) usePaletteFile(e.target.files[0]).catch(fail); e.target.value = ''; };

$('#new').onclick = async () => {
  if (!(await leaveText())) return;
  const f = await ask('Grade em branco', `
    <div class="field"><label for="n-name">Nome</label><input type="text" id="n-name" name="name" value="${esc(unique('novo'))}" required></div>
    <div class="two"><div class="field"><label for="n-w">Largura</label><input type="number" id="n-w" name="width" min="1" max="256" value="16" required></div>
    <div class="field"><label for="n-h">Altura</label><input type="number" id="n-h" name="height" min="1" max="256" value="16" required></div></div>`, 'Criar');
  if (!f) return;
  try {
    const it = { ...blank(f.name) };
    take(it, await api('new', f));
    put(it);
    S.tab = 'editar';
    select(it);
    keep(it);
  } catch (e) { fail(e); }
};

$('#sample').onclick = async () => {
  try {
    const [img, txt] = await Promise.all([fetch('/exemplo.png'), fetch('/exemplo.sprite')]);
    if (!img.ok) throw new Error('A pasta exemplos não está junto do programa.');
    await openText(await txt.text(), 'slime animado');
    await openFiles([new File([await img.blob()], 'slime de IA.png', { type: 'image/png' })]);
    S.tab = 'imagem';
    render();
    fit();
  } catch (e) { fail(e); }
};

// soltar e colar em qualquer lugar da janela
let over = 0;
addEventListener('dragenter', (e) => { if (e.dataTransfer?.types.includes('Files')) { over++; $('#drop').hidden = false; } });
addEventListener('dragleave', () => { if (over && !--over) $('#drop').hidden = true; });
addEventListener('dragover', (e) => e.preventDefault());
addEventListener('drop', (e) => { e.preventDefault(); over = 0; $('#drop').hidden = true; if (e.dataTransfer.files.length) openFiles([...e.dataTransfer.files]).catch(fail); });
addEventListener('paste', (e) => {
  const files = [...(e.clipboardData?.files || [])];
  if (!files.length || e.target.matches('input, textarea')) return;
  openFiles(files.map((f) => new File([f], f.name === 'image.png' ? 'colada.png' : f.name, { type: f.type }))).catch(fail);
});

const typing = (e) => e.target.matches('textarea, select, input:not([type=checkbox], [type=radio], [type=color])') || $('#ask').open;
addEventListener('keydown', (e) => {
  if (typing(e) || !S.cur?.sprite) return;
  const k = e.key.toLowerCase();
  if (e.ctrlKey || e.metaKey) {
    if (k === 'z') { e.preventDefault(); e.shiftKey ? step('redo', 'undo') : step('undo', 'redo'); }
    if (k === 'y') { e.preventDefault(); step('redo', 'undo'); }
    return;
  }
  if (e.altKey) return;
  const tool = { b: 'pencil', e: 'eraser', g: 'fill', i: 'pick' }[k];
  if (tool && S.tab === 'editar') { S.tool = tool; render(); }
  if (k === '+' || k === '=') zoom(1.25);
  if (k === '-') zoom(0.8);
  if (k === '0') fit();
  if (k === ' ' && !e.target.matches('button, input')) { e.preventDefault(); if (S.tab === 'animar' && !e.repeat) anim.toggle(); else space = true; }
});
addEventListener('keyup', (e) => { if (e.key === ' ') space = false; });
addEventListener('blur', () => { space = false; });

// ================================================================ inicio
{
  const rows = ['......@@@@......', '....@@::oo@@....', '...@@::oooo@@...', '..@@::oooooo@@..', '.@@:ooooooooo@@.', '.@oooooooooooo@.', '.@oo@@oooo@@oo@.', '.@oo@@oooo@@oo@.',
    '.@oooooooooooo@.', '.@ooooooooooTT@.', '.@oo@oooooo@oT@.', '.@ooo@@@@@@oTT@.', '.@ooooooooTTTT@.', '.@@ooooTTTTTT@@.', '..@@@@@@@@@@@@..', '................'];
  const slime = bitmap(rows, [['.', 'none'], ['@', '#14301f'], ['T', '#22a85a'], ['o', '#4ade80'], [':', '#bbf7d0']].map(([s, c]) => ({ s, c })));
  for (const id of ['#logo', '#emptyart']) $(id).getContext('2d').drawImage(slime, 0, 0);
  $('link[rel=icon]').href = $('#logo').toDataURL();
}

anim.start({ S, tryChange, paint, fit, sizeOf });
create.start({ S, blank, put, retrace, select, close, go, render, bmpOf });
// o banco devolve por id; a ordem que vale e a de abertura
for (const it of (await loadAll().catch(() => [])).sort((a, b) => a.at - b.at)) put(it);
select(S.items.find((i) => i.id === localStorage.last) || S.items[0] || null);
