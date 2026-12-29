// Desenho nos canvas. A camera fica em celulas da grade, nao em pixels da tela:
// assim os dois lados mostram sempre o mesmo pedaco, mesmo com a grade da IA torta.

const BG = { dark: ['#101112'], mid: ['#787b80'], light: ['#f3f3f2'], check: ['#35383b', '#44484c'] };
const hex = (c) => (c === 'none' ? [0, 0, 0, 0] : [1, 3, 5, 7].map((i) => parseInt(c.slice(i, i + 2) || 'ff', 16)));

/** Sprite -> canvas de 1 pixel por celula. */
export function bitmap(grid, palette) {
  const w = grid[0]?.length || 1;
  const cv = new OffscreenCanvas(w, grid.length || 1);
  const ctx = cv.getContext('2d');
  const im = ctx.createImageData(cv.width, cv.height);
  const color = new Map(palette.map((p) => [p.s, hex(p.c)]));
  grid.forEach((row, y) => { for (let x = 0; x < w; x++) im.data.set(color.get(row[x]) || [0, 0, 0, 0], (y * w + x) * 4); });
  ctx.putImageData(im, 0, 0);
  return cv;
}

/** Posicao na imagem original de uma coordenada da grade, seguindo as linhas tortas. */
export const along = (cuts, u) => {
  const i = Math.max(0, Math.min(cuts.length - 2, Math.floor(u)));
  return cuts[i] + (u - i) * (cuts[i + 1] - cuts[i]);
};

export class Pane {
  constructor(canvas, draw) {
    this.el = canvas;
    this.draw = draw;
    new ResizeObserver(() => this.paint()).observe(canvas);
  }

  get size() { return [this.el.clientWidth, this.el.clientHeight]; }

  paint() {
    const [w, h] = this.size;
    if (!w || !h) return;
    const dpr = devicePixelRatio || 1;
    if (this.el.width !== Math.round(w * dpr) || this.el.height !== Math.round(h * dpr)) {
      this.el.width = Math.round(w * dpr);
      this.el.height = Math.round(h * dpr);
    }
    const ctx = this.el.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    this.draw(ctx, w, h);
  }

  /** Celula (quebrada) debaixo do ponteiro. */
  at(ev, cam) {
    const r = this.el.getBoundingClientRect();
    const [w, h] = this.size;
    return [(ev.clientX - r.left - w / 2) / cam.s + cam.x, (ev.clientY - r.top - h / 2) / cam.s + cam.y];
  }
}

function ground(ctx, x, y, w, h, bg) {
  const [a, b] = BG[bg];
  ctx.fillStyle = a;
  ctx.fillRect(x, y, w, h);
  if (!b) return;
  ctx.save();
  ctx.beginPath();
  ctx.rect(x, y, w, h);
  ctx.clip();
  ctx.fillStyle = b;
  const t = 8;
  const { width, height } = ctx.canvas;
  for (let j = Math.max(0, Math.floor(-y / t)); j * t < h && y + j * t < height; j++) {
    for (let i = Math.max(0, Math.floor(-x / t)); i * t < w && x + i * t < width; i++) {
      if ((i + j) % 2) ctx.fillRect(x + i * t, y + j * t, t, t);
    }
  }
  ctx.restore();
}

function box(ctx, x, y, w, h, color, line = 2) {
  ctx.strokeStyle = '#000';
  ctx.lineWidth = line + 2;
  ctx.strokeRect(x, y, w, h);
  ctx.strokeStyle = color;
  ctx.lineWidth = line;
  ctx.strokeRect(x, y, w, h);
}

