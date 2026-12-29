"""PNG -> grade: limpa a pixel art "falsa" gerada por IA."""

from __future__ import annotations

import sys

import numpy as np
from PIL import Image

from .colors import RAMP, TRANSPARENT, luminance, parse_color
from .model import Sprite
from .palette import lock_colors, merge_tones

SMOOTH_SIDE = 64  # imagem lisa sem tamanho pedido: 1024 colunas nao seriam pixel art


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


def edge_gap(edges: list[np.ndarray], max_cell: int = 64) -> float:
    """
    Distancia tipica entre bordas vizinhas, pela autocorrelacao dos eixos somados.

    A FFT mede o passo na imagem toda, e quando o bloco muda de tamanho pelo
    caminho o pico dela se espalha em varios. A distancia ate a borda seguinte nao
    acumula esse erro. Serve de desempate, e nao de medida principal: em bloco
    regular a FFT acerta sempre e tem mais resolucao.
    """
    top = int(min(max_cell, min(e.size for e in edges) / 6))
    total = np.zeros(top + 2)
    for edge in edges:
        # mesma raiz e teto do cut_lines: um contorno comprido nao decide sozinho
        s = np.sqrt(np.minimum(edge / (np.percentile(edge, 99) + 1e-9), 1))
        s = np.convolve(s, np.ones(3) / 3, "same")
        s -= s.mean()
        r = np.fft.irfft(np.abs(np.fft.rfft(s, 2 * s.size)) ** 2)[:top + 2]
        total += r / (s.size - np.arange(top + 2)) / (r[0] / s.size + 1e-9)
    peaks = [k for k in range(3, top + 1) if total[k] > 0 and total[k - 1] < total[k] >= total[k + 1]]
    if not peaks:
        return 1.0
    # o dobro da distancia tambem da pico: vale o primeiro dos fortes
    k = next(k for k in peaks if total[k] >= 0.8 * max(total[p] for p in peaks))
    a, b, c = total[k - 1:k + 2]
    return float(k + 0.5 * (a - c) / (a - 2 * b + c))


def even_lines(n: int, count: int) -> np.ndarray:
    """Linhas de uma grade reta: count celulas iguais em n pixels."""
    return np.linspace(0, n, count + 1).round().astype(int)


