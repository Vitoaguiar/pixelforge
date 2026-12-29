"""O Sprite: le, escreve e desenha o formato .sprite."""

from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image

from .anim import Anim, pose
from .colors import TRANSPARENT, format_color, luminance, parse_color

SECTIONS = {"name", "size", "palette", "grid", "meta", "mirror", "anim"}
# o que o dumps escreve sozinho no comentario da cor; o resto e de quem editou
AUTO_NOTE = re.compile(r"^\d+ px(, mesma cor de .)?[, ]*")


def unfold(half: list[str], mirror: str) -> list[str]:
    """Metade esquerda -> grade inteira. Em "odd" a ultima coluna e o eixo."""
    width = max((len(r) for r in half), default=0)
    skip = 1 if mirror == "odd" else 0
    return [r + r[:width - skip][::-1] for r in (row.ljust(width, TRANSPARENT) for row in half)]


class Sprite:
    def __init__(self, grid: list[str], palette: dict[str, tuple], name: str = "sprite",
                 mirror: bool = False, anims: list[Anim] | None = None):
        self.grid = grid            # sempre inteira, mesmo com mirror
        self.palette = palette
        self.name = name
        self.mirror = mirror        # salva so a metade esquerda
        self.anims = anims or []
        self.notes: dict[str, str] = {}

    @property
    def width(self) -> int:
        return max((len(r) for r in self.grid), default=0)

    @property
    def height(self) -> int:
        return len(self.grid)

    # ---------- leitura ----------
    @classmethod
    def load(cls, path) -> "Sprite":
        # -sig: o Bloco de Notas pode por um BOM, que esconderia a primeira secao
        return cls.loads(Path(path).read_text(encoding="utf-8-sig"))

    @classmethod
    def loads(cls, text: str) -> "Sprite":
        palette: dict[str, tuple] = {TRANSPARENT: (0, 0, 0, 0)}
        grid: list[str] = []
        name = "sprite"
        section = mirror = None
        anims: list[Anim] = []
        notes: dict[str, str] = {}

        for raw in text.splitlines():
            # "@" tambem e um simbolo valido de cor, entao so e cabecalho
            # de secao quando a palavra depois do @ e uma secao conhecida
            if raw.startswith("@"):
                head = raw[1:].strip().split(None, 1)
                if head and head[0].lower() in SECTIONS:
                    section = head[0].lower()
                    value = head[1].strip() if len(head) > 1 else ""
                    if section == "name" and value:
                        name = value
                    elif section == "mirror":
                        mirror = value.lower()
                        if mirror not in ("even", "odd"):
                            raise ValueError(f"@mirror {value}: use even ou odd")
                    elif section == "anim":
                        anims.append(Anim.parse_header(value))
                    continue
            if section == "palette":
                if not raw.strip() or raw.lstrip().startswith(";"):
                    continue
                sym = raw[0]
                rest, _, note = (part.strip() for part in raw[1:].partition(";"))
                if not rest:
                    continue
                palette[sym] = parse_color(rest)
                notes[sym] = AUTO_NOTE.sub("", note, count=1)
            elif section == "grid":
                if raw.strip() == "" and not grid:
                    continue  # ignora linhas em branco antes do desenho
                grid.append(raw.rstrip("\n"))
            elif section == "anim":
                anims[-1].add_line(raw)

        while grid and grid[-1].strip() == "":
            grid.pop()

        unknown = {c for row in grid for c in row} - set(palette)
        if unknown:
            raise ValueError(
                "simbolos sem cor na paleta: " + " ".join(sorted(unknown))
            )
        sp = cls(unfold(grid, mirror) if mirror else grid, palette, name, bool(mirror), anims)
        sp.notes = notes
        names = [a.name for a in anims]
        for a in anims:
            if names.count(a.name) > 1:
                raise ValueError(f"@anim {a.name} aparece duas vezes")
            a.check(sp.width, sp.height)
        return sp

    # ---------- escrita ----------
    def dumps(self) -> str:
        used = Counter(c for row in self.grid for c in row)
        # cor sem uso tambem fica: numa paleta travada, e a que falta experimentar
        syms = sorted(self.palette, key=lambda s: (self.palette[s][3] == 0, luminance(self.palette[s])))

        rows = [row.ljust(self.width, TRANSPARENT) for row in self.grid]
        out = [f"@name  {self.name}", f"@size  {self.width}x{self.height}"]
        # se alguem quebrou a simetria no codigo, salva inteiro em vez de perder pixel
        if self.mirror and all(r == r[::-1] for r in rows):
            out.append(f"@mirror  {'odd' if self.width % 2 else 'even'}")
            rows = [r[:(self.width + 1) // 2] for r in rows]
        out.append("@palette")
        first: dict[tuple, str] = {}
        for s in syms:
            # cor repetida e de proposito (ver lock_colors): sem a nota, alguem
            # "limpa" o simbolo que parece sobrar e perde o detalhe
            twin = first.setdefault(self.palette[s], s)
            notes = [f"{used[s]} px"] if used[s] else []
            notes += [f"mesma cor de {twin}"] if used[s] and twin != s else []
            notes += [self.notes[s]] if self.notes.get(s) else []
            line = f"{s}  {format_color(self.palette[s]):<10}"
            out.append(f"{line} ; {', '.join(notes)}" if notes else line.rstrip())
        out.append("@grid")
        out.extend(rows)
        for a in self.anims:
            out.extend(a.dumps())
        return "\n".join(out) + "\n"

    def save(self, path) -> None:
        # sempre LF: senao, no Windows, o git ve o arquivo inteiro mudado
        Path(path).write_text(self.dumps(), encoding="utf-8", newline="\n")

    def pad(self, left: int = 0, top: int = 0, right: int = 0, bottom: int = 0) -> None:
        """Folga em volta do desenho. As regioes das @anim acompanham."""
        if min(left, top, right, bottom) < 0:
            raise ValueError("a folga nao pode ser negativa")
        wide = self.width + left + right
        rows = [TRANSPARENT * left + r.ljust(self.width, TRANSPARENT) + TRANSPARENT * right
                for r in self.grid]
        self.grid = [TRANSPARENT * wide] * top + rows + [TRANSPARENT * wide] * bottom
        for a in self.anims:
            a.frames = [f._replace(moves=[m.renumber(left, top) for m in f.moves])
                        for f in a.frames]

    def fold(self, side: str = "left") -> int:
        """Espelha uma metade na outra. Retorna quantos pixels mudaram."""
        half = (self.width + 1) // 2
        rows = [r.ljust(self.width, TRANSPARENT) for r in self.grid]
        if side == "right":
            rows = [r[::-1] for r in rows]
        full = [r[:half] + r[:self.width - half][::-1] for r in rows]
        changed = sum(x != y for r, f in zip(self.grid, full) for x, y in zip(r, f))
        self.grid, self.mirror = full, True
        return changed

    # ---------- animacao ----------
    def frames(self, anim: Anim) -> list["Sprite"]:
        rows = [row.ljust(self.width, TRANSPARENT) for row in self.grid]
        out = []
        for i, frame in enumerate(anim.frames):
            grid, lost = pose(rows, frame.moves)
            if lost:
                print(f"  aviso: {self.name}, {anim.name}, quadro {i}: {lost} px sairam da"
                      " grade e foram cortados", file=sys.stderr)
            out.append(Sprite(grid, self.palette, self.name))
        return out

    # ---------- render ----------
    def to_array(self) -> np.ndarray:
        w, h = self.width, self.height
        arr = np.zeros((h, w, 4), dtype=np.uint8)
        for y, row in enumerate(self.grid):
            for x, ch in enumerate(row):
                arr[y, x] = self.palette[ch]
        return arr

    def render(self, path, scale: int = 1, outline: str | None = None) -> None:
        self.to_image(scale, outline).save(path)

    def to_image(self, scale: int = 1, outline: str | None = None) -> Image.Image:
        arr = self.to_array()
        if outline:
            arr = add_outline(arr, parse_color(outline))
        img = Image.fromarray(arr, "RGBA")
        if scale > 1:
            img = img.resize((img.width * scale, img.height * scale), Image.NEAREST)
        return img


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
