"""PNG -> grade: limpa a pixel art "falsa" gerada por IA."""

from __future__ import annotations

import sys

import numpy as np
from PIL import Image

from .colors import RAMP, TRANSPARENT, luminance, parse_color
from .model import Sprite
from .palette import lock_colors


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
    colors: int | None = None,
    bg: str | None = None,
    name: str = "sprite",
    palette: dict[str, tuple] | None = None,
) -> Sprite:
    if colors is not None and colors < 1:
        raise ValueError("--colors precisa ser pelo menos 1")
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

    if palette:
        cells, used = lock_colors(small, mask, palette, colors)
        return Sprite(["".join(row) for row in cells], used, name)

    # 2. quantiza SO o sprite, para nao gastar cores da paleta com o fundo
    flat_idx, table = quantize(small[~mask][:, :3], colors or 12)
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
