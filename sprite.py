#!/usr/bin/env python3
"""
PixelForge - sprites de jogo a partir de uma grade de caracteres.

Formato .sprite (texto puro, editavel a mao):

    @name  slime
    @palette
    .  none
    K  #1a1a2e
    g  #4ade80
    @grid
    ......KKKK......
    ....KKggggKK....

Regras do formato:
  - secoes comecam com @
  - na paleta, o PRIMEIRO caractere da linha e o simbolo; o resto e a cor
    (#rgb, #rrggbb, #rrggbbaa ou "none" para transparente)
  - na grade, cada caractere e um pixel; linhas curtas sao completadas
    com o caractere transparente

Comandos:
  new     cria uma grade em branco com uma paleta inicial
  render  grade -> PNG (nearest neighbor, com transparencia)
  trace   PNG -> grade (limpa pixel art "falsa" gerada por IA)
  preview mostra a grade colorida no terminal
  palette lista as cores usadas
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image

# rampa escuro -> claro: a grade ja "parece" o sprite quando voce le o arquivo
RAMP = "@%#W&8B$MKXDAPQERSZUYTVCLJ753210ocvxrtjl!=+~-:;,'`"
TRANSPARENT = "."
SECTIONS = {"name", "size", "palette", "grid", "meta"}


# --------------------------------------------------------------------------
# cores
# --------------------------------------------------------------------------
def parse_color(text: str):
    """'#rgb' / '#rrggbb' / '#rrggbbaa' / 'none' -> (r, g, b, a)"""
    text = text.strip().lower()
    if text in ("none", "transparent", "-", "null"):
        return (0, 0, 0, 0)
    if not text.startswith("#"):
        raise ValueError(f"cor invalida: {text!r}")
    h = text[1:]
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) == 6:
        h += "ff"
    if len(h) != 8:
        raise ValueError(f"cor invalida: {text!r}")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4, 6))


def format_color(rgba) -> str:
    r, g, b, a = rgba
    if a == 0:
        return "none"
    if a == 255:
        return f"#{r:02x}{g:02x}{b:02x}"
    return f"#{r:02x}{g:02x}{b:02x}{a:02x}"


def luminance(rgba) -> float:
    r, g, b, _ = rgba
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


# --------------------------------------------------------------------------
# modelo
# --------------------------------------------------------------------------
class Sprite:
    def __init__(self, grid: list[str], palette: dict[str, tuple], name: str = "sprite"):
        self.grid = grid
        self.palette = palette
        self.name = name

    @property
    def width(self) -> int:
        return max((len(r) for r in self.grid), default=0)

    @property
    def height(self) -> int:
        return len(self.grid)

    # ---------- leitura ----------
    @classmethod
    def load(cls, path) -> "Sprite":
        return cls.loads(Path(path).read_text(encoding="utf-8"))

    @classmethod
    def loads(cls, text: str) -> "Sprite":
        palette: dict[str, tuple] = {TRANSPARENT: (0, 0, 0, 0)}
        grid: list[str] = []
        name = "sprite"
        section = None

        for raw in text.splitlines():
            # "@" tambem e um simbolo valido de cor, entao so e cabecalho
            # de secao quando a palavra depois do @ e uma secao conhecida
            if raw.startswith("@"):
                head = raw[1:].strip().split(None, 1)
                if head and head[0].lower() in SECTIONS:
                    section = head[0].lower()
                    if section == "name" and len(head) > 1:
                        name = head[1].strip()
                    continue
            if section == "palette":
                if not raw.strip() or raw.lstrip().startswith(";"):
                    continue
                sym, rest = raw[0], raw[1:].split(";", 1)[0].strip()
                if not rest:
                    continue
                palette[sym] = parse_color(rest)
            elif section == "grid":
                if raw.strip() == "" and not grid:
                    continue  # ignora linhas em branco antes do desenho
                grid.append(raw.rstrip("\n"))

        while grid and grid[-1].strip() == "":
            grid.pop()

        unknown = {c for row in grid for c in row} - set(palette)
        if unknown:
            raise ValueError(
                "simbolos sem cor na paleta: " + " ".join(sorted(unknown))
            )
        return cls(grid, palette, name)

    # ---------- escrita ----------
    def dumps(self) -> str:
        used = Counter(c for row in self.grid for c in row)
        syms = [s for s in self.palette if s in used or s == TRANSPARENT]
        syms.sort(key=lambda s: (self.palette[s][3] == 0, luminance(self.palette[s])))

        out = [f"@name  {self.name}", f"@size  {self.width}x{self.height}", "@palette"]
        for s in syms:
            count = used.get(s, 0)
            out.append(f"{s}  {format_color(self.palette[s]):<10} ; {count} px")
        out.append("@grid")
        out.extend(row.ljust(self.width, TRANSPARENT) for row in self.grid)
        return "\n".join(out) + "\n"

    def save(self, path) -> None:
        Path(path).write_text(self.dumps(), encoding="utf-8")

    # ---------- render ----------
    def to_array(self) -> np.ndarray:
        w, h = self.width, self.height
        arr = np.zeros((h, w, 4), dtype=np.uint8)
        for y, row in enumerate(self.grid):
            for x, ch in enumerate(row):
                arr[y, x] = self.palette[ch]
        return arr

    def render(self, path, scale: int = 1, outline: str | None = None) -> None:
        arr = self.to_array()
        img = Image.fromarray(arr, "RGBA")
        if outline:
            img = Image.fromarray(add_outline(arr, parse_color(outline)), "RGBA")
        if scale > 1:
            img = img.resize((img.width * scale, img.height * scale), Image.NEAREST)
        img.save(path)


def add_outline(arr: np.ndarray, color) -> np.ndarray:
    """Contorno de 1px ao redor da silhueta, para fora."""
    h, w = arr.shape[:2]
    solid = arr[:, :, 3] > 0
    pad = np.zeros((h + 2, w + 2), dtype=bool)
    pad[1:-1, 1:-1] = solid
    near = (
        pad[:-2, 1:-1] | pad[2:, 1:-1] | pad[1:-1, :-2] | pad[1:-1, 2:]
    )
    out = arr.copy()
    out[near & ~solid] = color
    return out


# --------------------------------------------------------------------------
# trace: PNG -> grade
# --------------------------------------------------------------------------
def detect_cell_size(gray: np.ndarray, axis: int, max_cell: int = 64) -> float:
    """
    Pixel art "falsa" tem bordas fortes em multiplos do tamanho do bloco.
    Somamos o gradiente numa direcao e procuramos a periodicidade no espectro.

    As bordas formam um pente de picos: a energia aparece na frequencia
    fundamental 1/bloco e nos harmonicos (blocos menores), nunca abaixo dela.
    Por isso escolhemos a MENOR frequencia forte = o maior bloco plausivel.
    Devolve um numero quebrado: a IA raramente usa blocos de tamanho inteiro.
    """
    diff = np.abs(np.diff(gray, axis=axis))
    sig = diff.sum(axis=1 - axis).astype(float)
    n = sig.size
    if n < 24:
        return 1.0

    sig = (sig - sig.mean()) * np.hanning(n)
    spec = np.abs(np.fft.rfft(sig))
    freqs = np.fft.rfftfreq(n)

    # pelo menos 6 blocos na imagem, no maximo 1 bloco a cada 2 px
    hi = min(max_cell, n / 6.0)
    ok = (freqs > 0) & (1.0 / np.maximum(freqs, 1e-9) <= hi) & (1.0 / np.maximum(freqs, 1e-9) >= 2)
    if not ok.any():
        return 1.0

    masked = np.where(ok, spec, 0.0)
    peak = masked.max()
    if peak <= 0:
        return 1.0
    strong = np.flatnonzero(masked >= 0.80 * peak)
    k = int(strong[0])  # menor frequencia entre os picos fortes

    # interpolacao parabolica: resolucao abaixo do bin
    if 0 < k < len(spec) - 1:
        a, b, c = spec[k - 1], spec[k], spec[k + 1]
        denom = a - 2 * b + c
        k_ref = k + 0.5 * (a - c) / denom if denom != 0 else k
    else:
        k_ref = k

    period = n / max(k_ref, 1e-9)
    if not (2 <= period <= hi) or masked.max() / (spec[ok].mean() + 1e-9) < 2.5:
        return 1.0
    return float(period)


def cell_color(block: np.ndarray) -> np.ndarray:
    """Cor representativa de um bloco: mediana do miolo (ignora sangria de borda)."""
    h, w = block.shape[:2]
    my, mx = max(1, h // 5), max(1, w // 5)
    core = block[my:h - my, mx:w - mx] if h > 2 * my and w > 2 * mx else block
    return np.median(core.reshape(-1, core.shape[-1]), axis=0)


def downsample(arr: np.ndarray, cols: int, rows: int) -> np.ndarray:
    h, w = arr.shape[:2]
    out = np.zeros((rows, cols, arr.shape[2]), dtype=np.uint8)
    ys = np.linspace(0, h, rows + 1).round().astype(int)
    xs = np.linspace(0, w, cols + 1).round().astype(int)
    for j in range(rows):
        for i in range(cols):
            block = arr[ys[j]:max(ys[j] + 1, ys[j + 1]), xs[i]:max(xs[i] + 1, xs[i + 1])]
            out[j, i] = cell_color(block).round().clip(0, 255)
    return out


def quantize(pixels: np.ndarray, colors: int) -> tuple[np.ndarray, list]:
    """Reduz uma lista (N,3) de cores a K cores. Retorna (indices, tabela rgba)."""
    img = Image.fromarray(pixels.reshape(-1, 1, 3).astype(np.uint8), "RGB")
    pq = img.quantize(colors=colors, method=Image.Quantize.MEDIANCUT,
                      dither=Image.Dither.NONE)
    idx = np.array(pq, dtype=int).reshape(-1)
    n = int(idx.max()) + 1
    raw = pq.getpalette()[: n * 3]
    return idx, [tuple(raw[i * 3:i * 3 + 3]) + (255,) for i in range(n)]


def border_flood(small: np.ndarray, tol: float = 52.0) -> np.ndarray:
    """
    Fundo = o que esta ligado a borda e tem a cor da borda.
    Flood fill em vez de "toda celula dessa cor": assim um olho branco no
    meio do sprite nao vira buraco so porque o fundo tambem e claro.
    """
    rows, cols = small.shape[:2]
    rgb = small[:, :, :3].astype(float)
    edge = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
    seed = np.median(edge, axis=0)
    close = np.linalg.norm(rgb - seed, axis=2) < tol

    mask = np.zeros((rows, cols), bool)
    stack = [(0, x) for x in range(cols)] + [(rows - 1, x) for x in range(cols)]
    stack += [(y, 0) for y in range(rows)] + [(y, cols - 1) for y in range(rows)]
    while stack:
        y, x = stack.pop()
        if mask[y, x] or not close[y, x]:
            continue
        mask[y, x] = True
        if y > 0:        stack.append((y - 1, x))
        if y < rows - 1: stack.append((y + 1, x))
        if x > 0:        stack.append((y, x - 1))
        if x < cols - 1: stack.append((y, x + 1))
    return mask


def trace(
    path,
    cols: int | None = None,
    rows: int | None = None,
    colors: int = 12,
    bg: str | None = None,
    name: str = "sprite",
) -> Sprite:
    img = Image.open(path).convert("RGBA")
    arr = np.array(img)
    gray = arr[:, :, :3].mean(axis=2)

    if cols is None or rows is None:
        cw = detect_cell_size(gray, axis=1)   # bordas verticais -> largura
        ch = detect_cell_size(gray, axis=0)   # bordas horizontais -> altura
        # blocos de pixel art sao quadrados. Se as duas medidas estao em
        # relacao harmonica (1x, 2x, 3x), a maior e um sub-harmonico vindo
        # do proprio desenho: a menor e a confiavel.
        if min(cw, ch) > 1:
            ratio = max(cw, ch) / min(cw, ch)
            if abs(ratio - round(ratio)) < 0.12:
                cw = ch = min(cw, ch)
        cols = cols or max(1, round(arr.shape[1] / cw))
        rows = rows or max(1, round(arr.shape[0] / ch))
        print(f"  bloco detectado: {cw:.1f}x{ch:.1f}px  ->  grade {cols}x{rows}",
              file=sys.stderr)

    small = downsample(arr, cols, rows)

    # 1. o que e fundo: canal alfa original e/ou a cor pedida/detectada
    mask = small[:, :, 3] < 128
    if bg == "auto":
        mask |= border_flood(small)
    elif bg:
        target = np.array(parse_color(bg)[:3], dtype=float)
        mask |= np.linalg.norm(small[:, :, :3].astype(float) - target, axis=2) < 52
    if mask.all():
        mask[:] = False  # recorte comeu tudo: melhor devolver a imagem inteira

    # 2. quantiza SO o sprite, para nao gastar cores da paleta com o fundo
    flat_idx, table = quantize(small[~mask][:, :3], colors)
    idx = np.full((rows, cols), -1, dtype=int)
    idx[~mask] = flat_idx

    # 3. simbolos pela rampa escuro -> claro: a grade ja "parece" o desenho
    present = sorted(set(flat_idx.tolist()), key=lambda i: luminance(table[i]))
    if len(present) > len(RAMP):
        raise ValueError(f"cores demais ({len(present)}); use --colors menor")
    sym_of = {ci: RAMP[k] for k, ci in enumerate(present)}

    palette = {TRANSPARENT: (0, 0, 0, 0)}
    for ci, sym in sym_of.items():
        palette[sym] = table[ci]

    grid = [
        "".join(TRANSPARENT if mask[y, x] else sym_of[int(idx[y, x])] for x in range(cols))
        for y in range(rows)
    ]
    return Sprite(grid, palette, name)


# --------------------------------------------------------------------------
# comandos
# --------------------------------------------------------------------------
STARTER = """@name  novo
@palette
.  none
@  #1a1a2e
M  #7f5af0
S  #e94560
T  #f9c74f
o  #4ade80
-  #2cb1bc
:  #f2f2f2
@grid
"""


def cmd_new(a):
    body = STARTER + "\n".join(TRANSPARENT * a.width for _ in range(a.height)) + "\n"
    if a.out:
        Path(a.out).write_text(body, encoding="utf-8")
        print(f"grade {a.width}x{a.height} em branco -> {a.out}")
    else:
        sys.stdout.write(body)


def cmd_render(a):
    sp = Sprite.load(a.src)
    out = a.out or str(Path(a.src).with_suffix(".png"))
    sp.render(out, scale=a.scale, outline=a.outline)
    print(f"{sp.width}x{sp.height} x{a.scale}  ->  {out}")


def cmd_trace(a):
    sp = trace(a.src, cols=a.cols, rows=a.rows, colors=a.colors, bg=a.bg,
               name=Path(a.src).stem)
    out = a.out or str(Path(a.src).with_suffix(".sprite"))
    sp.save(out)
    print(f"{sp.width}x{sp.height}, {len(sp.palette) - 1} cores  ->  {out}")


def cmd_preview(a):
    sp = Sprite.load(a.src)
    for row in sp.grid:
        line = ""
        for ch in row.ljust(sp.width, TRANSPARENT):
            r, g, b, al = sp.palette[ch]
            line += "  " if al == 0 else f"\x1b[48;2;{r};{g};{b}m  \x1b[0m"
        print(line)


def cmd_palette(a):
    sp = Sprite.load(a.src)
    used = Counter(c for row in sp.grid for c in row)
    for sym, col in sorted(sp.palette.items(), key=lambda kv: luminance(kv[1])):
        r, g, b, al = col
        swatch = "  " if al == 0 else f"\x1b[48;2;{r};{g};{b}m  \x1b[0m"
        print(f"{swatch} {sym}  {format_color(col):<10} {used.get(sym, 0):>5} px")


def main():
    p = argparse.ArgumentParser(prog="sprite", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    n = sub.add_parser("new", help="cria uma grade em branco")
    n.add_argument("width", type=int)
    n.add_argument("height", type=int)
    n.add_argument("-o", "--out")
    n.set_defaults(func=cmd_new)

    r = sub.add_parser("render", help="grade -> PNG")
    r.add_argument("src")
    r.add_argument("-o", "--out")
    r.add_argument("-s", "--scale", type=int, default=1)
    r.add_argument("--outline", help="cor do contorno, ex: #000000")
    r.set_defaults(func=cmd_render)

    t = sub.add_parser("trace", help="PNG -> grade")
    t.add_argument("src")
    t.add_argument("-o", "--out")
    t.add_argument("--cols", type=int, help="largura da grade (detecta se omitido)")
    t.add_argument("--rows", type=int, help="altura da grade (detecta se omitido)")
    t.add_argument("-c", "--colors", type=int, default=12)
    t.add_argument("--bg", help='"auto" ou uma cor para virar transparente')
    t.set_defaults(func=cmd_trace)

    v = sub.add_parser("preview", help="mostra a grade colorida no terminal")
    v.add_argument("src")
    v.set_defaults(func=cmd_preview)

    q = sub.add_parser("palette", help="lista as cores")
    q.add_argument("src")
    q.set_defaults(func=cmd_palette)

    a = p.parse_args()
    a.func(a)


if __name__ == "__main__":
    main()
