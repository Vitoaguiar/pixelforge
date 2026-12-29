#!/usr/bin/env python3
"""
Testes de regressao do PixelForge.   Rodar:  python testes/teste.py

Gera imagens "falsa pixel art" sinteticas (bloco de tamanho quebrado, blur,
ruido e gradiente de iluminacao, como sai de um gerador de imagem) e verifica
que o trace recupera a grade original.

O detector de bloco e a parte fragil do projeto: a primeira versao usava uma
heuristica de "qual periodo tem mais bordas" e detectou bloco de 64px numa
imagem de blocos de 13,9px. Se alguem simplificar detect_cell_size de novo,
e aqui que isso aparece.
"""

import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from sprite import Sprite, detect_cell_size, trace  # noqa: E402

falhas: list[str] = []


def checa(cond: bool, descricao: str) -> None:
    print(f"  {'ok  ' if cond else 'FALHA'}  {descricao}")
    if not cond:
        falhas.append(descricao)


# --------------------------------------------------------------------------
def falsa_pixelart(arr, bloco, reescala=1.0, blur=1.9, ruido=5.5, seed=7):
    """Transforma um sprite limpo numa imagem com 'cara' de pixel art de IA."""
    r = np.random.default_rng(seed)
    rgb = arr[:, :, :3].astype(float)
    a = arr[:, :, 3:4] / 255.0
    flat = rgb * a + np.array([238.0, 238.0, 244.0]) * (1 - a)   # fundo claro
    big = np.kron(flat, np.ones((bloco, bloco, 1)))
    h, w = big.shape[:2]
    big += (np.mgrid[0:h, 0:w][1] / w * 14 - 7)[:, :, None]      # gradiente
    big += r.normal(0, ruido, big.shape)                          # ruido
    img = Image.fromarray(big.clip(0, 255).astype(np.uint8), "RGB")
    img = img.filter(ImageFilter.GaussianBlur(blur))              # bordas moles
    if reescala != 1.0:
        img = img.resize((int(w * reescala), int(h * reescala)), Image.LANCZOS)
    return img


def grade_detectada(img):
    """Repete a logica de deteccao do trace, so para testar o detector."""
    a = np.array(img.convert("RGBA"))
    g = a[:, :, :3].mean(axis=2)
    cw, ch = detect_cell_size(g, 1), detect_cell_size(g, 0)
    if min(cw, ch) > 1:
        razao = max(cw, ch) / min(cw, ch)
        if abs(razao - round(razao)) < 0.12:
            cw = ch = min(cw, ch)
    return max(1, round(a.shape[1] / cw)), max(1, round(a.shape[0] / ch))


def sprite_ruidoso(lado=24):
    """Sprite sem simetria, para o detector nao se apoiar no desenho."""
    rng = np.random.default_rng(3)
    arr = np.zeros((lado, lado, 4), np.uint8)
    pal = [(26, 26, 46, 255), (233, 69, 96, 255), (249, 199, 79, 255),
           (74, 222, 128, 255), (242, 242, 242, 255)]
    c = lado / 2
    for y in range(lado):
        for x in range(lado):
            if (x - c) ** 2 + (y - c) ** 2 < (lado * 0.45) ** 2:
                arr[y, x] = pal[rng.integers(0, len(pal))]
    return arr


# --------------------------------------------------------------------------
CASOS = [(7, 1.0, 1.9), (8, 1.0, 1.9), (11, 1.0, 1.9), (13, 1.07, 1.9),
         (16, 1.0, 2.6), (20, 0.93, 1.9), (24, 1.0, 3.2), (9, 1.11, 1.4)]


def teste_formato():
    print("\nformato .sprite")
    sp = Sprite.load(RAIZ / "exemplos" / "slime.sprite")
    checa((sp.width, sp.height) == (16, 16), "slime.sprite le como 16x16")
    checa(all(len(r) == 16 for r in sp.grid), "todas as linhas com 16 colunas")
    # "@" e simbolo de cor E prefixo de secao: o parser tem que separar os dois
    checa(sp.palette.get("@") == (20, 48, 31, 255), '"@" vale como simbolo de cor')
    checa(sp.palette["."][3] == 0, '"." e transparente')
    # ida e volta pelo texto nao pode perder nada
    checa(Sprite.loads(sp.dumps()).grid == sp.grid, "dumps/loads preserva a grade")


def teste_detector():
    print("\ndeteccao do tamanho do bloco")
    artes = [("slime 16x16", Sprite.load(RAIZ / "exemplos" / "slime.sprite").to_array(), 16),
             ("ruidoso 24x24", sprite_ruidoso(24), 24)]
    for nome, arte, lado in artes:
        for bloco, resc, blur in CASOS:
            c, r = grade_detectada(falsa_pixelart(arte, bloco, resc, blur))
            checa((c, r) == (lado, lado),
                  f"{nome}, bloco {bloco * resc:.1f}px blur {blur} -> {c}x{r}")


def teste_roundtrip(tmp: Path):
    print("\nida e volta grade -> PNG falso -> grade")
    orig = Sprite.load(RAIZ / "exemplos" / "slime.sprite")
    img_path = tmp / "falsa.png"
    falsa_pixelart(orig.to_array(), 13, 1.07).save(img_path)

    sp = trace(img_path, colors=6, bg="auto")
    checa((sp.width, sp.height) == (16, 16), "grade recuperada em 16x16")
    if (sp.width, sp.height) != (16, 16):
        return
    iguais = sum((a == ".") == (b == ".")
                 for ra, rb in zip(orig.grid, sp.grid) for a, b in zip(ra, rb))
    checa(iguais == 256, f"silhueta identica ({iguais}/256 pixels)")
    checa(len(sp.palette) - 1 <= 6, "respeita o limite de --colors")


def teste_render(tmp: Path):
    print("\nrender")
    sp = Sprite.load(RAIZ / "exemplos" / "slime.sprite")
    p = tmp / "r.png"
    sp.render(p, scale=7)
    im = Image.open(p)
    checa(im.size == (112, 112), "escala x7 da 112x112")
    checa(im.mode == "RGBA" and im.getpixel((0, 0))[3] == 0, "canto fica transparente")

    po = tmp / "o.png"
    sp.render(po, scale=1, outline="#f9c74f")
    px = np.array(Image.open(po).convert("RGBA"))
    cores = {tuple(c) for c in px[px[:, :, 3] > 0][:, :3].tolist()}
    checa((249, 199, 79) in cores, "contorno aparece no render")


if __name__ == "__main__":
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        teste_formato()
        teste_detector()
        teste_roundtrip(tmp)
        teste_render(tmp)

    print(f"\n{'-' * 48}")
    if falhas:
        print(f"{len(falhas)} FALHA(S):")
        for f in falhas:
            print(f"  - {f}")
        sys.exit(1)
    print("todos os testes passaram")
