// Conversa com o servidor e guarda os desenhos abertos no navegador.

export const setup = JSON.parse(document.body.dataset.setup);
export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
export const esc = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
export const icon = (name) => `<svg aria-hidden="true"><use href="#i-${name}"/></svg>`;

export async function api(action, data) {
  let res;
  try {
    res = await fetch(`/api/${action}`, {
      method: 'POST', body: JSON.stringify(data),
      headers: { 'Content-Type': 'application/json', 'X-Token': setup.token },
    });
  } catch {
    throw new Error('O PixelForge foi fechado no terminal. Rode "python sprite.py ui" e recarregue a página.');
  }
  // o servidor foi reaberto e esta aba ficou com a chave antiga
  if (res.status === 403) throw new Error('O PixelForge foi reaberto. Recarregue esta página: seus desenhos continuam aqui.');
  const out = await res.json();
  if (!res.ok) throw new Error(sentence(out.error));
  return out;
}

// as mensagens do Python nao tem acento porque saem tambem no terminal
const ACCENTS = Object.fromEntries(`não já você duração animação animações símbolo símbolos número inválida inválido
  máximo mínimo até região saíram útil vírgula próprio última único espaço então vídeo há`.split(/\s+/).map((w) => [w.normalize('NFD').replace(/\p{M}/gu, ''), w]));
export const sentence = (s) => {
  const t = s.replace(/[a-z]+/gi, (w) => (Object.hasOwn(ACCENTS, w) ? ACCENTS[w] : w))
    .replace(/\b(folha|maximo|máximo) e (um|\d)/g, '$1 é $2').replace('grade esta vazia', 'grade está vazia');
  return t.charAt(0).toUpperCase() + t.slice(1);
};

export const debounce = (fn, ms) => {
  let t;
  return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); };
};

export const readAs = (file, how) => new Promise((ok, bad) => {
  const r = new FileReader();
  r.onload = () => ok(r.result);
  r.onerror = () => bad(new Error(`Não consegui ler ${file.name}`));
  r[how](file);
});

// ---------------------------------------------------------------- avisos
export function toast(text, { bad = false, action, run } = {}) {
  const el = document.createElement('div');
  el.className = `toast${bad ? ' bad' : ''}`;
  el.innerHTML = `${icon(bad ? 'alert' : 'check')}<span>${esc(text)}</span>`;
  if (action) {
    const b = document.createElement('button');
    b.textContent = action;
    b.onclick = () => { el.remove(); run(); };
    el.append(b);
  }
  $('#toasts').append(el);
  setTimeout(() => el.remove(), bad || action ? 7000 : 3500);
  return el;
}

export const fail = (e) => toast(e.message, { bad: true });

// Enter num campo aciona o primeiro botao de enviar: por isso Cancelar nao e um
$('#ask-no').onclick = () => $('#ask').close('');

export function ask(title, body, ok) {
  const d = $('#ask');
  $('#ask-title').textContent = title;
  $('#ask-body').innerHTML = body;
  $('#ask-ok').textContent = ok;
  d.returnValue = '';
  d.showModal();
  return new Promise((done) => {
    d.addEventListener('close', () => done(d.returnValue === 'ok' ? Object.fromEntries(new FormData($('form', d))) : null), { once: true });
  });
}

// ---------------------------------------------------------------- IndexedDB
// localStorage tem 5 MB, e uma imagem de IA sozinha passa de 1
const db = new Promise((ok, bad) => {
  const r = indexedDB.open('pixelforge', 1);
  r.onupgradeneeded = () => r.result.createObjectStore('items', { keyPath: 'id' });
  r.onsuccess = () => ok(r.result);
  r.onerror = () => bad(r.error);
});
const run = async (mode, fn) => {
  const store = (await db).transaction('items', mode).objectStore('items');
  return new Promise((ok, bad) => {
    const r = fn(store);
    r.onsuccess = () => ok(r.result);
    r.onerror = () => bad(r.error);
  });
};
export const loadAll = () => run('readonly', (s) => s.getAll());
export const remove = (id) => run('readwrite', (s) => s.delete(id));
export const keep = (item) => {
  // o que da para refazer (imagem decodificada, desfazer) nao vai para o disco
  const { img, bmp, undo, redo, busy, pinbmp, ...rest } = item;
  return run('readwrite', (s) => s.put(rest)).catch(() => {});
};