/** Desenha a grade. opts: bg, lines, symbols (linhas da grade), marks, hover, region, ruler */
export function drawSprite(ctx, W, H, bmp, cam, opts) {
  const { s } = cam;
  const [cols, rows] = [bmp.width, bmp.height];
  const ox = W / 2 - cam.x * s;
  const oy = H / 2 - cam.y * s;
  ground(ctx, ox, oy, cols * s, rows * s, opts.bg);
  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(bmp, ox, oy, cols * s, rows * s);

  const x0 = Math.max(0, Math.floor(-ox / s)), x1 = Math.min(cols, Math.ceil((W - ox) / s));
  const y0 = Math.max(0, Math.floor(-oy / s)), y1 = Math.min(rows, Math.ceil((H - oy) / s));
  if (opts.symbols && s >= 11) {
    const px = bmp.getContext('2d').getImageData(0, 0, cols, rows).data;
    ctx.font = `${Math.round(s * 0.68)}px "Cascadia Mono", Consolas, monospace`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    for (let y = y0; y < y1; y++) {
      for (let x = x0; x < x1; x++) {
        const i = (y * cols + x) * 4;
        const light = px[i + 3] ? px[i] * 0.21 + px[i + 1] * 0.72 + px[i + 2] * 0.07 : opts.bg === 'light' ? 255 : 0;
        ctx.fillStyle = light > 110 ? 'rgb(0 0 0 / .62)' : 'rgb(255 255 255 / .6)';
        ctx.fillText(opts.symbols[y][x], ox + (x + 0.5) * s, oy + (y + 0.54) * s);
      }
    }
  }
  if (opts.lines && s >= 5) {
    ctx.strokeStyle = opts.bg === 'light' ? 'rgb(60 66 72 / .32)' : 'rgb(150 156 162 / .34)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (let x = x0; x <= x1; x++) { const p = Math.round(ox + x * s) + 0.5; ctx.moveTo(p, Math.max(0, oy)); ctx.lineTo(p, Math.min(H, oy + rows * s)); }
    for (let y = y0; y <= y1; y++) { const p = Math.round(oy + y * s) + 0.5; ctx.moveTo(Math.max(0, ox), p); ctx.lineTo(Math.min(W, ox + cols * s), p); }
    ctx.stroke();
  }
  if (opts.axis) {  // eixo da simetria
    ctx.strokeStyle = '#4ade80';
    ctx.setLineDash([6, 5]);
    ctx.beginPath();
    ctx.moveTo(ox + (cols / 2) * s, Math.max(0, oy));
    ctx.lineTo(ox + (cols / 2) * s, Math.min(H, oy + rows * s));
    ctx.stroke();
    ctx.setLineDash([]);
  }
  for (const [x, y] of opts.marks || []) box(ctx, ox + x * s, oy + y * s, s, s, '#ff5ad9', Math.min(3, Math.max(1, s / 6)));
  if (opts.region) {
    const [a, b, c, d] = opts.region;
    ctx.fillStyle = 'rgb(74 222 128 / .2)';
    ctx.fillRect(ox + a * s, oy + b * s, (c - a + 1) * s, (d - b + 1) * s);
    box(ctx, ox + a * s, oy + b * s, (c - a + 1) * s, (d - b + 1) * s, '#4ade80');
  }
  if (opts.hover) box(ctx, ox + opts.hover[0] * s, oy + opts.hover[1] * s, s, s, '#fff', 1.5);
  if (opts.ruler && s >= 7) ruler(ctx, W, H, ox, oy, s, [x0, x1], [y0, y1], opts.hover);
}

function ruler(ctx, W, H, ox, oy, s, [x0, x1], [y0, y1], hover) {
  // numera de 1 em 1 so quando cabe; senao de 2, 5 ou 10
  const step = [1, 2, 5, 10, 20].find((n) => n * s >= 20) || 50;
  const top = Math.max(18, oy), left = Math.max(26, ox);
  ctx.font = '11px "Cascadia Mono", Consolas, monospace';
  ctx.textBaseline = 'middle';
  const put = (on, text, x, y, align) => {
    ctx.textAlign = align;
    ctx.fillStyle = on ? '#4ade80' : '#a9adb1';
    ctx.fillText(text, x, y);
  };
  for (let x = x0; x < x1; x++) if (x % step === 0 || hover?.[0] === x) put(hover?.[0] === x, x, ox + (x + 0.5) * s, top - 9, 'center');
  for (let y = y0; y < y1; y++) if (y % step === 0 || hover?.[1] === y) put(hover?.[1] === y, y, left - 6, oy + (y + 0.5) * s, 'right');
}

/** A imagem da IA com as linhas onde o trace cortou. */
export function drawOriginal(ctx, W, H, img, xs, ys, cam, opts) {
  const k = (cam.s * (xs.length - 1)) / img.width;
  const ox = W / 2 - along(xs, cam.x) * k;
  const oy = H / 2 - along(ys, cam.y) * k;
  ground(ctx, ox, oy, img.width * k, img.height * k, opts.bg);
  ctx.imageSmoothingEnabled = k < 1;
  ctx.imageSmoothingQuality = 'high';
  ctx.drawImage(img, ox, oy, img.width * k, img.height * k);
  if (opts.lines && cam.s >= 5) {
    ctx.strokeStyle = 'rgb(64 156 255 / .85)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (const x of xs) { const p = ox + x * k; if (p >= -1 && p <= W + 1) { ctx.moveTo(p, Math.max(0, oy)); ctx.lineTo(p, Math.min(H, oy + img.height * k)); } }
    for (const y of ys) { const p = oy + y * k; if (p >= -1 && p <= H + 1) { ctx.moveTo(Math.max(0, ox), p); ctx.lineTo(Math.min(W, ox + img.width * k), p); } }
    ctx.stroke();
  }
  const cell = (x, y, color, line) => box(ctx, ox + xs[x] * k, oy + ys[y] * k, (xs[x + 1] - xs[x]) * k, (ys[y + 1] - ys[y]) * k, color, line);
  for (const [x, y] of opts.marks || []) cell(x, y, '#ff5ad9', 2);
  if (opts.hover && xs[opts.hover[0] + 1] && ys[opts.hover[1] + 1]) cell(...opts.hover, '#fff', 1.5);
}

/** Miniatura quadrada, recortada no desenho. */
export function thumb(canvas, bmp) {
  const side = Math.max(bmp.width, bmp.height);
  canvas.width = canvas.height = side;
  canvas.getContext('2d').drawImage(bmp, (side - bmp.width) >> 1, (side - bmp.height) >> 1);
}
