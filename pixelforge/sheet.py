"""Folha de sprites (PNG + atlas JSON + SpriteFrames do Godot) e GIF para conferir."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

from PIL import Image

from .model import Sprite


def find_anim(sp: Sprite, name: str | None = None):
    if not sp.anims:
        raise ValueError(f"{sp.name}: o arquivo nao tem nenhuma @anim")
    if name is None:
        return sp.anims[0]
    for a in sp.anims:
        if a.name == name:
            return a
    raise ValueError(f"{sp.name}: nao ha @anim {name}; tem " + ", ".join(a.name for a in sp.anims))


def millis(hold: int, fps: int) -> int:
    return round(hold * 1000 / fps)


def save_gif(sp: Sprite, path, name=None, scale: int = 1, outline: str | None = None) -> None:
    anim = find_anim(sp, name)
    images = [f.to_image(scale, outline) for f in sp.frames(anim)]
    # o GIF conta o tempo de 10 em 10 ms; menos de 20 os programas ignoram
    times = [max(20, round(millis(f.hold, anim.fps), -1)) for f in anim.frames]
    repeat = {"loop": 0} if anim.loop else {}
    images[0].save(path, save_all=True, append_images=images[1:], duration=times,
                   disposal=2, **repeat)


def build_sheet(sprites: dict[str, Sprite], outline: str | None = None):
    """
    {nome: sprite} -> (imagem, atlas).

    Celulas iguais: uma animacao por linha, um quadro por coluna, e os sprites
    parados preenchendo as linhas de baixo. Da para cortar por grade fixa
    (hframes do Godot, Grid By Cell Size do Unity) sem ler o JSON.
    """
    rows, still = [], []
    for name, sp in sprites.items():
        if not sp.width or not sp.height:
            raise ValueError(f"{name}: a grade esta vazia")
        if not sp.anims:
            still.append((name, sp))
        for a in sp.anims:
            # com um personagem so, o motor chama "parado" e nao "heroi_parado"
            rows.append((a.name if len(sprites) == 1 else f"{name}_{a.name}", a, sp.frames(a)))

    cols = max([len(frames) for _, _, frames in rows] + [math.ceil(math.sqrt(len(still)))])
    cw, ch = max(s.width for s in sprites.values()), max(s.height for s in sprites.values())
    n_rows = len(rows) + math.ceil(len(still) / cols)
    img = Image.new("RGBA", (cols * cw, n_rows * ch), (0, 0, 0, 0))
    atlas: dict = {}

    def place(key: str, sp: Sprite, col: int, row: int, **extra) -> None:
        if key in atlas:
            raise ValueError(f"dois quadros se chamariam {key!r}: renomeie um dos arquivos")
        # embaixo e no centro: tamanhos diferentes pisam no mesmo chao
        x, y = col * cw + (cw - sp.width) // 2, row * ch + ch - sp.height
        img.paste(sp.to_image(outline=outline), (x, y))
        size = {"w": sp.width, "h": sp.height}
        atlas[key] = {"frame": {"x": x, "y": y, **size}, "rotated": False, "trimmed": False,
                      "spriteSourceSize": {"x": 0, "y": 0, **size}, "sourceSize": size, **extra}

    table = []
    for r, (name, a, frames) in enumerate(rows):
        table.append({"name": name, "row": r, "frames": len(frames), "fps": a.fps,
                      "hold": [f.hold for f in a.frames], "loop": a.loop, "air": a.air})
        for c, sp in enumerate(frames):
            place(f"{name}_{c}", sp, c, r, duration=millis(a.frames[c].hold, a.fps))
    for i, (name, sp) in enumerate(still):
        place(name, sp, i % cols, len(rows) + i // cols)
    return img, {"cell": [cw, ch], "animations": table, "frames": atlas}


# vai dentro do recurso como metadado: o editor do Godot descarta comentario ao
# salvar, mas mantem isto
TRES_MARK = 'metadata/pixelforge = "gerado pelo sheet"'


def godot_frames(data: dict, image: str, uid: str | None = None) -> str:
    """
    Texto do SpriteFrames (.tres) para um AnimatedSprite2D.

    O caminho da folha e relativo ao .tres, entao os dois podem ir para qualquer
    pasta do projeto, desde que juntos. O quadro e a celula inteira, para o
    desenho nao pular quando troca de animacao.
    """
    cw, ch = data["cell"]
    anims = [(a["name"], a["fps"], a["loop"], [(c, a["row"], h) for c, h in enumerate(a["hold"])])
             for a in data["animations"]]
    # sprite parado vira animacao de um quadro, senao nao haveria como mostra-lo
    moving = {f"{name}_{c}" for name, _, _, cells in anims for c, _, _ in cells}
    for name, f in data["frames"].items():
        if name not in moving:
            anims.append((name, 1, False, [(f["frame"]["x"] // cw, f["frame"]["y"] // ch, 1)]))
    names = [a[0] for a in anims]
    for n in names:
        if names.count(n) > 1:
            raise ValueError(f"duas animacoes se chamariam {n!r} no Godot: renomeie um dos arquivos")

    head = "[gd_resource type=\"SpriteFrames\" format=3" + (f' uid="{uid}"' if uid else "") + "]"
    cuts, blocks = [], []
    for name, fps, loop, cells in anims:
        frames = []
        for col, row, hold in cells:
            cuts.append(f'[sub_resource type="AtlasTexture" id="c{col}_{row}"]\natlas = ExtResource("folha")\n'
                        f"region = Rect2({col * cw}, {row * ch}, {cw}, {ch})\n")
            frames.append(f'{{\n"duration": {hold}.0,\n"texture": SubResource("c{col}_{row}")\n}}')
        blocks.append(f'{{\n"frames": [{", ".join(frames)}],\n"loop": {str(loop).lower()},\n'
                      f'"name": &{json.dumps(name, ensure_ascii=False)},\n"speed": {fps}.0\n}}')
    return (f'{head}\n\n[ext_resource type="Texture2D" path={json.dumps(image, ensure_ascii=False)} id="folha"]\n\n'
            + "\n".join(cuts) + f"\n[resource]\nanimations = [{', '.join(blocks)}]\n{TRES_MARK}\n")


def save_sheet(sprites: dict[str, Sprite], path, outline: str | None = None, force: bool = False) -> dict:
    path = Path(path)
    if path.suffix.lower() != ".png":
        raise ValueError(f"a folha e um .png, e nao {path.name}")
    img, data = build_sheet(sprites, outline)
    tres = path.with_suffix(".tres")
    old = tres.read_text(encoding="utf-8", errors="replace") if tres.exists() else ""
    # .tres e a extensao de qualquer recurso do Godot: heroi.tres pode ser a vida
    # e a forca do personagem, ou animacoes montadas a mao
    if old and TRES_MARK not in old and not force:
        raise ValueError(f"{tres} ja existe e nao foi feito pelo sheet: use -o com outro nome, "
                         "ou --force para sobrescrever")
    # as cenas apontam para o uid que o editor deu; sem ele, viram aviso no Godot
    uid = re.match(r'\[gd_resource type="SpriteFrames"[^\]]*\buid="(uid://\w+)"', old)
    frames = godot_frames(data, path.name, uid and uid[1])
    img.save(path)
    tres.write_text(frames, encoding="utf-8", newline="\n")

    # uma linha por quadro: no git, da para ver qual quadro mudou
    def block(items: list[str]) -> str:
        return "\n    " + ",\n    ".join(items) + "\n  " if items else ""

    def text(value) -> str:
        return json.dumps(value, ensure_ascii=False)

    meta = {"app": "PixelForge", "image": path.name, "format": "RGBA8888",
            "size": {"w": img.width, "h": img.height}, "scale": "1"}
    path.with_suffix(".json").write_text(
        f'{{\n  "cell": {text(data["cell"])},\n'
        f'  "animations": [{block([text(a) for a in data["animations"]])}],\n'
        f'  "frames": {{{block([f"{text(k)}: {text(v)}" for k, v in data["frames"].items()])}}},\n'
        f'  "meta": {text(meta)}\n}}\n', encoding="utf-8", newline="\n")
    return data
