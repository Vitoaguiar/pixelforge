// Etapa Animar: o quadro guarda o que se move, nao os pixels. A tela so monta as
// mesmas linhas da @anim que se escrevem a mao.

import { $, $$, esc, fail, icon, setup, toast } from './store.js';
import { bitmap } from './view.js';

const LABEL = { parado: 'Parado, respirando', flutuar: 'Flutuar', dano: 'Levar dano' };
let app;
const P = { anim: 0, frame: 0, playing: !matchMedia('(prefers-reduced-motion: reduce)').matches, since: 0 };
const panel = $('#p-animar');
const now = () => app.S.cur?.sprite?.anims[P.anim];

/** Muda a animacao numa copia; so vale se o servidor entender. */
async function edit(fn, field) {
  const sprite = structuredClone(app.S.cur.sprite);
  fn(sprite.anims, sprite);
  try {
    await app.tryChange('sync', { sprite });
    return true;
  } catch (e) {
    $('#animerr').textContent = e.message;
    field?.setAttribute('aria-invalid', 'true');
    return false;
  }
}

function regionText([x0, y0, x1, y1]) {
  const [w, h] = app.sizeOf(app.S.cur.sprite);
  const span = (n, a, b) => `${n}${a}${b > a ? `-${b}` : ''}`;
  const xs = x0 === 0 && x1 === w - 1 ? '' : span('x', x0, x1);
  const ys = y0 === 0 && y1 === h - 1 ? '' : span('y', y0, y1);
  return xs + ys || '*';
}

function nudge(dx, dy) {
  const where = anim.region ? regionText(anim.region) : '*';
  edit((anims) => {
    const f = anims[P.anim].frames[P.frame];
    const moves = f.moves.split(/\s+/).filter(Boolean);
    // apertar a seta de novo soma no mesmo movimento, em vez de empilhar outro
    const [last, by] = (moves.at(-1) || '').split(':');
    if (last === where) {
      moves.pop();
      const [a, b] = by.split(',').map(Number);
      dx += a;
      dy += b;
    }
    if (dx || dy) moves.push(`${where}:${dx},${dy}`);
    f.moves = moves.join('  ');
  });
}

async function add(name) {
  const it = app.S.cur;
  if (name === 'nova') {
    let n = 1;
    while (it.sprite.anims.some((a) => a.name === `anim${n}`)) n++;
    if (await edit((anims) => anims.push({ name: `anim${n}`, fps: 8, loop: true, air: false, frames: [{ hold: 2, moves: '', note: '' }] }))) show(it.sprite.anims.length - 1);
    return;
  }
  try {
    await app.tryChange('preset', { sprite: it.sprite, preset: name });
    show(app.S.cur.sprite.anims.length - 1);
  } catch (e) {
    if (!/comando pad/.test(e.message)) return fail(e);
    toast(`Falta espaço vazio em volta do desenho para "${LABEL[name]}".`, {
      bad: true, action: 'Dar 2 px de folga',
      run: () => app.tryChange('pad', { sprite: it.sprite, left: 2, right: 2, top: 2, bottom: 2 }).then(() => { app.fit(); return add(name); }).catch(fail),
    });
  }
}

function show(i, frame = 0) {
  P.anim = i;
  P.frame = frame;
  P.since = performance.now();
  anim.render();
  app.paint();
}

function pause() { P.playing = false; buttons(); }

function buttons() {
  const b = $('#play');
  b.innerHTML = icon(P.playing ? 'pause' : 'play');
  b.setAttribute('aria-label', P.playing ? 'Pausar' : 'Tocar');
  const a = now();
  for (const id of ['#play', '#prev', '#next']) $(id).disabled = !a;
  $('#frameno').textContent = a ? `quadro ${P.frame} (de 0 a ${a.frames.length - 1})` : '';
  $$('.frame', panel).forEach((el, i) => el.classList.toggle('on', i === P.frame));
}