def cut_lines(edge: np.ndarray, cell: float, count: int | None = None) -> np.ndarray:
    """
    Posicoes das linhas da grade num eixo, encaixadas nas bordas da imagem.

    O bloco da IA muda de tamanho dentro do mesmo desenho (21 a 27 px numa pocao
    de bloco 24), e uma grade de passo fixo vai escorregando ate cortar os blocos
    ao meio. Aqui cada passo pode fugir do tamanho medido, pagando por isso, e
    ganha pela forca da borda em que cai. Onde nao ha borda, o passo e o medido.

    edge[i] e a diferenca entre o pixel i e o i+1. Sem count, usa a quantidade de
    linhas que encaixar melhor.
    """
    n = edge.size + 1
    if cell < 4:  # bloco pequeno demais para haver o que encaixar
        return even_lines(n, count or max(1, round(n / cell)))
    pull = np.zeros(n + 1)
    # raiz e teto: sem isso um contorno comprido vale mais que dez detalhes
    pull[1:n] = np.sqrt(np.minimum(edge / (np.percentile(edge, 99) + 1e-9), 1))
    # a borda e borrada: errar por 1 px ainda vale
    pull[1:n] = np.maximum(pull[1:n], 0.7 * np.maximum(pull[:n - 1], pull[2:]))

    steps = np.arange(max(1, int(np.ceil(cell * 0.55))), int(cell * 1.45) + 1)
    cost = 5.0 * ((steps - cell) / cell) ** 2
    score = np.full(n + 1, -np.inf)  # melhor soma terminando em cada posicao
    score[0] = 0
    came, ends = [], []
    for _ in range(count or n // steps[0]):
        tries = np.full((steps.size, n + 1), -np.inf)
        for k, s in enumerate(steps):
            tries[k, s:] = score[:n + 1 - s] - cost[k]
        came.append(tries.argmax(axis=0))
        score = tries.max(axis=0) + pull
        ends.append(score[n])
    cells = count or int(np.argmax(ends)) + 1
    if not np.isfinite(ends[cells - 1]):
        return even_lines(n, cells)
    cuts = [n]
    for back in reversed(came[:cells]):
        cuts.append(cuts[-1] - steps[back[cuts[-1]]])
    return np.array(cuts[::-1])


def cell_core(block: np.ndarray) -> np.ndarray:
    """Pixels do miolo do bloco, sem a borda borrada, em lista."""
    h, w = block.shape[:2]
    my, mx = max(1, h // 5), max(1, w // 5)
    core = block[my:h - my, mx:w - mx] if h > 2 * my and w > 2 * mx else block
    return core.reshape(-1, core.shape[-1])


def cell_color(block: np.ndarray) -> np.ndarray:
    """
    Cor representativa de um bloco: mediana do miolo (ignora sangria de borda).

    Quando a linha da grade corta um bloco ao meio, a mediana inventaria uma cor
    entre as duas (faixa marrom num olho preto sobre amarelo): vale o lado maior.
    """
    core = cell_core(block)
    lo, hi = np.percentile(core, (10, 90), axis=0)
    c = int((hi - lo).argmax())
    if hi[c] - lo[c] > 60:
        high = core[:, c] > (lo[c] + hi[c]) / 2
        core = core[high == (high.mean() >= 0.5)]
    return np.median(core, axis=0)


def downsample(arr: np.ndarray, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    """Um pixel por bloco; xs e ys sao as linhas da grade."""
    out = np.zeros((len(ys) - 1, len(xs) - 1, arr.shape[2]), dtype=np.uint8)
    for j in range(len(ys) - 1):
        for i in range(len(xs) - 1):
            block = arr[ys[j]:max(ys[j] + 1, ys[j + 1]), xs[i]:max(xs[i] + 1, xs[i + 1])]
            out[j, i] = cell_color(block).round().clip(0, 255)
    return out


def border_flood(small: np.ndarray, arr: np.ndarray, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    """
    Fundo = o que esta ligado a borda e tem a cor da borda.
    Flood fill em vez de "toda celula dessa cor": assim um olho branco no
    meio do sprite nao vira buraco so porque o fundo tambem e claro.

    A tolerancia sai do proprio fundo: com um valor fixo, um fundo preto liso
    levava junto o contorno escuro do personagem.

    Quase da cor do fundo pode ser duas coisas: uma quina em que o fundo e o
    desenho se misturaram, ou o contorno (8, 0, 0) que a IA pinta em cima de fundo
    (0, 0, 0). Na quina, parte do bloco e fundo; no contorno, quase nada e. A
    conta e do grupo de vizinhos, porque um bloco do contorno sozinho engana.
    """
    rows, cols = small.shape[:2]
    rgb = small[:, :, :3].astype(float)
    edge = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
    seed = np.median(edge, axis=0)
    spread = np.percentile(np.linalg.norm(edge - seed, axis=1), 95)
    dist = np.linalg.norm(rgb - seed, axis=2)
    same, close = (dist < np.clip(3 * spread, low, 52) for low in (5, 14))
    doubt = {(int(y), int(x)) for y, x in np.argwhere(close & ~same)}
    while doubt:
        group = [doubt.pop()]
        for y, x in group:
            near = {(y + j, x + i) for j in (-1, 0, 1) for i in (-1, 0, 1)} & doubt
            doubt -= near
            group += near
        cores = [cell_core(arr[ys[y]:ys[y + 1], xs[x]:xs[x + 1], :3].astype(float)) for y, x in group]
        if np.mean([(np.linalg.norm(c - seed, axis=1) < 4).mean() for c in cores]) < 0.1:
            close[tuple(zip(*group))] = False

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


def drop_halo(small: np.ndarray, mask: np.ndarray, arr: np.ndarray, xs: np.ndarray, ys: np.ndarray) -> None:
    """
    Tira a franja que sobra em volta do recorte de uma imagem lisa. Muda small e mask.

    Sem blocos para encaixar, a grade corta o contorno em qualquer ponto, e o
    pixel da beirada sai uma mistura do fundo com o desenho. A mistura cai na reta
    entre as duas cores, e o lugar nela diz quanto era fundo: mais da metade, o
    pixel sai; menos, fica com a cor do desenho. Cor fora da reta nao e mistura.

    A cor do desenho pode estar num vizinho ou so dentro do bloco: contorno mais
    fino que o bloco nao chega inteiro a pixel nenhum.
    """
    rgb = small[:, :, :3].astype(float)
    bg = np.median(rgb[mask], axis=0)
    out = np.pad(mask, 1, constant_values=True)
    h, w = mask.shape
    rim = ~mask & np.any([out[j:h + j, i:w + i] for j in range(3) for i in range(3)], axis=0)  # quina tambem mistura
    cut = []
    for y, x in np.argwhere(rim):
        box = np.s_[max(0, y - 1):y + 2, max(0, x - 1):x + 2]
        block = arr[max(0, ys[y] - 1):ys[y + 1] + 1, max(0, xs[x] - 1):xs[x + 1] + 1, :3].reshape(-1, 3).astype(float)
        far = np.linalg.norm(block - bg, axis=1)
        near = np.vstack([rgb[box][~mask[box]], np.median(block[far >= np.percentile(far, 85)], axis=0)])
        way = near - bg
        size = np.linalg.norm(way, axis=1)
        near, way, size = (v[size > 60] for v in (near, way, size))  # quase fundo: a reta nao diz nada
        if not len(near):
            continue
        part = way @ (rgb[y, x] - bg) / size ** 2
        off = np.linalg.norm(rgb[y, x] - bg - part[:, None] * way, axis=1)
        part[off > 0.12 * size + 4] = 1
        k = int(part.argmin())
        if part[k] < 0.5:
            cut.append((y, x))
        elif part[k] < 0.85:
            small[y, x, :3] = near[k].round()
    for y, x in cut:
        mask[y, x] = True


def find_grid(arr: np.ndarray, cols: int | None = None, rows: int | None = None, smooth: bool = False):
    """Imagem RGBA -> (linhas em x, linhas em y, tamanho do bloco)."""
    h, w = arr.shape[:2]
    if (cols or 0) > w or (rows or 0) > h:
        raise ValueError(f"a grade pedida e maior que a imagem ({w}x{h}): diminua colunas e linhas")
    if smooth:
        # sem blocos nao ha o que medir, e o encaixe se agarraria aos contornos do
        # desenho: numa ilustracao em 144x192 a grade fugiu 2,7 celulas do lugar
        if not cols and not rows:
            side = min(SMOOTH_SIDE, max(w, h))
            cols, rows = (side, None) if w >= h else (None, side)
        cols = cols or max(1, round(w * rows / h))
        rows = rows or max(1, round(h * cols / w))
        return even_lines(w, cols), even_lines(h, rows), (w / cols, h / rows)
    # o que e transparente conta como branco: a cor escondida ali costuma ser
    # preta, e a borda de um contorno escuro sumiria
    alpha = arr[:, :, 3:] / 255
    flat = arr[:, :, :3] * alpha + 255 * (1 - alpha)
    gray = flat.mean(axis=2)
    cw, ch = arr.shape[1] / (cols or 1), arr.shape[0] / (rows or 1)
    edges = [np.abs(np.diff(flat, axis=ax)).sum(axis=(1 - ax, 2)) for ax in (1, 0)]

    if cols is None or rows is None:
        found_w = detect_cell_size(gray, axis=1)   # bordas verticais -> largura
        found_h = detect_cell_size(gray, axis=0)   # bordas horizontais -> altura
        # blocos de pixel art sao quadrados. Se as duas medidas estao em
        # relacao harmonica (1x, 2x, 3x), a maior e um sub-harmonico vindo
        # do proprio desenho: a menor e a confiavel.
        ratio = max(found_w, found_h) / min(found_w, found_h)
        if min(found_w, found_h) > 1 and abs(ratio - round(ratio)) < 0.12:
            found_w = found_h = min(found_w, found_h)
        elif ratio > 1:
            # os eixos discordam, e a grade sairia esticada. Bloco retangular de
            # verdade (imagem esticada) existe, mas ai a outra medida confirma
            sure = all(abs(edge_gap([e]) / f - 1) < 0.03 for e, f in zip(edges, (found_w, found_h)))
            if not sure:
                found_w = found_h = edge_gap(edges)
        cw, ch = cw if cols else found_w, ch if rows else found_h

    xs, ys = (cut_lines(e, size, count) for e, size, count in zip(edges, (cw, ch), (cols, rows)))
    return xs, ys, (cw, ch)


def choose_grid(arr: np.ndarray, cols: int | None = None, rows: int | None = None, smooth: bool | None = None):
    """
    find_grid, mais a decisao de tratar a imagem como lisa: (xs, ys, bloco, lisa).

    Com smooth None, um bloco de 1 px numa imagem grande quer dizer que nao havia
    bloco nenhum, e uma grade de 1132x1132 nao serve para ninguem. Num sprite em
    tamanho real, 1 px e a medida certa. smooth False obriga a medir.
    """
    xs, ys, cell = find_grid(arr, cols, rows, bool(smooth))
    if smooth is None and not (cols and rows) and min(cell) < 2 and max(len(xs), len(ys)) > 257:
        return *find_grid(arr, cols, rows, True), True
    return xs, ys, cell, bool(smooth)


def trace(
    path,
    cols: int | None = None,
    rows: int | None = None,
    colors: int | None = None,
    bg: str | None = None,
    name: str = "sprite",
    palette: dict[str, tuple] | None = None,
    smooth: bool | None = None,
) -> Sprite:
    if colors is not None and colors < 1:
        raise ValueError("--colors precisa ser pelo menos 1")
    img = Image.open(path).convert("RGBA")
    arr = np.array(img)
    xs, ys, (cw, ch), flat = choose_grid(arr, cols, rows, smooth)
    if flat and not smooth:
        print(f"  aviso: nao achei blocos, entao tratei como imagem lisa, em {len(xs) - 1}x{len(ys) - 1}; "
              "para outro tamanho, informe colunas ou linhas", file=sys.stderr)
    elif not flat and (cols is None or rows is None):
        print(f"  bloco detectado: {cw:.1f}x{ch:.1f}px  ->  grade {len(xs) - 1}x{len(ys) - 1}",
              file=sys.stderr)
    small = downsample(arr, xs, ys)
    rows, cols = small.shape[:2]

    # 1. o que e fundo: canal alfa original e/ou a cor pedida/detectada
    mask = small[:, :, 3] < 128
    rim = np.concatenate([mask[0], mask[-1], mask[:, 0], mask[:, -1]])
    if bg == "auto":
        # borda ja transparente: o fundo ja saiu, e o flood comeria o contorno
        if rim.mean() < 0.5:
            mask |= border_flood(small, arr, xs, ys)
    elif bg:
        target = np.array(parse_color(bg)[:3], dtype=float)
        mask |= np.linalg.norm(small[:, :, :3].astype(float) - target, axis=2) < 52
    # o que ja veio transparente nao tem cor de fundo para se misturar
    if flat and bg and mask.any() and not mask.all() and not (small[mask][:, 3] < 128).all():
        drop_halo(small, mask, arr, xs, ys)
    if mask.all():
        mask[:] = False  # recorte comeu tudo: melhor devolver a imagem inteira

    if palette:
        cells, used = lock_colors(small, mask, palette, colors)
        return Sprite(["".join(row) for row in cells], used, name)

    # 2. reduz as cores SO do sprite, para o fundo nao gastar entradas da paleta
    flat_idx, table = merge_tones(small[~mask][:, :3], min(colors or len(RAMP), len(RAMP)))
    idx = np.full((rows, cols), -1, dtype=int)
    idx[~mask] = flat_idx

    # 3. simbolos pela rampa escuro -> claro: a grade ja "parece" o desenho
    present = sorted(set(flat_idx.tolist()), key=lambda i: luminance(table[i]))
    sym_of = {ci: RAMP[k] for k, ci in enumerate(present)}

    palette = {TRANSPARENT: (0, 0, 0, 0)}
    for ci, sym in sym_of.items():
        palette[sym] = table[ci]

    grid = [
        "".join(TRANSPARENT if mask[y, x] else sym_of[int(idx[y, x])] for x in range(cols))
        for y in range(rows)
    ]
    return Sprite(grid, palette, name)
