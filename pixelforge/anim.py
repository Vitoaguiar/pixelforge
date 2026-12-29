"""
Animacao por deslocamento da grade.

O quadro nao guarda pixels, guarda o que se mexe em relacao ao desenho. Assim,
corrigir um pixel na @grid corrige todos os quadros de uma vez.

    @anim  parado  8        nome, quadros por segundo; "once" nao repete,
    4                       "air" sai do chao
    4  y0-8:0,1             dura 4; linhas 0 a 8 descem 1 (x para a direita,
                            y para baixo, contando do zero)
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import NamedTuple

import numpy as np

from .colors import TRANSPARENT

MOVE = re.compile(r"(\*|(?=[xy])(?:x(\d+)(?:-(\d+))?)?(?:y(\d+)(?:-(\d+))?)?)"
                  r":([+-]?\d+),([+-]?\d+)")


class Move(NamedTuple):
    text: str                            # como foi escrito, para salvar igual
    cols: tuple[int, int] | None         # None = todas
    rows: tuple[int, int] | None
    dx: int
    dy: int

    def renumber(self, left: int, top: int) -> "Move":
        """A mesma regiao depois que a grade ganhou colunas e linhas antes dela."""
        cols = self.cols and (self.cols[0] + left, self.cols[1] + left)
        rows = self.rows and (self.rows[0] + top, self.rows[1] + top)
        where = "".join(f"{axis}{a}" + (f"-{b}" if b != a else "")
                        for axis, (a, b) in (("x", cols or (0, 0)), ("y", rows or (0, 0)))
                        if (cols if axis == "x" else rows))
        return Move(f"{where or '*'}:{self.dx},{self.dy}", cols, rows, self.dx, self.dy)


class Frame(NamedTuple):
    hold: int                            # duracao, em quadros
    moves: list[Move]
    note: str = ""


@dataclass
class Anim:
    name: str
    fps: int = 8
    loop: bool = True
    air: bool = False
    frames: list[Frame] = field(default_factory=list)

    @classmethod
    def parse_header(cls, text: str) -> "Anim":
        words = text.split(";", 1)[0].split()
        if not words:
            raise ValueError("@anim precisa de um nome")
        anim = cls(words[0])
        for w in words[1:]:
            if w.isdecimal() and int(w) > 0:
                anim.fps = int(w)
            elif w.lower() == "once":
                anim.loop = False
            elif w.lower() == "air":
                anim.air = True
            else:
                raise ValueError(f"@anim {anim.name}: nao entendi {w!r}")
        return anim

    def add_line(self, line: str) -> None:
        body, _, note = line.partition(";")
        words = body.split()
        if not words:
            return
        where = f"@anim {self.name}, quadro {len(self.frames)}"
        if not words[0].isdecimal() or int(words[0]) < 1:
            raise ValueError(f"{where}: comece pela duracao, ex: 4 y0-8:0,1")
        self.frames.append(Frame(int(words[0]), [parse_move(w, where) for w in words[1:]],
                                 note.strip()))

    def check(self, width: int, height: int) -> None:
        """Regiao fora da grade e quase sempre erro de contagem: melhor avisar."""
        if not self.frames:
            raise ValueError(f"@anim {self.name}: sem nenhum quadro")
        for i, frame in enumerate(self.frames):
            for m in frame.moves:
                for span, size in ((m.cols, width), (m.rows, height)):
                    if span and not span[0] <= span[1] < size:
                        raise ValueError(f"@anim {self.name}, quadro {i}: {m.text!r} "
                                         f"sai da grade de {width}x{height}")

    def dumps(self) -> list[str]:
        flags = ("" if self.loop else "  once") + ("  air" if self.air else "")
        out = [f"@anim  {self.name}  {self.fps}{flags}"]
        lines = ["  ".join([str(f.hold)] + [m.text for m in f.moves]) for f in self.frames]
        wide = max(map(len, lines), default=0)
        for f, line in zip(self.frames, lines):
            out.append(f"{line:<{wide}}  ; {f.note}" if f.note else line)
        return out


def parse_move(text: str, where: str = "") -> Move:
    m = MOVE.fullmatch(text)
    if not m:
        raise ValueError(f"{where}: nao entendi {text!r}; use *:dx,dy, y0-8:dx,dy "
                         "ou x3-6y12-15:dx,dy")
    _, x0, x1, y0, y1, dx, dy = m.groups()
    cols = (int(x0), int(x1 or x0)) if x0 else None
    rows = (int(y0), int(y1 or y0)) if y0 else None
    return Move(text, cols, rows, int(dx), int(dy))


def slide(grid: np.ndarray, rows, cols, step: int) -> tuple[np.ndarray, int]:
    """Desce (step > 0) ou sobe uma regiao. Retorna (grade, pixels cortados)."""
    out = grid.copy()
    (r0, r1), across = rows, np.s_[cols[0]:cols[1] + 1]
    band = grid[r0:r1 + 1, across]

    # o lugar de onde a regiao saiu: se ela estava presa a mais desenho, repete
    # a linha da emenda (o corpo estica); se ali era a ponta, fica vazio
    if step > 0:
        behind, seam, left = r0 - 1, band[0], np.s_[r0:min(r0 + step, r1 + 1)]
    else:
        behind, seam, left = r1 + 1, band[-1], np.s_[max(r1 + 1 + step, r0):r1 + 1]
    out[r0:r1 + 1, across] = TRANSPARENT  # a regiao leva os proprios pixels junto
    attached = 0 <= behind < len(grid) and grid[behind, across] != TRANSPARENT
    out[left, across] = np.where(attached, seam, TRANSPARENT)

    # faixa de ponta a ponta substitui a linha onde chega (o corpo achata); um
    # pedaco menor passa por cima, senao o vazio em volta dele abriria um buraco
    whole = band.shape[1] == grid.shape[1]
    lost = 0
    for i, line in enumerate(band):
        y = r0 + i + step
        if 0 <= y < len(grid):
            out[y, across] = np.where(whole | (line != TRANSPARENT), line, out[y, across])
        else:
            lost += int((line != TRANSPARENT).sum())
    return out, lost


def pose(rows: list[str], moves: list[Move]) -> tuple[list[str], int]:
    """Aplica os deslocamentos, na ordem escrita. Retorna (grade, pixels cortados)."""
    grid = np.array([list(r) for r in rows])
    h, w = grid.shape
    lost = 0
    for m in moves:
        r, c = m.rows or (0, h - 1), m.cols or (0, w - 1)
        if m.dy:
            grid, n = slide(grid, r, c, m.dy)
            lost += n
            r = max(0, r[0] + m.dy), min(h - 1, r[1] + m.dy)
        if m.dx and r[0] <= r[1]:
            turned, n = slide(grid.T, c, r, m.dx)
            grid, lost = turned.T, lost + n
    return ["".join(row) for row in grid], lost


# --------------------------------------------------------------------------
# animacoes prontas: escrevem as linhas da @anim, que depois se ajustam a mao
# --------------------------------------------------------------------------
def idle(rows, top, bottom, left, right):
    """O corpo desce 1 px e volta; o pe nao mexe."""
    height = bottom - top + 1
    if height < 5:
        raise ValueError("desenho baixo demais para respirar: precisa de 5 linhas")
    # a linha que some tem que ser lisa: se for a dos olhos, o rosto pisca
    lo, hi = top + max(2, round(height * 0.4)), bottom - max(1, round(height * 0.2))
    busy = {y: sum(a != b for a, b in zip(rows[y], rows[y][1:])) for y in range(lo, hi + 1)}
    cut = min(busy, key=lambda y: (busy[y], abs(y - top - height * 0.6)))
    return Anim("parado"), ["4", f"4  y0-{cut - 1}:0,1"]


def hover(rows, top, bottom, left, right):
    """Sobe e desce inteiro, devagar."""
    below = len(rows) - 1 - bottom
    room, sign = (min(top, 2), -1) if top else (min(below, 2), 1)
    if not room:
        raise ValueError("sem folga em cima nem embaixo para flutuar: use o comando pad")
    anim = Anim("flutuar", air=True)
    if room == 1:
        return anim, ["4", f"4  *:0,{sign}"]
    return anim, ["3", f"1  *:0,{sign}", f"3  *:0,{2 * sign}", f"1  *:0,{sign}"]


def hurt(rows, top, bottom, left, right):
    """Tranco para os lados, uma vez so."""
    if not left or right == len(rows[0]) - 1:
        raise ValueError("sem 1 coluna de folga de cada lado para tremer: use o comando pad")
    return Anim("dano", fps=12, loop=False), ["1  *:-1,0", "1  *:1,0", "1  *:-1,0"]


PRESETS = {"parado": idle, "flutuar": hover, "dano": hurt}


def preset(name: str, rows: list[str]) -> Anim:
    solid = np.array([[c != TRANSPARENT for c in r] for r in rows])
    if not solid.any():
        raise ValueError("a grade esta vazia")
    ys, xs = np.flatnonzero(solid.any(axis=1)), np.flatnonzero(solid.any(axis=0))
    anim, lines = PRESETS[name](rows, *map(int, (ys[0], ys[-1], xs[0], xs[-1])))
    for line in lines:
        anim.add_line(line)
    return anim