export const anim = {
  region: null,

  start(a) {
    app = a;
    const tick = (t) => {
      const cur = now();
      if (cur && P.playing && app.S.tab === 'animar') {
        const f = cur.frames[P.frame] || cur.frames[0];
        const last = P.frame >= cur.frames.length - 1;
        // sem repetir, espera um pouco no fim e toca de novo: aqui e para conferir
        const extra = last && !cur.loop ? 700 : 0;
        if (t - P.since >= (f.hold * 1000) / cur.fps + extra) {
          P.frame = last ? 0 : P.frame + 1;
          P.since = t;
          buttons();
          app.paint();
        }
      }
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  },

  reset() { P.anim = P.frame = 0; anim.region = null; },
  toggle() { P.playing = !P.playing; P.since = performance.now(); buttons(); },
  bmp(it) {
    const f = it.frames?.[P.anim]?.[P.frame];
    return f && bitmap(f.grid, it.sprite.palette);
  },
  mark(a, b) {
    anim.region = [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])];
    const el = $('#region');
    if (el) el.textContent = regionText(anim.region);
    pause();
    app.paint();
  },

  render() {
    const it = app?.S.cur;
    if (!it?.sprite || app.S.tab !== 'animar') return;
    const anims = it.sprite.anims;
    P.anim = Math.min(P.anim, Math.max(0, anims.length - 1));
    const a = now();
    if (a) P.frame = Math.min(P.frame, a.frames.length - 1);
    if (anim.region) {  // a grade pode ter encolhido com um desfazer
      const [w, h] = app.sizeOf(it.sprite);
      if (anim.region[2] >= w || anim.region[3] >= h) anim.region = null;
    }
    const focus = document.activeElement?.dataset?.k;
    const left = setup.presets.filter((p) => !anims.some((x) => x.name === p));
    panel.innerHTML = `
      <div class="group"><h2>Animações</h2>
        ${anims.length ? `<div class="field"><label for="a-which">Mostrando</label><select id="a-which" data-k="which">${anims.map((x, i) => `<option value="${i}" ${i === P.anim ? 'selected' : ''}>${esc(x.name)}</option>`).join('')}</select></div>`
    : '<p class="help">Ainda não há nenhuma. Comece por uma pronta e ajuste os quadros depois.</p>'}
        <div class="field"><span class="label">Acrescentar</span><div class="colors">
          ${left.map((p) => `<button data-add="${p}">${icon('plus')}${LABEL[p] || p}</button>`).join('')}
          <button data-add="nova">${icon('plus')}Em branco</button></div></div>
        <p class="error" id="animerr" role="alert"></p>
      </div>
      ${a ? `<div class="group"><div class="row"><h2>Quadros</h2><button class="small" id="addframe">${icon('plus')}Quadro</button></div>
        <div><div class="heads"><span></span><span>Dura</span><span>O que se move</span></div>
        ${a.frames.map((f, i) => `<div class="frame" data-i="${i}"><button class="thumb" data-frame="${i}" data-k="t${i}" aria-label="Ver o quadro ${i}"><canvas></canvas></button>
          <input type="number" min="1" max="99" value="${f.hold}" data-hold="${i}" data-k="h${i}" aria-label="Duração do quadro ${i}">
          <input class="moves" type="text" value="${esc(f.moves)}" data-moves="${i}" data-k="m${i}" placeholder="nada" spellcheck="false" aria-label="Movimentos do quadro ${i}">
          <button class="icon small quiet" data-del="${i}" title="Apagar quadro" aria-label="Apagar o quadro ${i}" ${a.frames.length < 2 ? 'disabled' : ''}>${icon('x')}</button></div>`).join('')}</div>
        ${(it.frames?.[P.anim] || []).map((f, i) => (f.lost ? `<div class="note">${icon('alert')}<p>No quadro ${i}, ${f.lost} px saem da grade e são cortados. Aumente a folga abaixo.</p></div>` : '')).join('')}
      </div>
      <div class="group"><h2>Mover no quadro escolhido</h2>
        <div class="region"><div><p class="help">Parte marcada</p><code id="region">${anim.region ? regionText(anim.region) : 'o desenho todo'}</code></div>
          <div class="pad"><button data-n="0,-1" aria-label="Subir 1 pixel" data-k="nu">${icon('up')}</button><button data-n="-1,0" aria-label="Esquerda 1 pixel" data-k="nl">${icon('left')}</button><button data-n="1,0" aria-label="Direita 1 pixel" data-k="nr">${icon('right')}</button><button data-n="0,1" aria-label="Descer 1 pixel" data-k="nd">${icon('down')}</button></div></div>
        ${anim.region ? '<button class="small" id="whole">Marcar o desenho todo</button>' : ''}
        <p class="help">Arraste no desenho da esquerda para marcar uma parte e use as setas. Uma faixa inteira que desce achata o corpo; que sobe, estica.</p>
      </div>
      <div class="group"><h2>Sobre a animação</h2>
        <div class="two"><div class="field"><label for="a-name">Nome</label><input type="text" id="a-name" data-k="name" value="${esc(a.name)}" spellcheck="false"></div>
        <div class="field"><label for="a-fps">Quadros por segundo</label><input type="number" id="a-fps" data-k="fps" min="1" max="60" value="${a.fps}"></div></div>
        <label class="check"><input type="checkbox" id="a-loop" data-k="loop" ${a.loop ? 'checked' : ''}>Repetir sem parar</label>
        <label class="check"><input type="checkbox" id="a-air" data-k="air" ${a.air ? 'checked' : ''}>Sai do chão</label>
        <button id="delanim">${icon('trash')}Apagar esta animação</button></div>` : ''}
      <div class="group"><h2>Folga em volta</h2><p class="help">Linhas e colunas vazias para o movimento caber.</p>
        <form id="padform"><div class="two">${[['top', 'Em cima'], ['bottom', 'Embaixo'], ['left', 'Esquerda'], ['right', 'Direita']].map(([k, t]) => `<div class="field"><label for="g-${k}">${t}</label><input type="number" id="g-${k}" name="${k}" min="0" max="64" value="0"></div>`).join('')}</div>
        <button class="wide" style="margin-top:12px">Aumentar a grade</button></form></div>`;
    $$('.frame canvas', panel).forEach((c, i) => {
      const g = it.frames?.[P.anim]?.[i]?.grid;
      if (!g) return;
      const b = bitmap(g, it.sprite.palette);
      c.width = b.width;
      c.height = b.height;
      // miniatura: amplia em passo inteiro para o pixel nao entortar
      c.style.width = `${b.width * Math.max(1, Math.floor(44 / Math.max(b.width, b.height)))}px`;
      c.getContext('2d').drawImage(b, 0, 0);
    });
    if (focus) $(`[data-k="${CSS.escape(focus)}"]`, panel)?.focus();
    buttons();
  },
};

