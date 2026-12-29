"""Paleta travada: le o arquivo de cores e pinta o sprite so com elas."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import numpy as np

from .colors import RAMP, RAMP_LONG, TRANSPARENT, format_color, luminance, parse_color
from .model import Sprite

# distancias em OKLab com a croma pesada (ver oklab), medidas em sprites
# sinteticos com blur, ruido e gradiente
TONE = 0.06   # abaixo disso e a mesma cor com ruido, nao dois tons
EDGE = 0.08   # degrau entre vizinhos a partir do qual a borda e desenho


def oklab(rgb) -> np.ndarray:
    """
    sRGB 0-255 -> OKLab, com a croma multiplicada por 1.5.

    No OKLab puro a luminosidade pesa demais para paletas pequenas: o verde do
    slime ia para o amarelo da DB16, que tem o brilho mais parecido. Com peso
    2 o erro medio e igual, mas contorno escuro colorido vira cinza claro.
    """
    c = np.asarray(rgb, dtype=float) / 255
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    lms = np.cbrt(c @ np.array([[0.4122214708, 0.2119034982, 0.0883024619],
                                [0.5363325363, 0.6806995451, 0.2817188376],
                                [0.0514459929, 0.1073969566, 0.6299787005]]))
    lab = lms @ np.array([[0.2104542553, 1.9779984951, 0.0259040371],
                          [0.7936177850, -2.4285922050, 0.7827717662],
                          [-0.0040720468, 0.4505937099, -0.8086757660]])
    return lab * (1.0, 1.5, 1.5)


def load_palette(path) -> dict[str, tuple]:
    """
    .gpl (GIMP), .hex (uma cor por linha) ou .sprite -> {simbolo: cor}.

    O simbolo pertence a paleta, nao ao sprite: o mesmo caractere e a mesma cor
    em todos os sprites do jogo. No .sprite vale o simbolo que ja esta la.
    """
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".sprite":
        pal = {s: c for s, c in Sprite.load(path).palette.items() if c[3] == 255}
        if not pal:
            raise ValueError(f"{path.name}: nenhuma cor na paleta")
        return pal
    if ext not in (".gpl", ".hex"):
        raise ValueError(f"paleta {path.name}: use .gpl, .hex ou .sprite")

    text = path.read_text(encoding="utf-8-sig", errors="replace")
    # o Aseprite grava uma quarta coluna de alfa e avisa no cabecalho
    has_alpha = re.search(r"^channels:\s*rgba", text, re.I | re.M)
    colors = set()
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        try:
            if ext == ".hex":
                if not line:
                    continue
                color = parse_color("#" + line.lstrip("#"))
            else:
                if not line or line[0] == "#" or re.match(r"gimp palette|\w+:", line, re.I):
                    continue
                v = [int(x) for x in line.split()[:4 if has_alpha else 3]]
                if len(v) < 3 or not all(0 <= x <= 255 for x in v):
                    raise ValueError
                color = (*v[:3], v[3] if len(v) > 3 else 255)
        except ValueError:
            raise ValueError(f"{path.name}, linha {n}: cor invalida: {line!r}") from None
        if color[3] == 255:
            colors.add(color)

    if not colors:
        raise ValueError(f"{path.name}: nenhuma cor na paleta")
    if len(colors) > len(RAMP_LONG):
        raise ValueError(f"{path.name}: {len(colors)} cores; o maximo e {len(RAMP_LONG)}, "
                         "um simbolo para cada")
    ramp = RAMP if len(colors) <= len(RAMP) else RAMP_LONG
    # espalha pela rampa toda, senao uma paleta de 16 so usa o lado escuro
    pos = np.linspace(0, len(ramp) - 1, len(colors)).round().astype(int)
    order = sorted(colors, key=lambda c: (luminance(c), c))
    return {ramp[i]: c for i, c in zip(pos, order)}


def find_tones(lab: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """
    Agrupa uma lista (N,3) de cores em tons. Retorna (indices, centros).

    Junta sempre o par mais proximo, ate sobrar so tom distinto. O corte
    mediano (Image.quantize) nao serve aqui: ele divide por quantidade de
    pixels, entao parte uma cor grande em duas e mistura as pequenas.
    """
    cell = 0.02
    while True:
        _, bins, size = np.unique((lab / cell).round().astype(int), axis=0,
                                  return_inverse=True, return_counts=True)
        if len(size) <= 512:  # a matriz de distancias e quadratica
            break
        cell *= 1.5
    bins, size = bins.reshape(-1), size.astype(float)
    centers = np.stack([np.bincount(bins, lab[:, i]) for i in range(3)], axis=1) / size[:, None]

    owner = np.arange(len(size))
    dist = np.linalg.norm(centers[:, None] - centers[None], axis=2)
    np.fill_diagonal(dist, np.inf)
    while dist.min() < TONE:
        a, b = np.unravel_index(dist.argmin(), dist.shape)
        centers[a] = (centers[a] * size[a] + centers[b] * size[b]) / (size[a] + size[b])
        size[a] += size[b]
        owner[owner == b] = a
        d = np.linalg.norm(centers - centers[a], axis=1)
        d[owner != np.arange(len(owner))] = np.inf  # ja foi absorvido
        d[a] = np.inf
        dist[a], dist[:, a] = d, d
        dist[b], dist[:, b] = np.inf, np.inf
    alive, idx = np.unique(owner[bins], return_inverse=True)
    return idx.reshape(-1), centers[alive]


def nearest_colors(centers, size, pal_lab, limit: int | None = None) -> np.ndarray:
    """Indice da cor da paleta para cada tom, usando no maximo `limit` cores."""
    dist = np.linalg.norm(centers[:, None] - pal_lab[None], axis=2)
    keep = sorted(set(dist.argmin(axis=1).tolist()))
    while limit and len(keep) > limit:
        # sai a cor que menos faz falta, contando quantos pixels ela pinta
        keep.remove(min(keep, key=lambda k: size @ dist[:, [j for j in keep if j != k]].min(axis=1)))
    return np.array(keep)[dist[:, keep].argmin(axis=1)]


def merge_tones(rgb: np.ndarray, limit: int) -> tuple[np.ndarray, list]:
    """Agrupa uma lista (N,3) de cores em ate `limit` tons. Retorna (indices, tabela rgba)."""
    tone, centers = find_tones(oklab(rgb))
    kept, idx = np.unique(nearest_colors(centers, np.bincount(tone), centers, limit)[tone],
                          return_inverse=True)
    if len(kept) < len(centers):
        print(f"  aviso: {len(centers)} tons no desenho, reduzidos a {len(kept)};"
              " --colors maior mantem mais", file=sys.stderr)
    # so os pixels do proprio tom: os que foram juntados a ele puxariam a cor
    table = [(*np.median(rgb[tone == k], axis=0).round().astype(int).tolist(), 255) for k in kept]
    return idx.reshape(-1), table


def edge_step(lab: np.ndarray, a: np.ndarray, b: np.ndarray) -> float:
    """Degrau tipico de cor na fronteira entre duas regioes; 0 se nao se tocam."""
    steps = []
    for p, q in ((np.s_[1:], np.s_[:-1]), (np.s_[:, 1:], np.s_[:, :-1])):
        touch = (a[p] & b[q]) | (b[p] & a[q])
        steps.append(np.linalg.norm(lab[p] - lab[q], axis=2)[touch])
    steps = np.concatenate(steps)
    return float(np.median(steps)) if steps.size else 0.0


def lock_colors(small, mask, palette: dict[str, tuple], limit: int | None = None):
    """
    Pinta o sprite so com cores da paleta. Retorna (grade de simbolos, paleta).

    Mapeia o TOM, nao cada pixel: uma cor que cai na fronteira entre duas
    entradas da paleta sairia manchada, meio de uma e meio de outra.

    Quando dois tons separados por uma borda nitida caem na mesma cor, cada um
    fica com o seu simbolo. A imagem sai igual, mas a sombra que sumiu volta
    trocando UMA linha da @palette, em vez de redesenhar pixel por pixel.
    """
    syms = list(palette)
    lab = oklab(small[:, :, :3])
    tone = np.full(mask.shape, -1)
    tone[~mask], centers = find_tones(lab[~mask])
    size = np.bincount(tone[~mask])
    pick = nearest_colors(centers, size, oklab([palette[s][:3] for s in syms]), limit)

    grid = np.full(mask.shape, TRANSPARENT, dtype="<U1")
    used = {TRANSPARENT: (0, 0, 0, 0)}
    spare = [s for s in RAMP_LONG if s not in palette]
    # --colors limita simbolos, como na quantizacao livre
    room = len(spare) if limit is None else min(len(spare), limit - len(set(pick)))

    for k in sorted(set(pick.tolist())):
        color = palette[syms[k]]
        # do maior para o menor: se faltar simbolo, quem perde e o detalhe menor
        main, *others = tones = sorted(np.flatnonzero(pick == k), key=lambda t: -size[t])
        area = np.isin(tone, tones)
        sym_of = {main: syms[k]}
        for t in others:
            here = tone == t
            if edge_step(lab, here, area & ~here) < EDGE:
                continue
            was = [format_color((*small[tone == i][:, :3].mean(axis=0).round().astype(int), 255))
                   for i in (main, t)]
            msg = f"  aviso: {was[0]} e {was[1]} viraram {format_color(color)}"
            if room > 0:
                # vaga da rampa com o peso visual mais perto do brilho da cor
                want = luminance(color) / 255 * (len(RAMP_LONG) - 1)
                sym_of[t] = min(spare, key=lambda s: abs(RAMP_LONG.index(s) - want))
                spare.remove(sym_of[t])
                room -= 1
                msg += (f"; o segundo ficou no simbolo {sym_of[t]} ({size[t]} px):"
                        " troque a cor dele na @palette para separar")
            else:
                msg += f" e se fundiram ({size[t]} px): sem simbolo livre"
            print(msg, file=sys.stderr)
        for t in tones:
            near = min(sym_of, key=lambda i: np.linalg.norm(centers[i] - centers[t]))
            grid[tone == t] = sym_of[near]
        used.update((s, color) for s in sym_of.values())
    return grid, used
