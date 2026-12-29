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

Secoes opcionais:
    @mirror  even             a grade tem so a metade esquerda (odd: a ultima
                              coluna e o eixo e nao se repete)
    @anim  parado  8          animacao a 8 quadros por segundo, um por linha:
    4                         dura 4, desenho como esta
    4  y0-8:0,1               dura 4, linhas 0 a 8 descem 1
    4  x3-6y12-15:0,-1        dura 4, so essa caixa sobe 1  (*:dx,dy move tudo)

Regras do formato:
  - secoes comecam com @
  - na paleta, o PRIMEIRO caractere da linha e o simbolo; o resto e a cor
    (#rgb, #rrggbb, #rrggbbaa ou "none" para transparente)
  - na grade, cada caractere e um pixel; linhas curtas sao completadas
    com o caractere transparente

Comandos:
  new     cria uma grade em branco com uma paleta inicial
  render  grade -> PNG, ou GIF se a saida terminar em .gif
  trace   PNG -> grade (limpa pixel art "falsa" gerada por IA)
  preview mostra a grade colorida no terminal
  palette lista as cores usadas
  mirror  espelha metade do desenho na outra
  pad     aumenta a grade em volta do desenho, renumerando as animacoes
  anim    acrescenta uma animacao pronta ao arquivo, para ajustar a mao
  sheet   junta sprites e animacoes numa folha PNG + atlas JSON + .tres do Godot
  ui      abre a interface no navegador, para testar sem terminal
"""

from __future__ import annotations

import argparse
import glob
import sys
from collections import Counter
from pathlib import Path

# estes nomes ficam disponiveis em "from sprite import ...", para scripts e testes
from pixelforge.anim import PRESETS, Anim, parse_move, pose, preset  # noqa: F401
from pixelforge.colors import (RAMP, RAMP_LONG, TRANSPARENT, format_color,  # noqa: F401
                               luminance, parse_color)
from pixelforge.model import Sprite, add_outline  # noqa: F401
from pixelforge.palette import load_palette, nearest_colors, oklab  # noqa: F401
from pixelforge.sheet import build_sheet, save_gif, save_sheet  # noqa: F401
from pixelforge.trace import detect_cell_size, trace  # noqa: F401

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


def keep_existing(out, force: bool) -> None:
    # o .sprite pode ter correcao e animacao feitas a mao, que nenhum comando refaz
    if Path(out).exists() and not force:
        raise ValueError(f"{out} ja existe: use --force para sobrescrever, ou -o com outro nome")


def cmd_new(a):
    if a.out:
        keep_existing(a.out, a.force)
    head, cols = STARTER, a.width
    if a.palette:
        colors = [f"{s}  {format_color(c)}\n" for s, c in load_palette(a.palette).items()]
        head = "@name  novo\n@palette\n.  none\n" + "".join(colors) + "@grid\n"
    if a.mirror:
        head = head.replace("@palette", f"@mirror  {'odd' if cols % 2 else 'even'}\n@palette", 1)
        cols = (cols + 1) // 2
    body = head + "\n".join(TRANSPARENT * cols for _ in range(a.height)) + "\n"
    if a.out:
        Path(a.out).write_text(body, encoding="utf-8", newline="\n")
        print(f"grade {a.width}x{a.height} em branco -> {a.out}")
    else:
        sys.stdout.write(body)


def cmd_render(a):
    sp = Sprite.load(a.src)
    out = a.out or str(Path(a.src).with_suffix(".png"))
    if out.lower().endswith(".gif"):
        save_gif(sp, out, a.anim, a.scale, a.outline)
    else:
        sp.render(out, scale=a.scale, outline=a.outline)
    print(f"{sp.width}x{sp.height} x{a.scale}  ->  {out}")


def cmd_trace(a):
    out = Path(a.out or Path(a.src).with_suffix(".sprite"))
    keep_existing(out, a.force)
    sp = trace(a.src, cols=a.cols, rows=a.rows, colors=a.colors, bg=a.bg,
               name=Path(a.src).stem, smooth=a.smooth,
               palette=load_palette(a.palette) if a.palette else None)
    sp.save(out)
    print(f"{sp.width}x{sp.height}, {len(set(sp.palette.values())) - 1} cores  ->  {out}")


def cmd_preview(a):
    sp = Sprite.load(a.src)
    if a.ruler:
        print("   " + "".join(f"{x:2}" if x % 2 == 0 else "  " for x in range(sp.width)))
    for y, row in enumerate(sp.grid):
        line = f"{y:2} " if a.ruler else ""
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


def write_sprite(sp: Sprite, out: str | None) -> None:
    # sem -o vai para a tela: estes comandos podem apagar desenho
    if out:
        sp.save(out)
        print(f"{sp.width}x{sp.height}  ->  {out}")
    else:
        sys.stdout.write(sp.dumps())


def cmd_mirror(a):
    sp = Sprite.load(a.src)
    if a.off:
        sp.mirror = False
    else:
        print(f"  {sp.fold(a.side)} px mudaram para ficar simetrico", file=sys.stderr)
    write_sprite(sp, a.out)


def cmd_pad(a):
    sp = Sprite.load(a.src)
    sp.pad(a.left, a.top, a.right, a.bottom)
    write_sprite(sp, a.out)


def cmd_anim(a):
    path = Path(a.src)
    sp = Sprite.load(path)
    if any(x.name == a.preset for x in sp.anims):
        raise ValueError(f"{path.name} ja tem @anim {a.preset}: ajuste as linhas dela ou apague")
    grid = [r.ljust(sp.width, TRANSPARENT) for r in sp.grid]
    lines = preset(a.preset, grid).dumps()
    # so acrescenta no fim: o que foi escrito a mao fica como esta, byte a byte
    text = path.read_bytes().decode("utf-8")
    eol = "\r\n" if "\r\n" in text else "\n"
    text += ("" if text.endswith("\n") else eol) + eol.join(lines) + eol
    Path(a.out or path).write_bytes(text.encode("utf-8"))
    print("\n".join(lines))
    print(f"-> {a.out or path}")


def cmd_sheet(a):
    # o PowerShell entrega "*.sprite" sem expandir
    paths = [Path(p) for s in a.src for p in (sorted(glob.glob(s)) if "*" in s else [s])]
    if not paths:
        raise ValueError("nenhum arquivo combina com " + " ".join(a.src))
    stems = [p.stem for p in paths]
    for s in stems:
        if stems.count(s) > 1:
            raise ValueError(f"dois arquivos se chamam {s}: o nome identifica o quadro no atlas")
    data = save_sheet({p.stem: Sprite.load(p) for p in paths}, a.out, a.outline, a.force)
    w, h = data["cell"]
    print(f"{len(data['frames'])} quadros em celulas de {w}x{h}, "
          f"{len(data['animations'])} animacoes  ->  {a.out}, .json e .tres")


def cmd_ui(a):
    from pixelforge.server import run  # so quem usa a tela paga por carregar
    run(a.port, not a.no_browser)


def cmd_baixar_ia(a):
    from pixelforge.gen import install
    install()


def main():
    p = argparse.ArgumentParser(prog="sprite", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    n = sub.add_parser("new", help="cria uma grade em branco")
    n.add_argument("width", type=int)
    n.add_argument("height", type=int)
    n.add_argument("-o", "--out")
    n.add_argument("-p", "--palette", help="comeca com as cores deste .gpl, .hex ou .sprite")
    n.add_argument("-m", "--mirror", action="store_true",
                   help="desenha so a metade esquerda; a direita e espelhada")
    n.add_argument("-f", "--force", action="store_true",
                   help="sobrescreve o .sprite que ja existe, com o desenho dele")
    n.set_defaults(func=cmd_new)

    r = sub.add_parser("render", help="grade -> PNG")
    r.add_argument("src")
    r.add_argument("-o", "--out")
    r.add_argument("-s", "--scale", type=int, default=1)
    r.add_argument("--outline", help="cor do contorno, ex: #000000")
    r.add_argument("--anim", help="qual @anim vai para o .gif (padrao: a primeira)")
    r.set_defaults(func=cmd_render)

    t = sub.add_parser("trace", help="PNG -> grade")
    t.add_argument("src")
    t.add_argument("-o", "--out")
    t.add_argument("--cols", type=int, help="largura da grade (detecta se omitido)")
    t.add_argument("--rows", type=int, help="altura da grade (detecta se omitido)")
    t.add_argument("--smooth", action=argparse.BooleanOptionalAction,
                   help="imagem lisa, sem blocos: grade reta. So --cols ou so --rows "
                        "mantem a proporcao; sem nenhum, 64 no lado maior. Se omitido, "
                        "vale quando a imagem nao tem bloco nenhum")
    t.add_argument("-c", "--colors", type=int,
                   help="maximo de cores (padrao: quantas o desenho tiver)")
    t.add_argument("-p", "--palette",
                   help="usa so as cores deste arquivo: .gpl, .hex ou outro .sprite")
    t.add_argument("--bg", help='"auto" ou uma cor para virar transparente')
    t.add_argument("-f", "--force", action="store_true",
                   help="sobrescreve o .sprite que ja existe, com as edicoes dele")
    t.set_defaults(func=cmd_trace)

    v = sub.add_parser("preview", help="mostra a grade colorida no terminal")
    v.add_argument("src")
    v.add_argument("-r", "--ruler", action="store_true",
                   help="numera linhas e colunas, para escrever a @anim")
    v.set_defaults(func=cmd_preview)

    q = sub.add_parser("palette", help="lista as cores")
    q.add_argument("src")
    q.set_defaults(func=cmd_palette)

    m = sub.add_parser("mirror", help="espelha metade do desenho na outra")
    m.add_argument("src")
    m.add_argument("-o", "--out", help="sem isto, mostra na tela")
    m.add_argument("--side", choices=["left", "right"], default="left",
                   help="qual metade vale (padrao: left)")
    m.add_argument("--off", action="store_true",
                   help="escreve a grade inteira, para quebrar a simetria a mao")
    m.set_defaults(func=cmd_mirror)

    d = sub.add_parser("pad", help="aumenta a grade em volta do desenho")
    d.add_argument("src")
    d.add_argument("-o", "--out", help="sem isto, mostra na tela")
    for side in ("left", "top", "right", "bottom"):
        d.add_argument(f"--{side}", type=int, default=0, metavar="N")
    d.set_defaults(func=cmd_pad)

    f = sub.add_parser("anim", help="acrescenta uma animacao pronta ao .sprite")
    f.add_argument("src")
    f.add_argument("preset", choices=list(PRESETS))
    f.add_argument("-o", "--out", help="sem isto, acrescenta no proprio arquivo")
    f.set_defaults(func=cmd_anim)

    s = sub.add_parser("sheet", help="folha PNG + atlas JSON + SpriteFrames do Godot")
    s.add_argument("src", nargs="+", help='arquivos .sprite; aceita "*.sprite"')
    s.add_argument("-o", "--out", required=True, help="ex: heroi.png; o .json e o .tres saem ao lado")
    s.add_argument("--outline", help="contorna cada quadro com esta cor")
    s.add_argument("-f", "--force", action="store_true",
                   help="sobrescreve um .tres que nao foi feito pelo sheet")
    s.set_defaults(func=cmd_sheet)

    u = sub.add_parser("ui", help="abre a interface no navegador")
    u.add_argument("--port", type=int, default=8765)
    u.add_argument("--no-browser", action="store_true", help="so mostra o endereco")
    u.set_defaults(func=cmd_ui)

    g = sub.add_parser("baixar-ia", help="baixa o gerador da aba Criar: 9 GB, para placa NVIDIA de 8 GB no Windows")
    g.set_defaults(func=cmd_baixar_ia)

    a = p.parse_args()
    try:
        a.func(a)
    except (ValueError, OSError) as e:
        sys.exit(f"erro: {e}")


if __name__ == "__main__":
    main()