panel.addEventListener('click', (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  const d = b.dataset;
  if (d.add) add(d.add);
  if (d.frame) { pause(); show(P.anim, +d.frame); }
  if (d.n) { pause(); nudge(...d.n.split(',').map(Number)); }
  if (d.del) edit((x) => x[P.anim].frames.splice(+d.del, 1));
  if (b.id === 'addframe') {
    pause();
    const at = P.frame + 1;
    edit((x) => x[P.anim].frames.splice(at, 0, structuredClone(x[P.anim].frames[P.frame]))).then((ok) => ok && show(P.anim, at));
  }
  if (b.id === 'delanim') edit((x) => x.splice(P.anim, 1)).then(() => show(0));
  if (b.id === 'whole') { anim.region = null; anim.render(); app.paint(); }
});
panel.addEventListener('focusin', (e) => {
  const i = e.target.dataset.moves ?? e.target.dataset.hold;
  if (i !== undefined && +i !== P.frame) { P.playing = false; P.frame = +i; buttons(); app.paint(); }
});
panel.addEventListener('change', (e) => {
  const el = e.target;
  const d = el.dataset;
  if (el.id === 'a-which') return show(+el.value);
  if (!el.checkValidity()) return;
  if (d.hold) edit((x) => { x[P.anim].frames[+d.hold].hold = +el.value; }, el);
  if (d.moves) edit((x) => { x[P.anim].frames[+d.moves].moves = el.value.trim(); }, el);
  if (el.id === 'a-name') edit((x) => { x[P.anim].name = el.value.trim(); }, el);
  if (el.id === 'a-fps') edit((x) => { x[P.anim].fps = +el.value; }, el);
  if (el.id === 'a-loop') edit((x) => { x[P.anim].loop = el.checked; });
  if (el.id === 'a-air') edit((x) => { x[P.anim].air = el.checked; });
});
panel.addEventListener('submit', (e) => {
  e.preventDefault();
  const n = Object.fromEntries([...new FormData(e.target)].map(([k, v]) => [k, +v]));
  if (!Object.values(n).some(Boolean)) return;
  app.tryChange('pad', { sprite: app.S.cur.sprite, ...n }).then(() => { anim.region = null; app.fit(); }).catch(fail);
});
$('#play').onclick = () => anim.toggle();
$('#prev').onclick = () => { const n = now().frames.length; pause(); show(P.anim, (P.frame + n - 1) % n); };
$('#next').onclick = () => { const n = now().frames.length; pause(); show(P.anim, (P.frame + 1) % n); };
