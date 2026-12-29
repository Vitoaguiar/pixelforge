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

import base64
import contextlib
import hashlib
import io
import json
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from sprite import (RAMP, RAMP_LONG, Sprite, detect_cell_size,  # noqa: E402
                    load_palette, nearest_colors, oklab, parse_move, pose, preset,
                    save_gif, save_sheet, trace)
from pixelforge import server  # noqa: E402
from pixelforge.gen import (DETAILS, KINDS, Generator, armed_right, backdrop, describe,  # noqa: E402
                            flip, image_side, install, key_color, prompt, reference, right_view, to_png)
from pixelforge.server import Server, run  # noqa: E402
from pixelforge.trace import border_flood, cell_color, choose_grid, downsample, drop_halo, find_grid  # noqa: E402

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


def teste_tons(tmp: Path):
    print("\ntrace sem paleta agrupa por tom")
    orig = Sprite.load(RAIZ / "exemplos" / "slime.sprite")
    img = tmp / "falsa.png"
    # no ultimo caso o blur e quase 1/4 do bloco: pixel escuro isolado no meio
    # do claro (canto da boca) clareia de verdade e pode virar uma quinta cor
    for bloco, resc, blur, extra in ((8, 1.0, 1.2, 0), (13, 1.07, 1.9, 0), (24, 1.0, 3.2, 0), (8, 1.0, 1.9, 1)):
        nome = f"bloco {bloco * resc:.1f}px blur {blur}"
        falsa_pixelart(orig.to_array(), bloco, resc, blur).save(img)
        sp = trace(img, bg="auto")
        pares = {(a, b) for ra, rb in zip(orig.grid, sp.grid) for a, b in zip(ra, rb)}
        # o corte mediano devolvia 11 cores: o contorno saia em varios verdes
        checa(len(orig.palette) <= len(sp.palette) <= len(orig.palette) + extra,
              f"{nome}: {len(sp.palette) - 1} cores para as 4 do original")
        checa(len(pares) == len(sp.palette), f"{nome}: nenhum simbolo mistura duas cores do original")
        if not extra:
            pior = max(np.linalg.norm(oklab(sp.palette[b][:3]) - oklab(orig.palette[a][:3]))
                       for a, b in pares if a != ".")
            checa(pior < 0.06, f"{nome}: as cores sao as do original ({pior:.3f})")

    arte = sprite_ruidoso(24)
    falsa_pixelart(arte, 13, 1.07).save(img)
    sp = trace(img, colors=3, bg="auto")
    reais = oklab(np.unique(arte[arte[:, :, 3] > 0][:, :3], axis=0))
    longe = [np.linalg.norm(reais - oklab(c[:3]), axis=1).min() for c in sp.palette.values() if c[3]]
    checa(len(longe) == 3 and max(longe) < 0.06, "--colors 3 escolhe 3 das 5 cores, sem inventar mistura")

    print("\ntrace e new nao apagam um .sprite sem --force")
    saida = tmp / "editado.sprite"
    saida.write_text(CABECA + "@o@\n", newline="\n")
    antes = saida.read_bytes()
    r = cli("trace", img, "-o", saida)
    checa(r.returncode == 1 and "--force" in r.stderr and "Traceback" not in r.stderr
          and saida.read_bytes() == antes, "recusa, diz como forcar e nao toca no arquivo")
    r = cli("trace", img, "--colors", 3, "--bg", "auto", "-o", saida, "--force")
    checa(r.returncode == 0 and Sprite.load(saida).width == 24, "--force sobrescreve")
    checa("5 tons" in r.stderr, "avisa quantos tons o desenho tem quando --colors corta")
    (tmp / "falsa.sprite").write_text(CABECA + "@o@\n")
    checa(cli("trace", img).returncode == 1 and Sprite.load(tmp / "falsa.sprite").width == 3,
          "sem -o, o arquivo ao lado da imagem tambem fica protegido")
    (tmp / "falsa.sprite").unlink()

    saida.write_bytes(antes)
    r = cli("new", 4, 4, "-o", saida)
    checa(r.returncode == 1 and "--force" in r.stderr and saida.read_bytes() == antes,
          "new tambem recusa e nao toca no desenho")
    r = cli("new", 4, 2, "-o", saida, "--force")
    checa(r.returncode == 0 and Sprite.load(saida).grid == ["...."] * 2, "new --force recomeca em branco")
    checa(cli("new", 4, 2, "-o", tmp / "inedito.sprite").returncode == 0, "new em arquivo novo nao pede --force")


def grade_torta(arr, passos_x, passos_y, fundo, blur=1.2):
    """Amplia com blocos de tamanho variado, como a IA faz de verdade."""
    a = arr[:, :, 3:4] / 255.0
    flat = arr[:, :, :3] * a + np.array(fundo, float) * (1 - a)
    big = np.repeat(np.repeat(flat, passos_y, axis=0), passos_x, axis=1)
    return Image.fromarray(big.astype(np.uint8), "RGB").filter(ImageFilter.GaussianBlur(blur))


def teste_imagem_real(tmp: Path):
    print("\ndefeitos vistos em imagens reais de IA")
    rng = np.random.default_rng(5)
    img = tmp / "torta.png"
    arte = sprite_ruidoso(24)
    alvo = arte[:, :, 3] > 0
    for nome, passos in (("blocos de 21 a 27px ao acaso", rng.integers(21, 28, (2, 24))),
                         ("blocos de 27px que viram 23px", np.array([[27] * 12 + [23] * 12] * 2))):
        # fundo azul: o sprite tem branco na beirada, que num fundo claro sai junto
        grade_torta(arte, *passos, (90, 140, 200)).save(img)
        a = trace(img, bg="auto").to_array()
        certo = a.shape == arte.shape and (np.abs(a[alvo].astype(int) - arte[alvo]).max(axis=1) < 24).mean()
        checa(certo == 1, f"{nome}: a grade acompanha ({certo * 100:.0f}% dos pixels certos)")

    slime = Sprite.load(RAIZ / "exemplos" / "slime.sprite")
    falsa_pixelart(slime.to_array(), 13, 1.07).save(img)
    for c, r in ((16, 16), (17, 15), (20, 11), (16, None), (None, 16)):
        sp = trace(img, cols=c, rows=r)
        checa((c or sp.width, r or sp.height) == (sp.width, sp.height), f"--cols {c} --rows {r} e obedecido")
    checa(trace(img, cols=16, rows=16, bg="auto").to_array().shape == (16, 16, 4)
          and len(trace(img, cols=16, rows=16, bg="auto").palette) == 5, "--cols e --rows dao o mesmo desenho")

    # os eixos discordavam no tamanho do bloco e uma coroa saiu 58x44, esticada
    folga = np.pad(slime.to_array(), ((4, 4), (4, 4), (0, 0)))
    ruins = []
    for a, semente, menor, maior in ((folga, 8, 20, 30), (folga, 8, 18, 33), (arte, 4, 20, 30),
                                     (arte, 11, 18, 33), (arte, 13, 18, 33), (arte, 20, 18, 33), (arte, 25, 18, 33)):
        passos = np.random.default_rng(semente).integers(menor, maior, (2, 24))
        xs, ys, bloco = find_grid(np.array(grade_torta(a, *passos, (0, 0, 60)).convert("RGBA")))
        if max(abs(len(xs) - 25), abs(len(ys) - 25)) > 1 or bloco[0] != bloco[1]:
            ruins.append((semente, len(xs) - 1, len(ys) - 1))
    checa(not ruins, f"bloco que varia muito nao sai esticado {ruins or ''}")
    xs, ys, _ = find_grid(np.array(grade_torta(slime.to_array(), [14] * 16, [20] * 16, (240, 240, 240)).convert("RGBA")))
    checa((len(xs), len(ys)) == (17, 17), "bloco retangular de verdade continua retangular")

    # a distancia entre vizinhas so desempata: com os eixos de acordo, vale a FFT
    passos = np.random.default_rng(11).integers(20, 30, (2, 24))  # aqui as duas medidas diferem
    reta = np.array(grade_torta(arte, *passos, (0, 0, 60)).convert("RGBA"))
    cinza = reta[:, :, :3].mean(axis=2)
    medida = min(detect_cell_size(cinza, 0), detect_cell_size(cinza, 1))
    checa(find_grid(reta)[2] == (medida, medida), "com os eixos de acordo, quem mede e a FFT")

    # contorno (28, 20, 26) em fundo preto: a tolerancia fixa de 52 apagava
    noite = Sprite(slime.grid, {**slime.palette, "@": (28, 20, 26, 255)})
    vazio = [[c == "." for c in r] for r in slime.grid]
    grade_torta(noite.to_array(), [13] * 16, [13] * 16, (0, 0, 0)).save(img)
    sp = trace(img, bg="auto")
    checa([[c == "." for c in r] for r in sp.grid] == vazio, "fundo preto nao leva o contorno escuro")
    # contorno (8, 0, 0): quase invisivel, e a coroa perdia ele inteiro
    noite.palette["@"] = (8, 0, 0, 255)
    grade_torta(noite.to_array(), [13] * 16, [13] * 16, (0, 0, 0)).save(img)
    sp = trace(img, bg="auto")
    checa([[c == "." for c in r] for r in sp.grid] == vazio, "contorno quase da cor do fundo fica")
    # a mesma cor pode ser so uma quina misturada, solta: essa e fundo
    linhas = np.arange(9) * 10
    cena = np.zeros((80, 80, 4), np.uint8)
    cena[:, :, 3] = 255
    cena[20:60, 20:60, 0] = 8
    cena[30:50, 30:50, 0] = 200
    cena[22:58, 24, 0] = 0  # fiapo de preto puro dentro do contorno
    cena[60:70, 70:80, 0] = np.arange(10) * 1.6
    fundo = border_flood(downsample(cena, linhas, linhas), cena, linhas, linhas)
    checa(fundo[6, 7], "quina misturada com o fundo sai junto com ele")
    checa(not fundo[2:6, 2:6].any() and fundo.sum() == 64 - 16, "contorno com um fiapo preto nao abre buraco")
    # contorno preto puro, a mesma cor que fica escondida no transparente
    noite.palette["@"] = (0, 0, 0, 255)
    limpo = np.kron(noite.to_array(), np.ones((13, 13, 1), np.uint8))
    Image.fromarray(limpo, "RGBA").save(img)
    sp = trace(img, bg="auto")
    checa([[c == "." for c in r] for r in sp.grid] == vazio, "imagem ja transparente com --bg auto fica inteira")

    meio = np.zeros((20, 20, 4), np.uint8)
    meio[:] = (255, 214, 95, 255)
    meio[:, :11] = (35, 15, 17, 255)
    meio = np.array(Image.fromarray(meio, "RGBA").filter(ImageFilter.GaussianBlur(2)))
    checa(np.abs(cell_color(meio) - (35, 15, 17, 255)).max() < 24, "bloco cortado ao meio fica com a cor do lado maior")

    # 20 cores bem separadas: o limite padrao de 12 trocava rosa por laranja
    cubo = [(r, g, b, 255) for r in (0, 120, 240) for g in (0, 120, 240) for b in (0, 120, 240)][:20]
    muitas = np.zeros((14, 14, 4), np.uint8)
    muitas[2:12, 2:12] = np.array([cubo[(x // 2 + 5 * (y // 2)) % 20] for y in range(10) for x in range(10)]).reshape(10, 10, 4)
    grade_torta(muitas, [16] * 14, [16] * 14, (255, 255, 255)).save(img)
    checa(len(trace(img, bg="auto").palette) - 1 == 20, "sem --colors, saem todas as cores do desenho")


def imagem_lisa(largura=1000, altura=1400):
    """Ilustracao comum: curvas suavizadas, degrade e tracos finos, sem bloco nenhum."""
    img = Image.new("RGB", (largura * 2, altura * 2), (120, 160, 220))
    d = ImageDraw.Draw(img)
    for k in range(9):  # contornos fortes fora do passo da grade: e neles que o encaixe se agarrava
        y = 90 + k * 307
        d.ellipse((200 + 60 * k, y, 1500 + 40 * k, y + 260), fill=(250 - 20 * k, 90 + 15 * k, 60), outline=(20, 10, 30), width=14)
    return img.resize((largura, altura), Image.LANCZOS)


def teste_imagem_lisa(tmp: Path):
    print("\nimagem lisa (--smooth)")
    img = tmp / "lisa.png"
    lisa = imagem_lisa()
    lisa.save(img)
    arr = np.array(lisa.convert("RGBA"))

    def fuga(linhas, lado, n):
        """quanto a pior linha da grade saiu do lugar, em celulas"""
        return np.abs(linhas - np.arange(n + 1) * lado / n).max() / (lado / n)

    for c, r in ((48, 67), (100, 140), (143, 200)):
        xs, ys, _ = find_grid(arr, c, r, True)
        checa(len(xs) == c + 1 and len(ys) == r + 1 and fuga(xs, 1000, c) < 0.15 and fuga(ys, 1400, r) < 0.15,
              f"{c}x{r}: a grade fica reta")
    checa(fuga(find_grid(arr, 100, 140)[1], 1400, 140) > 0.5, "sem a opcao, a mesma imagem entorta a grade")

    def tamanho(**k):
        sp = trace(img, **k)
        return sp.width, sp.height

    checa(tamanho(smooth=True, cols=50) == (50, 70), "so --cols mantem a proporcao")
    checa(tamanho(smooth=True, rows=70) == (50, 70), "so --rows mantem a proporcao")
    checa(tamanho(smooth=True) == (46, 64), "sem tamanho, 64 no lado maior")
    checa(tamanho(smooth=True, cols=40, rows=40) == (40, 40), "os dois juntos sao obedecidos")
    lisa.transpose(Image.ROTATE_90).save(img)
    checa(tamanho(smooth=True) == (64, 46), "deitada, o lado maior e a largura")
    lisa.resize((30, 20)).save(img)
    checa(tamanho(smooth=True) == (30, 20), "imagem menor que 64 nao e ampliada")
    checa(da_erro(lambda p: trace(p, cols=31, rows=20), img, "maior que a imagem")
          and da_erro(lambda p: trace(p, rows=21, smooth=True), img, "maior que a imagem"),
          "grade maior que a imagem explica o erro em vez de quebrar")

    lisa.save(img)
    r = cli("trace", str(img), "--smooth", "--cols", "24", "-o", str(tmp / "lisa.sprite"))
    checa(r.returncode == 0 and Sprite.load(tmp / "lisa.sprite").width == 24 and "bloco detectado" not in r.stderr,
          "a opcao funciona na linha de comando")
    # 1 px de bloco: num sprite em tamanho real esta certo, numa ilustracao e sinal de imagem lisa
    grande = tmp / "grande.png"
    pequena = tmp / "pequena.png"
    bola = Image.new("RGB", (1200, 1200), (236, 240, 244))
    ImageDraw.Draw(bola).ellipse((210, 170, 950, 1010), fill=(224, 52, 48), outline=(20, 10, 30), width=9)
    bola.resize((600, 600), Image.LANCZOS).save(grande)
    Sprite.load(RAIZ / "exemplos" / "slime.sprite").to_image(1).save(pequena)
    r = cli("trace", str(grande), "-o", str(tmp / "g.sprite"))
    sp = Sprite.load(tmp / "g.sprite")
    checa((sp.width, sp.height) == (64, 64) and "imagem lisa, em 64x64" in r.stderr and "bloco detectado" not in r.stderr,
          "imagem sem bloco nenhum e tratada como lisa, com aviso")
    sp = trace(grande, cols=48)
    checa((sp.width, sp.height) == (48, 48), "sem bloco e so com --cols, a altura segue a proporcao")
    r = cli("trace", str(pequena), "-o", str(tmp / "p.sprite"))
    checa(Sprite.load(tmp / "p.sprite").width == 16 and "imagem lisa" not in r.stderr, "sprite em tamanho real nao e tratado como imagem lisa")
    arr = np.array(Image.open(grande).convert("RGBA"))
    checa(choose_grid(arr, smooth=False)[3] is False and len(choose_grid(arr, smooth=False)[0]) == 601, "--no-smooth obriga a medir")
    checa(choose_grid(arr, 400, 400)[3] is False, "com o tamanho dado, nao ha o que adivinhar")


def teste_franja(tmp: Path):
    print("\nfranja do recorte em imagem lisa")
    # contorno fino e borrado, fora do passo da grade, como sai da IA
    def desenha(fundo, corpo, contorno, blur=1.0):
        img = Image.new("RGB", (256, 256), fundo)
        d = ImageDraw.Draw(img)
        d.ellipse((41, 30, 214, 225), fill=corpo, outline=contorno, width=5)
        d.rectangle((117, 90, 139, 113), fill=fundo)  # vao no meio do desenho
        return img.filter(ImageFilter.GaussianBlur(blur))

    def sobras(sp, corpo, contorno):
        """Pixels que nao sao do corpo, do contorno nem do encontro dos dois."""
        a = sp.to_array().reshape(-1, 4)
        a = a[a[:, 3] > 0][:, :3].astype(float)
        p, d = np.array(corpo, float), np.subtract(contorno, corpo).astype(float)
        t = ((a - p) @ d / max(d @ d, 1)).clip(0, 1)
        return int((np.linalg.norm(a - p - t[:, None] * d, axis=1) > 60).sum())

    casos = {"magenta": ((255, 0, 255), (150, 160, 175), (10, 8, 12)), "cinza claro": ((205, 205, 208), (40, 120, 60), (8, 10, 8)),
             "branco": ((255, 255, 255), (200, 60, 40), (30, 10, 10)), "sem contorno": ((255, 0, 255), (240, 200, 60), (240, 200, 60))}
    for nome, (fundo, corpo, contorno) in casos.items():
        arq = tmp / "franja.png"
        desenha(fundo, corpo, contorno).save(arq)
        sp = trace(arq, 64, 64, bg="#%02x%02x%02x" % fundo, smooth=True)
        n = sum(c != "." for r in sp.grid for c in r)
        certo = np.pi * 174 * 196 / 4 / 16 - 23 * 24 / 16
        checa(sobras(sp, corpo, contorno) == 0 and abs(n / certo - 1) < 0.03,
              f"fundo {nome}: nenhuma mistura sobra, e o desenho nao encolhe")
    checa(all(sp.grid[y][x] == "." for y in range(23, 28) for x in range(30, 34)), "a cor pedida sai tambem do vao no meio")

    # a franja so some se for mistura: quem tem a cor propria fica
    img = Image.new("RGB", (256, 256), (205, 205, 208))
    d = ImageDraw.Draw(img)
    d.rectangle((64, 64, 191, 191), fill=(20, 20, 24))
    for x in range(64, 192, 16):
        d.rectangle((x, 64, x + 7, 67), fill=(220, 60, 200))   # enfeite na beirada
    img.save(tmp / "enfeite.png")
    a = trace(tmp / "enfeite.png", 64, 64, bg="auto", smooth=True).to_array()
    checa((a[16, 16:48:4] == [220, 60, 200, 255]).all() and (a[:, :, 3] > 0).sum() == 32 * 32, "enfeite de outra cor na beirada nao e franja")
    prata = Image.new("RGB", (256, 256), (205, 205, 208))
    ImageDraw.Draw(prata).rectangle((64, 64, 191, 191), fill=(120, 122, 128))
    prata.save(tmp / "prata.png")
    checa((trace(tmp / "prata.png", 64, 64, bg="auto", smooth=True).to_array()[:, :, 3] > 0).sum() == 32 * 32,
          "desenho cinza sem contorno em fundo cinza fica inteiro")
    transp = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    ImageDraw.Draw(transp).rectangle((64, 64, 191, 191), fill=(170, 170, 170, 255), outline=(50, 50, 50, 255), width=4)
    transp.save(tmp / "transp.png")
    checa((trace(tmp / "transp.png", 64, 64, bg="auto", smooth=True).to_array()[:, :, 3] > 0).sum() == 32 * 32,
          "fundo ja transparente nao tem franja, mesmo com preto escondido nele")

    # celulas de 4 px numa linha: fundo, mistura e desenho
    def linha(*cores, dentro=None):
        small = np.array([[(*c, 255) for c in cores]], np.uint8)
        arr = np.kron(small, np.ones((4, 4, 1), np.uint8))
        if dentro:
            arr[:, 4:5, :3] = dentro
        mask = np.zeros((1, len(cores)), bool)
        mask[0, 0] = True
        drop_halo(small, mask, arr, np.arange(len(cores) + 1) * 4, np.array([0, 4]))
        return mask[0].tolist(), small[0, :, :3].tolist()
    f, d = (255, 0, 255), (20, 180, 40)
    mix = lambda t: tuple(round(a + t * (b - a)) for a, b in zip(f, d))
    checa(linha(f, mix(0.4), d, d)[0] == [True, True, False, False], "mistura com mais fundo que desenho sai")
    checa(linha(f, mix(0.6), d, d) == ([True, False, False, False], [list(f), list(d), list(d), list(d)]),
          "mistura com mais desenho que fundo fica com a cor do desenho")
    pele = (200, 180, 60)
    m, c = linha(f, (112, 0, 112), pele, pele, dentro=(0, 0, 0))
    checa(not m[2] and (m[1] or c[1] == [0, 0, 0]), "contorno mais fino que o bloco e achado dentro dele")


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


DB16 = ("140c1c 442434 30346d 4e4a4e 854c30 346524 d04648 757161 "
        "597dce d27d2c 8595a1 6daa2c d2aa99 6dc2ca dad45e deeed6").split()


def grava_gpl(caminho: Path, cores: list[str], cabecalho="", alfa="") -> Path:
    linhas = [" ".join(f"{int(c[i:i + 2], 16):3d}" for i in (0, 2, 4)) + f"{alfa}\tcor {c}"
              for c in cores]
    caminho.write_text(f"GIMP Palette\nName: teste\n{cabecalho}Columns: 4\n#\n"
                       + "\n".join(linhas) + "\n", encoding="utf-8")
    return caminho


def da_erro(funcao, arg, trecho: str) -> bool:
    try:
        funcao(arg)
    except ValueError as e:
        return trecho in str(e)
    return False


def cli(*args) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(RAIZ / "sprite.py"), *map(str, args)],
                          capture_output=True, text=True)


def teste_arquivo_de_paleta(tmp: Path):
    print("\nleitura da paleta")
    esperado = {tuple(bytes.fromhex(c)) + (255,) for c in DB16}
    gpl = load_palette(grava_gpl(tmp / "db16.gpl", DB16))
    checa(set(gpl.values()) == esperado, ".gpl com cabecalho, comentario e nome de cor")

    (tmp / "db16.hex").write_text("\n".join(["#" + DB16[0]] + DB16[1:]) + "\n\n")
    checa(load_palette(tmp / "db16.hex") == gpl, ".hex com e sem # da a mesma paleta")

    slime = Sprite.load(RAIZ / "exemplos" / "slime.sprite")
    checa(load_palette(RAIZ / "exemplos" / "slime.sprite")
          == {s: c for s, c in slime.palette.items() if s != "."},
          ".sprite mantem os simbolos e ignora o transparente")

    ase = grava_gpl(tmp / "ase.gpl", DB16, "Channels: RGBA\n", " 255")
    ase.write_text(ase.read_text() + "  1   2   3   0\ttransparente\n")
    checa(load_palette(ase) == gpl, ".gpl do Aseprite: entrada transparente nao vira cor")

    lum = [0.2126 * r + 0.7152 * g + 0.0722 * b for r, g, b, _ in gpl.values()]
    checa(lum == sorted(lum) and [RAMP.index(s) for s in gpl] == sorted(map(RAMP.index, gpl)),
          "simbolos seguem a rampa escuro -> claro")

    (tmp / "ruim.gpl").write_text("GIMP Palette\n10 20 30\n10 2O 30\n")
    checa(da_erro(load_palette, tmp / "ruim.gpl", "linha 3"), "linha com erro de digitacao diz qual linha")
    (tmp / "vazia.hex").write_text("\n")
    checa(da_erro(load_palette, tmp / "vazia.hex", "nenhuma cor"), "paleta vazia da erro")
    checa(da_erro(load_palette, tmp / "p.txt", ".gpl"), "extensao desconhecida diz o que aceita")

    # ";" ja esteve na rampa: o sprite era salvo e nao abria mais
    grandes = [f"{i * 3:02x}{255 - i * 3:02x}{i * 2:02x}" for i in range(64)]
    pal = load_palette(grava_gpl(tmp / "g64.gpl", grandes))
    checa(len(pal) == 64, "paleta de 64 cores tem um simbolo para cada")
    for nome, rampa in (("RAMP", RAMP), ("RAMP_LONG", RAMP_LONG)):
        cores = {s: (i, i, i, 255) for i, s in enumerate(rampa)}
        sp = Sprite([rampa], {".": (0, 0, 0, 0), **cores})
        try:
            volta = Sprite.loads(sp.dumps())
        except ValueError:
            volta = Sprite([], {})
        checa(len(cores) == len(rampa) and volta.grid == sp.grid and volta.palette == sp.palette,
              f"{nome}: todo simbolo sobrevive a salvar e reabrir")


def teste_cor_mais_proxima():
    print("\ncor mais proxima na DB16")
    rgb = [tuple(bytes.fromhex(c)) for c in DB16]
    # cada caso derruba uma alternativa que parece equivalente
    casos = [("4ade80", "6daa2c", "verde do slime (RGB da ciano, OKLab puro da amarelo)"),
             ("00ff00", "6daa2c", "verde puro (OKLab puro da amarelo)"),
             ("00ffff", "6dc2ca", "ciano puro (OKLab puro da quase branco)"),
             ("14301f", "442434", "contorno escuro (croma com peso 2 da cinza medio)")]
    for cor, esperada, nome in casos:
        i = nearest_colors(oklab([tuple(bytes.fromhex(cor))]), np.ones(1), oklab(rgb))[0]
        checa(DB16[i] == esperada, f"{nome}: #{cor} -> #{DB16[i]}")


def teste_paleta_travada(tmp: Path):
    print("\ntrace com paleta travada")
    orig = Sprite.load(RAIZ / "exemplos" / "slime.sprite")
    db16 = load_palette(grava_gpl(tmp / "db16.gpl", DB16))
    img = tmp / "falsa.png"

    for bloco, resc, blur in ((8, 1.0, 1.9), (13, 1.07, 1.9), (24, 1.0, 3.2)):
        falsa_pixelart(orig.to_array(), bloco, resc, blur).save(img)
        sp = trace(img, bg="auto", palette=load_palette(RAIZ / "exemplos" / "slime.sprite"))
        iguais = sum(a == b for ra, rb in zip(orig.grid, sp.grid) for a, b in zip(ra, rb))
        checa(iguais >= 254 and len(sp.grid) == 16,
              f"bloco {bloco * resc:.1f}px: a propria paleta devolve o desenho ({iguais}/256)")

    falsa_pixelart(orig.to_array(), 13, 1.07).save(img)
    sp = trace(img, bg="auto", palette=db16)
    cores_de = {s: {sp.palette[b] for ra, rb in zip(orig.grid, sp.grid)
                    for a, b in zip(ra, rb) if a == s} for s in orig.palette}
    checa(set(sp.palette.values()) <= set(db16.values()) | {(0, 0, 0, 0)},
          "so saem cores da paleta")
    checa(cores_de["o"] == {(0x6d, 0xaa, 0x2c, 255)}, "verde do slime continua verde na DB16")
    # essa cor cai na fronteira entre tres entradas da DB16: mapeando pixel a
    # pixel, o contorno saia com as tres misturadas
    checa(len(cores_de["@"]) == 1, "contorno sai numa cor so, sem manchar")

    # sombra e corpo caem no mesmo verde: cada um guarda o seu simbolo
    simbolos = {s: {b for ra, rb in zip(orig.grid, sp.grid)
                    for a, b in zip(ra, rb) if a == s} for s in "To"}
    checa(len(simbolos["T"]) == len(simbolos["o"]) == 1 and simbolos["T"] != simbolos["o"]
          and cores_de["T"] == cores_de["o"], "tons que colidem ficam em simbolos separados")
    sombra = simbolos["T"].pop()
    texto = "\n".join(sombra + "  #346524" if ln.startswith(sombra + "  #") else ln
                      for ln in sp.dumps().splitlines())
    editado = Sprite.loads(texto).to_array()
    alvo = np.array([[c == "T" for c in linha] for linha in orig.grid])
    checa(((editado[:, :, :3] == (0x34, 0x65, 0x24)).all(axis=2) == alvo).all(),
          "trocar uma linha da paleta traz a sombra de volta")

    falsa_pixelart(sprite_ruidoso(24), 13, 1.07).save(tmp / "outro.png")
    outro = trace(tmp / "outro.png", bg="auto", palette=db16)
    checa(all(db16[s] == c for x in (sp, outro) for s, c in x.palette.items() if s in db16)
          and {c for c in outro.palette.values() if c[3]}
          == {c for s, c in outro.palette.items() if s in db16},
          "mesmo simbolo e mesma cor em sprites diferentes")

    print("\n--colors com paleta travada")
    duas = load_palette(grava_gpl(tmp / "duas.gpl", ["140c1c", "6daa2c"]))
    sp = trace(img, colors=12, bg="auto", palette=duas)
    checa({c for c in sp.palette.values() if c[3]} == set(duas.values()),
          "paleta menor que --colors: usa o que a paleta tem")
    for n in (1, 2, 3):
        sp = trace(tmp / "outro.png", colors=n, bg="auto", palette=db16)
        checa(len(sp.palette) - 1 == n, f"--colors {n} limita os simbolos usados")

    saida = tmp / "cli.sprite"
    r = cli("trace", img, "--bg", "auto", "--palette", tmp / "db16.gpl", "-o", saida)
    checa(r.returncode == 0 and "aviso:" in r.stderr
          and set(Sprite.load(saida).palette.values()) <= set(db16.values()) | {(0, 0, 0, 0)},
          "a flag --palette funciona pela linha de comando e avisa a colisao")


CABECA = "@palette\n@ #000000\no #00ff00 ; corpo\n@grid\n"


def move(linhas: list[str], *movimentos: str):
    return pose(linhas, [parse_move(m) for m in movimentos])


def teste_simetria(tmp: Path):
    print("\nsimetria")
    par = Sprite.loads("@mirror even\n" + CABECA + ".@o\n@oo\n")
    checa(par.grid == [".@oo@.", "@oooo@"], "even: 3 colunas viram 6")
    impar = Sprite.loads("@mirror odd\n" + CABECA + ".@o\n@oo\n")
    checa(impar.grid == [".@o@.", "@ooo@"], "odd: a coluna do meio nao se repete")
    for sp in (par, impar):
        volta = Sprite.loads(sp.dumps())
        checa(".@o\n@oo\n" in sp.dumps() and volta.grid == sp.grid,
              f"largura {sp.width}: salva so a metade e reabre igual")
    par.grid[0] = "@@oo@."
    checa("@mirror" not in par.dumps() and Sprite.loads(par.dumps()).grid == par.grid,
          "simetria quebrada no codigo salva a grade inteira, sem perder pixel")
    checa(da_erro(Sprite.loads, "@mirror sim\n" + CABECA + "@\n", "even ou odd"),
          "@mirror com valor errado diz o que aceita")

    torto = tmp / "torto.sprite"
    torto.write_text(CABECA + "@oo.\n@@o.\n")
    cli("mirror", torto, "-o", tmp / "esq.sprite")
    cli("mirror", torto, "--side", "right", "-o", tmp / "dir.sprite")
    cli("mirror", tmp / "esq.sprite", "--off", "-o", tmp / "inteiro.sprite")
    checa(Sprite.load(tmp / "esq.sprite").grid == ["@oo@", "@@@@"], "mirror copia a esquerda")
    checa(Sprite.load(tmp / "dir.sprite").grid == [".oo.", ".oo."], "mirror --side right copia a direita")
    checa("@oo@\n@@@@\n" in (tmp / "inteiro.sprite").read_text(), "mirror --off abre a grade inteira")
    checa("; 5 px, corpo" not in Sprite.load(torto).dumps()
          and ", corpo\n" in Sprite.load(tmp / "inteiro.sprite").dumps(),
          "comentario da paleta sobrevive a salvar duas vezes")
    novo = cli("new", 5, 1, "--mirror", "--palette", torto).stdout
    checa("@mirror  odd" in novo and novo.endswith("@grid\n...\n") and "o  #00ff00" in novo,
          "new --mirror --palette comeca com meia grade e as cores do jogo")


def teste_deslocamento():
    print("\ndeslocamento da grade")
    corpo = ["....", ".@@.", ".oo.", ".o@.", "@@@@"]
    checa(move(corpo, "y0-2:0,1")[0] == ["....", "....", ".@@.", ".oo.", "@@@@"],
          "faixa que desce achata: some a linha onde ela chega, o pe nao mexe")
    checa(move(corpo, "y0-2:0,-1")[0] == [".@@.", ".oo.", ".oo.", ".o@.", "@@@@"],
          "faixa que sobe estica: repete a linha da emenda")
    checa(move(["@oo@"], "x0-1:-1,0")[0] == ["ooo@"], "de lado vale a mesma regra")
    checa(move(["oooo", "oooo", ".@.@", ".@.@"], "x0-3y2-3:0,-1")[0]
          == ["oooo", ".@.@", ".@.@", "...."], "caixa de ponta a ponta conta como faixa")
    checa(move(["oooo", "oooo", "@.@o", "@.@o"], "x0-2y2-3:0,-1")[0]
          == ["oooo", "@o@o", "@.@o", "...o"], "pedaco menor passa por cima sem abrir buraco")
    checa(move(corpo, "*:0,-2") == ([".oo.", ".o@.", "@@@@", "....", "...."], 2),
          "o que sai da grade e contado")
    checa(move(corpo, "y1:1,0")[0][1] == "..@@", "uma linha so, sem deixar rastro no lugar antigo")


def teste_anim(tmp: Path):
    print("\n@anim no arquivo")
    slime = RAIZ / "exemplos" / "slime.sprite"
    texto = slime.read_text() + ("@anim  andar  12  once  air\n2  y0-3:0,1  *:1,0  ; passo\n\n1\n"
                                 "@anim  outra  8\n1\n")
    sp = Sprite.loads(texto)
    a = sp.anims[0]
    checa((a.name, a.fps, a.loop, a.air, [f.hold for f in a.frames]) == ("andar", 12, False, True, [2, 1]),
          "cabecalho e duracoes")
    checa(sp.grid == Sprite.load(slime).grid, "a grade termina onde a @anim comeca")
    checa(sp.dumps().endswith(texto[texto.index("@anim"):].replace("\n\n", "\n")),
          "salvar escreve a animacao igual, com o comentario")

    for linha, trecho in (("1 y0-16:0,1", "sai da grade"), ("1 y3-1:0,1", "sai da grade"),
                          ("y0-3:0,1", "duracao"), ("1 linha3:0,1", "nao entendi"),
                          ("", "sem nenhum quadro"), ("1\n@anim x\n1", "duas vezes")):
        checa(da_erro(Sprite.loads, slime.read_text() + "@anim x\n" + linha + "\n", trecho),
              f"erro claro para {linha!r}: {trecho}")

    base = Sprite.load(slime)
    quadros = [pose(base.grid, f.moves) for f in preset("parado", base.grid).frames]
    parado = [q for q, _ in quadros]
    checa(parado[0] == base.grid and parado[1][9:] == base.grid[9:] and parado[1] != base.grid,
          "parado: o corpo desce e o pe fica")
    checa([r for r in parado[1] if "@@oooo@@" in r] == base.grid[6:8], "parado: os olhos continuam inteiros")
    checa(all(n == 0 for nome in ("parado", "flutuar", "dano")
              for f in preset(nome, base.grid).frames for n in [pose(base.grid, f.moves)[1]]),
          "nenhuma animacao pronta corta o desenho")
    for nome in ("flutuar", "dano"):
        checa(da_erro(lambda n: preset(n, ["@@"] * 6), nome, "pad"), f"{nome} sem folga manda usar o pad")

    # corrigir um pixel no desenho tem que valer para todos os quadros
    sp = Sprite.load(RAIZ / "exemplos" / "slime_animado.sprite")
    n = [sum(r.count(":") for r in q.grid) for a in sp.anims for q in sp.frames(a)]
    sp.grid[10] = sp.grid[10].replace("::", "oo")
    m = [sum(r.count(":") for r in q.grid) for a in sp.anims for q in sp.frames(a)]
    checa(all(x - y == 2 for x, y in zip(n, m)), "corrigir a grade corrige todos os quadros")

    sp = Sprite.load(RAIZ / "exemplos" / "slime_animado.sprite")
    antes = [q.grid for a in sp.anims for q in sp.frames(a)]
    sp.pad(left=2, top=3, right=1, bottom=4)
    depois = [q.grid for a in Sprite.loads(sp.dumps()).anims for q in sp.frames(a)]
    checa(depois == [["." * 19] * 3 + [".." + r + "." for r in g] + ["." * 19] * 4 for g in antes],
          "pad da folga e renumera as animacoes")

    # o comando so acrescenta: o texto escrito a mao nao pode mudar
    for fim in ("\n", "\r\n"):
        arq = tmp / "mao.sprite"
        antes = CABECA.replace("corpo", "corpo do bicho")
        antes = (antes + "\n".join(Sprite.load(slime).grid).replace("T", "o").replace(":", "o")
                 ).replace("\n", fim)
        arq.write_bytes(antes.encode())
        r = cli("anim", arq, "parado")
        depois = arq.read_bytes().decode()
        checa(r.returncode == 0 and depois == antes + fim + fim.join(["@anim  parado  8", "4", "4  y0-8:0,1", ""]),
              f"comando anim acrescenta sem mexer no resto ({fim!r})")
    r = cli("anim", arq, "parado")
    checa(r.returncode == 1 and r.stderr.startswith("erro:") and "Traceback" not in r.stderr,
          "repetir a animacao da erro curto, sem traceback")


def teste_folha(tmp: Path):
    print("\nfolha e atlas")
    heroi = Sprite.load(RAIZ / "exemplos" / "slime_animado.sprite")
    (tmp / "moeda.sprite").write_text(CABECA + "@@@\n@o@\n@@@\n")
    moeda = Sprite.load(tmp / "moeda.sprite")

    def confere(sprites):
        save_sheet(sprites, tmp / "f.png")
        folha, dados = Image.open(tmp / "f.png"), json.loads((tmp / "f.json").read_text(encoding="utf-8"))
        recorte = {}
        for k, v in dados["frames"].items():
            q = v["frame"]
            recorte[k] = np.array(folha.crop((q["x"], q["y"], q["x"] + q["w"], q["y"] + q["h"])))
        return folha, dados, recorte

    folha, dados, recorte = confere({"slime": heroi})
    esperado = {f"{a.name}_{i}": q.to_array() for a in heroi.anims for i, q in enumerate(heroi.frames(a))}
    checa(recorte.keys() == esperado.keys()
          and all((recorte[k] == esperado[k]).all() for k in esperado), "cada quadro do atlas e o quadro certo")
    checa(dados["cell"] == [16, 22] and folha.size == (5 * 16, 2 * 22), "uma animacao por linha, celulas iguais")
    checa([(a["name"], a["row"], a["frames"], a["hold"], a["air"]) for a in dados["animations"]]
          == [("parado", 0, 2, [4, 4], False), ("pulo", 1, 5, [2, 1, 2, 1, 2], True)],
          "tabela com linha, quadros e duracoes")
    checa(dados["frames"]["pulo_0"]["duration"] == 250, "duracao em milissegundos no atlas")

    folha, dados, recorte = confere({"slime": heroi, "moeda": moeda, "outra": moeda})
    checa({"slime_pulo_4", "moeda", "outra"} <= recorte.keys() and (recorte["outra"] == moeda.to_array()).all(),
          "varios arquivos: nome do arquivo na frente, parados embaixo")
    q = dados["frames"]["outra"]["frame"]
    checa((q["y"] + q["h"], q["x"]) == (3 * 22, 16 + 6), "sprite menor pisa no chao da celula, no centro")
    checa(np.array(folha)[:, :, 3].sum() == sum(r[:, :, 3].astype(int).sum() for r in recorte.values()),
          "nada desenhado fora dos quadros")
    checa(da_erro(lambda s: save_sheet(s, tmp / "f.png"),
                  {"a": Sprite.loads(CABECA + "@\n@anim b\n1\n"), "a_b_0": moeda}, "dois quadros"),
          "nome repetido no atlas da erro")

    r = cli("sheet", str(tmp / "moe*.sprite"), "-o", tmp / "g.png")
    checa(r.returncode == 0 and list(json.loads((tmp / "g.json").read_text())["frames"]) == ["moeda"],
          "o comando sheet expande * sozinho (o PowerShell nao expande)")

    print("\nSpriteFrames do Godot")
    tres = tmp / "h.tres"
    save_sheet({"slime": heroi, "moeda": moeda}, tmp / "h.png")
    texto, dados = tres.read_text(encoding="utf-8"), json.loads((tmp / "h.json").read_text(encoding="utf-8"))
    corte = {i: tuple(map(int, r.split(", "))) for i, r in
             re.findall(r'id="(\w+)"\]\natlas = .*\nregion = Rect2\((.*)\)', texto)}
    lido = {}
    for quadros, laco, nome, fps in re.findall(r'"frames": \[(.*?)\],\n"loop": (\w+),\n"name": &"(.*?)",\n"speed": (.*?)\n', texto, re.S):
        lido[nome] = (float(fps), laco == "true", [(float(t), corte[c]) for t, c in
                      re.findall(r'"duration": (.*?),\n"texture": SubResource\("(\w+)"\)', quadros)])
    checa(lido == {"slime_parado": (8, True, [(4, (0, 0, 16, 22)), (4, (16, 0, 16, 22))]),
                   "slime_pulo": (8, True, [(h, (i * 16, 22, 16, 22)) for i, h in enumerate((2, 1, 2, 1, 2))]),
                   "moeda": (1, False, [(1, (0, 44, 16, 22))])}, "animacoes, tempos e recortes; parado vira 1 quadro")
    checa('path="h.png"' in texto, "a folha e achada pelo caminho relativo ao .tres")

    tres.write_text(texto.replace("format=3", 'format=3 uid="uid://abc123"').replace('"speed": 8.0', '"speed": 5.0'))
    save_sheet({"slime": heroi, "moeda": moeda}, tmp / "h.png")
    checa(tres.read_text() == texto.replace("format=3", 'format=3 uid="uid://abc123"'),
          "refazer a folha mantem o uid que as cenas usam")
    alheio = '[gd_resource type="Resource" format=3]\n[resource]\nvida = 10\n'
    tres.write_text(alheio)
    antes = (tmp / "h.png").read_bytes()
    r = cli("sheet", tmp / "moeda.sprite", "-o", tmp / "h.png")
    checa(r.returncode == 1 and "--force" in r.stderr and tres.read_text() == alheio
          and (tmp / "h.png").read_bytes() == antes, ".tres de outra coisa nao e sobrescrito, nem a folha")
    r = cli("sheet", tmp / "moeda.sprite", "-o", tmp / "h.png", "--force")
    checa(r.returncode == 0 and "SpriteFrames" in tres.read_text(), "sheet --force sobrescreve")
    checa(da_erro(lambda s: save_sheet(s, tmp / "f.png"),
                  {"a": Sprite.loads(CABECA + "@\n@anim b\n1\n"), "a_b": moeda}, "Godot"),
          "duas animacoes com o mesmo nome dao erro")

    save_gif(heroi, tmp / "p.gif", "pulo", scale=3)
    gif, ok, tempos = Image.open(tmp / "p.gif"), True, []
    for i, q in enumerate(heroi.frames(heroi.anims[1])):
        gif.seek(i)
        tempos.append(gif.info["duration"])
        a, b = np.array(gif.convert("RGBA")), np.array(q.to_image(3))
        ok &= bool(((a[:, :, 3] > 0) == (b[:, :, 3] > 0)).all() and (a[b[:, :, 3] > 0] == b[b[:, :, 3] > 0]).all())
    checa(gif.n_frames == 5 and ok, "GIF tem os quadros com as cores e o fundo certos")
    checa(tempos == [250, 120, 250, 120, 250], "GIF respeita as duracoes")


def teste_interface(tmp: Path):
    print("\ninterface no navegador")
    srv = Server(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def pede(caminho, dados=None, **cab):
        cab = {"Host": f"127.0.0.1:{srv.server_port}", "X-Token": srv.token} | {k.replace("_", "-"): v for k, v in cab.items()}
        corpo = None if dados is None else json.dumps(dados).encode()
        try:
            with urllib.request.urlopen(urllib.request.Request(srv.url + caminho, corpo, cab)) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def api(acao, **dados):
        status, corpo = pede("api/" + acao, dados)
        return status, json.loads(corpo)

    # qualquer site aberto em outra aba alcanca o 127.0.0.1, e a tela grava arquivos
    novo = {"width": 2, "height": 2}
    checa(pede("api/new", novo)[0] == 200, "a tela conversa com o servidor")
    checa(pede("api/new", novo, X_Token="outro")[0] == 403 and pede("api/new", novo, X_Token="")[0] == 403,
          "pedido sem a chave da tela e recusado")
    checa(pede("api/new", novo, Host="site.com")[0] == 403 and pede("", Host="site.com")[0] == 403,
          "pedido por outro endereco e recusado, e nao recebe a chave")
    checa(srv.server_address[0] == "127.0.0.1", "so atende o proprio computador")
    checa(srv.token in pede("")[1].decode() and all(pede(f)[0] == 200 for f in ("app.js", "app.css", "view.js", "store.js", "anim.js", "create.js")),
          "a pagina e os arquivos dela abrem")
    checa(pede("../server.py")[0] == 404 and pede("..%2Fserver.py")[0] == 404, "nao entrega arquivo de fora da tela")

    # a tela nao pode dar um resultado diferente do terminal
    png = RAIZ / "exemplos" / "falsa_pixelart.png"
    foto = "data:image/png;base64," + base64.b64encode(png.read_bytes()).decode()
    st, r = api("trace", image=foto, name="slime", bg="auto")
    checa(st == 200 and r["text"] == trace(png, bg="auto", name="slime").dumps(), "trace pela tela e igual ao do terminal")
    checa([len(r["xs"]), len(r["ys"])] == [17, 17] and r["xs"] == sorted(r["xs"]) and abs(r["cell"][0] - 13.8) < 0.3,
          "a tela recebe as linhas da grade e o tamanho do bloco")
    st, r = api("trace", image=foto, name="slime", bg="auto", colors="2", cols="8", rows="8",
                palette={"name": "p.hex", "text": "000000\n4ade80\nffffff\n"})
    (tmp / "p.hex").write_text("000000\n4ade80\nffffff\n")
    igual = trace(png, 8, 8, 2, "auto", "slime", load_palette(tmp / "p.hex"))
    checa(st == 200 and r["text"] == igual.dumps(),
          "os ajustes da tela chegam ao trace")
    checa(len(r["warnings"]) > 0, "os avisos do trace aparecem na tela")
    checa(api("trace", image="data:image/png;base64,bGl4bw==", name="x")[0] == 422, "imagem quebrada da erro, nao derruba")
    st, r = api("trace", image=foto, name="x", cols="1000", rows="1000")
    checa(st == 422 and "colunas e linhas" in r["error"], "grade absurda e recusada antes de travar")
    imagem_lisa().save(tmp / "lisa.png")
    lisa = "data:image/png;base64," + base64.b64encode((tmp / "lisa.png").read_bytes()).decode()
    st, r = api("trace", image=lisa, name="lisa", cols="50", rows="", smooth=True)
    checa(st == 200 and r["size"] == [50, 70] and r["text"] == trace(tmp / "lisa.png", cols=50, name="lisa", smooth=True).dumps()
          and r["xs"] == list(range(0, 1001, 20)), "a opcao de imagem lisa chega ao trace, e as linhas voltam para a tela")
    checa(r["smooth"] is True and api("trace", image=foto, name="x")[1]["smooth"] is False, "a tela sabe se a imagem foi tratada como lisa")
    bola = "data:image/png;base64," + base64.b64encode((tmp / "grande.png").read_bytes()).decode()
    st, r = api("trace", image=bola, name="bola", smooth=None)
    checa(st == 200 and r["smooth"] and r["size"] == [64, 64] and "imagem lisa" in r["warnings"][0],
          "imagem sem blocos abre na tela em vez de dar erro")
    st, r = api("trace", image=bola, name="bola", smooth=False)
    checa(st == 422 and "Imagem lisa" in r["error"], "desmarcada de proposito, a tela explica por que nao da")
    st, r = api("trace", image=lisa, name="lisa", cols="900", rows="900", smooth=True)
    checa(st == 422 and "grande demais" in r["error"], "imagem lisa com grade enorme tambem e recusada")

    # ida e volta: a tela devolve o sprite inteiro a cada mudanca
    texto = Sprite.loads(CABECA.replace("@grid", "x #123456 ; sem uso\n@mirror even\n@grid")
                         + "@o\no.\n@anim pulo 6 air once\n2 ; prepara\n1 y0:1,0\n").dumps()
    st, r = api("open", text="\ufeff" + texto)
    st2, r2 = api("sync", sprite=r["sprite"])
    checa(st == st2 == 200 and r["text"] == r2["text"] == texto and "; sem uso" in texto and "; prepara" in texto
          and "@mirror" in texto, "comentario, cor sem uso, simetria e @anim sobrevivem a tela")
    checa([f["lost"] for f in r["frames"][0]] == [0, 1], "a tela sabe quantos pixels o quadro cortou")
    heroi = (RAIZ / "exemplos" / "slime_animado.sprite").read_text(encoding="utf-8")
    _, r = api("open", text=heroi, name="heroi")
    sp = Sprite.loads(heroi)
    checa([[f["grid"] for f in a] for a in r["frames"]] == [[q.grid for q in sp.frames(a)] for a in sp.anims]
          and r["sprite"]["name"] == "heroi", "os quadros da tela sao os quadros da folha")
    ruim = json.loads(json.dumps(r["sprite"]))
    ruim["anims"][0]["name"] = "com espaco"
    checa(api("sync", sprite=ruim)[0] == 422, "nome de animacao com espaco e recusado: nao daria para reler")
    ruim["anims"] = []
    ruim["palette"] = ruim["palette"][:1]
    checa(api("sync", sprite=ruim)[0] == 422, "simbolo sem cor e recusado")
    st, m = api("mirror", sprite=r["sprite"])
    checa(m["sprite"]["mirror"] and m["changed"] == sum(a != b for x, y in zip(r["sprite"]["grid"], m["sprite"]["grid"])
                                                      for a, b in zip(x, y)) > 0, "a simetria conta o que mudou")
    checa(api("mirror", sprite=m["sprite"], off=True)[1]["sprite"]["grid"] == m["sprite"]["grid"], "desligar a simetria nao mexe no desenho")
    _, cheio = api("open", text=CABECA + "@@\n@@\n")
    st, e = api("preset", sprite=cheio["sprite"], preset="flutuar")
    checa(st == 422 and "comando pad" in e["error"], "sem folga, a animacao pronta explica")  # a tela procura esse texto
    _, folga = api("pad", sprite=cheio["sprite"], left=2, right=2, top=2, bottom=2)
    checa(folga["size"] == [6, 6] and api("preset", sprite=folga["sprite"], preset="flutuar")[0] == 200, "com folga, entra")

    # exportar: nada do que ja esta na pasta some sem perguntar
    pasta = tmp / "jogo"
    pasta.mkdir()
    pedido = {"sprites": [r["sprite"]], "name": "heroi", "folder": str(pasta)}
    checa(api("export", kind="sprite", **pedido)[1].get("saved") and Sprite.load(pasta / "heroi.sprite").dumps() == r["text"],
          "grava o .sprite na pasta")
    (pasta / "heroi.sprite").write_text("corrigido a mao")
    st, e = api("export", kind="sprite", **pedido)
    checa(e.get("exists") == ["heroi.sprite"] and (pasta / "heroi.sprite").read_text() == "corrigido a mao",
          "arquivo que ja existe volta como pergunta")
    checa("saved" in api("export", kind="sprite", force=True, **pedido)[1] and (pasta / "heroi.sprite").read_text() != "corrigido a mao",
          "com a resposta, grava por cima")
    (pasta / "heroi.png").write_bytes(b"imagem original")
    checa(api("export", kind="sheet", **pedido)[1].get("exists") == ["heroi.png"] and not (pasta / "heroi.tres").exists(),
          "a folha nao passa por cima da imagem original")
    (pasta / "heroi.png").unlink()
    api("export", kind="sheet", **pedido)
    tres = (pasta / "heroi.tres").read_text(encoding="utf-8").replace("format=3", 'format=3 uid="uid://abc"')
    (pasta / "heroi.tres").write_text(tres, encoding="utf-8")
    checa("saved" in api("export", kind="sheet", **pedido)[1] and "uid://abc" in (pasta / "heroi.tres").read_text(encoding="utf-8"),
          "refazer a propria folha nao pergunta e mantem o uid")
    (pasta / "heroi.tres").write_text("[gd_resource type=\"Theme\"]")
    checa("heroi.tres" in api("export", kind="sheet", **pedido)[1].get("exists", []), ".tres de outra coisa volta como pergunta")
    fora = api("export", kind="png", **pedido | {"name": "../heroi: 2"})[1].get("saved")
    checa(fora == [str(pasta / "_heroi_ 2.png")] and not (tmp / "heroi_ 2.png").exists(), "o nome do arquivo nao sai da pasta")
    checa(api("export", kind="png", **pedido | {"folder": str(tmp / "nada")})[0] == 422, "pasta que nao existe da erro")
    st, e = api("export", kind="sheet", sprites=[r["sprite"]] * 2, name="x")
    checa(st == 422 and "se chamam heroi" in e["error"], "dois desenhos com o mesmo nome na folha dao erro")
    _, e = api("export", kind="sheet", sprites=[r["sprite"]], name="heroi")
    checa(sorted(zipfile.ZipFile(io.BytesIO(base64.b64decode(e["data"]))).namelist()) == ["heroi.json", "heroi.png", "heroi.tres"],
          "baixar a folha traz os tres arquivos")
    saida = io.StringIO()
    with contextlib.redirect_stdout(saida):
        outra = threading.Thread(target=run, args=(srv.server_port, False), daemon=True)
        outra.start()
        outra.join(10)
    checa(not outra.is_alive() and "ja esta aberto" in saida.getvalue(), "abrir de novo usa a janela que ja existe")
    srv.shutdown()
    srv.server_close()


# responde como o gerador de verdade: um quadrado azul com contorno preto no fundo pedido
FALSO = """
import base64, io, json, os, sys, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from PIL import Image, ImageDraw
casa = Path(__file__).parent
(casa / "pid").write_text(str(os.getpid()))
(casa / "args.json").write_text(json.dumps(sys.argv[1:]))
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        (casa / "pedido.json").write_text(json.dumps(d))
        if "queda" in d["prompt"]: os._exit(3)
        w, n = d["width"], d["height"]
        img = Image.new("RGB", (w, n), (52, 240, 20) if "#00FF00" in d["prompt"] else (250, 20, 240))
        for x in range(0, w, n):
            ImageDraw.Draw(img).rectangle((x + n // 4, n // 4, x + n * 3 // 4 - 1, n * 3 // 4 - 1), (30, 90, 220), (0, 0, 0), n // 32)
        if w > n:  # folha de duas vistas: a linha no meio, e a "arma" a esquerda da segunda
            ImageDraw.Draw(img).rectangle((n - 4, 0, n + 3, n), (255, 255, 255))
            ImageDraw.Draw(img).rectangle((n + n // 8, n // 2, n + n // 4 - 1, n // 2 + n // 8 - 1), (220, 30, 30))
        b = io.BytesIO(); img.save(b, "PNG")
        r = json.dumps({"images": [base64.b64encode(b.getvalue()).decode()]}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(r))); self.end_headers(); self.wfile.write(r)
HTTPServer(("127.0.0.1", int(sys.argv[sys.argv.index("--listen-port") + 1])), H).serve_forever()
"""


def vivo(pid: int) -> bool:
    if sys.platform != "win32":
        return Path(f"/proc/{pid}").exists()
    return str(pid) in subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout


def espera(cond, segundos=10) -> bool:
    fim = time.monotonic() + segundos
    while not (ok := cond()) and time.monotonic() < fim:
        time.sleep(0.05)
    return ok


def teste_perfil():
    print("\nperfil tirado da folha de duas vistas")
    mag = "magenta #FF00FF"
    tem = {t: "in front" in prompt(t, mag, "personagem", "lado") for t in ("ninja", "elfa, segurando um arco", "mago com Lan\u00e7a", "barco", "")}
    checa(tem == {"ninja": False, "elfa, segurando um arco": True, "mago com Lan\u00e7a": True, "barco": False, "": True},
          "so fala em itens quem segura algo, ou quem nao tem descricao")
    checa("in front" not in prompt("espada", mag, "objeto", "lado") and "facing left" in prompt("elfa", mag, view="lado"), "objeto nao segura nada")
    checa([armed_right(Sprite.loads(CABECA + g)) for g in (".@@..\n@@@..\n", "..@@.\n.@@@@\n.@@..\n", ".@@@.\n.@@@.\n")] == [False, True, False],
          "acha de que lado esta a arma")

    def corta(*caixas):
        folha = np.full((64, 128, 3), (250, 20, 240), np.uint8)
        for x0, x1, y0, y1, cor in caixas:
            folha[y0:y1, x0:x1] = cor
        a = np.array(Image.open(io.BytesIO(right_view(to_png(folha)))))
        assert a.shape == (64, 64, 3)
        return a, [tuple(int(v) for v in f(np.nonzero((a == c).all(axis=2))[1])) for c in ((0, 0, 200), (200, 0, 0)) for f in (lambda x: (x.min(), x.max()) if len(x) else (-1, -1),)]
    azul, verm, branco, frente = (0, 0, 200), (200, 0, 0), (255, 255, 255), (20, 44, 10, 60, (0, 90, 0))
    checa(corta(frente, (90, 110, 10, 60, azul))[1][0] == (22, 41), "o perfil fica no meio do quadrado")
    a, onde = corta(frente, (62, 66, 0, 64, branco), (90, 110, 10, 60, azul))
    checa(onde[0] == (22, 41) and not (a == branco).all(axis=2).any(), "a linha entre as vistas some, mesmo passando do meio")
    checa(corta(frente, (58, 118, 10, 60, azul))[1][0] == (2, 61), "desenho largo que passa do meio sai inteiro")
    checa(corta((10, 70, 10, 60, (0, 90, 0)), (80, 100, 10, 60, azul))[1][0] == (22, 41), "a frente que passa do meio nao vem junto")
    checa(corta(frente, (80, 82, 0, 64, verm), (82, 110, 10, 60, azul))[1] == [(19, 46), (17, 18)], "lanca de cima a baixo nao e a linha do meio")
    a, _ = corta(frente)
    checa((a == (250, 20, 240)).all(), "sem a segunda vista, sai so o fundo")
    checa(flip(flip(to_png(a))) == to_png(a), "espelhar duas vezes volta ao mesmo")


def teste_gerador(tmp: Path):
    print("\ngerador por IA")
    casa = tmp / "ia"
    (casa / "baixados").mkdir(parents=True)
    mag, verde = "magenta #FF00FF", "green #00FF00"
    checa(key_color("dragao vermelho") == key_color("prosa") == mag and key_color("fada rosa") == key_color("Pink dress") == verde,
          "o fundo e magenta, a nao ser para desenho rosa")
    checa(key_color("fada rosa", [(20, 90, 200, 255)]) == mag and key_color("", [(0, 0, 0, 255), (240, 60, 200, 255)]) == verde,
          "se ja ha desenho, valem as cores dele")
    checa(mag in prompt("gato", mag) and verde in prompt("gato", verde), "o pedido diz a cor do fundo")
    checa("escudo" in prompt("heroi com escudo", mag, view="costas") and "from behind" in prompt("heroi", mag, view="costas")
          and "pulando" in prompt("heroi", mag, view="pulando"), "virar repete a descricao, e aceita pose livre")
    checa("full body" in prompt("elfa", mag) and "full body" not in prompt("espada", mag, "objeto") + prompt("espada", mag, "objeto", "lado")
          and "portrait" in prompt("elfa", mag, "rosto"), "so personagem e pedido de corpo inteiro")
    tudo = {"cabelo": " ruivo\n longo ", "roupa": "couro,", "segura": "uma lanca", "cores": "verde", "material": "gelo"}
    checa(describe("guerreira", "personagem", tudo) == "guerreira, cabelo ruivo longo, vestindo couro, segurando uma lanca, cores verde",
          "os campos viram uma frase, e o material nao entra num personagem")
    checa(describe("espada", "objeto", tudo) == "espada, de gelo, cores verde"
          and describe("pirata", "rosto", tudo) == "pirata, cabelo ruivo longo, vestindo couro, cores verde", "cada tipo usa so os campos dele")
    checa(describe("gato") == describe("gato", "objeto", {"cores": " , ", "material": None, "x": "y"}) == "gato", "campo vazio ou desconhecido nao muda o pedido")
    checa(describe("elfa", "personagem", {"cabelo": "Cabelo ruivo", "segura": "segurando um arco"}) == "elfa, Cabelo ruivo, segurando um arco"
          and describe("caixa", "objeto", {"material": "dente"}) == "caixa, de dente", "a palavra do campo nao sai duas vezes")
    checa(set(DETAILS) == set(KINDS) and len(describe("x", "personagem", dict.fromkeys(tudo, "a" * 999))) < 800, "todo tipo tem campos, e cada um tem limite")
    checa([image_side(n) for n in (16, 64, 96, 128)] == [256, 256, 384, 512], "tamanho da imagem para cada grade")
    sp = Sprite.loads(CABECA + "@@\n@.\n@@\n")
    a = np.array(Image.open(io.BytesIO(reference(sp, mag, 3))))
    checa(a.shape == (256, 256, 3) and (a[10, 10] == sp.to_array()[0, 0, :3]).all() and (a[10, 250] == [255, 0, 255]).all()
          and (a[128, 128] == [255, 0, 255]).all(), "o modelo e o sprite ampliado, com o vazio na cor do fundo")

    antigo = server.GEN
    server.GEN = ger = Generator(casa)
    try:
        checa(server.do_generator({}) == {"missing": ["sd-server.exe", "flux-2-klein-4b-Q8_0.gguf", "Qwen3-4B-Q6_K.gguf", "flux2-vae.safetensors"],
                                          "on": False, "home": str(casa)}, "sem instalar, a tela sabe o que falta")
        checa(da_erro(server.do_draw, {"text": "gato", "cells": 32, "seed": 1}, "baixar-ia"), "sem instalar, o erro diz o comando")
        (casa / "falso.py").write_text(FALSO, encoding="utf-8")
        for f in ger.missing()[1:]:
            (casa / "baixados" / f).write_bytes(b"x")
        ger.program = [sys.executable, str(casa / "falso.py")]
        r = server.do_draw({"text": " gato\n azul ", "cells": 32, "seed": 7})
        pedido = json.loads((casa / "pedido.json").read_text())
        checa(pedido["seed"] == 7 and pedido["width"] == pedido["height"] == 256 and "gato azul" in pedido["prompt"]
              and "extra_images" not in pedido, "liga sozinho e manda o pedido")
        checa((r["bg"], r["cells"], r["colors"]) == ("#fa14f0", 32, 16), "a cor do fundo e a que saiu, nao a pedida")
        t = server.do_trace({"image": r["image"], "name": "gato", "cols": r["cells"], "rows": r["cells"], "smooth": True,
                             "bg": r["bg"], "colors": r["colors"]})
        checa(t["size"] == [32, 32] and len(t["sprite"]["palette"]) == 3
              and sum(c != "." for row in t["sprite"]["grid"] for c in row) == 256, "a imagem vira grade pelo trace de sempre")
        pid = int((casa / "pid").read_text())
        r = server.do_draw({"text": "gato", "view": "costas", "sprite": server.to_json(sp), "seed": 1})
        pedido = json.loads((casa / "pedido.json").read_text())
        checa(r["cells"] == 3 and base64.b64decode(pedido["extra_images"][0]) == reference(sp, mag, 3)
              and int((casa / "pid").read_text()) == pid, "virar manda o sprite como modelo, sem ligar outro gerador")
        r = server.do_draw({"text": "gato", "view": "lado", "sprite": server.to_json(sp), "seed": 1})
        pedido = json.loads((casa / "pedido.json").read_text())
        checa((pedido["width"], pedido["height"]) == (512, 256) and base64.b64decode(pedido["extra_images"][0]) == flip(reference(sp, mag, 3)),
              "de lado pede uma folha de duas vistas, com a arma do modelo a esquerda")
        a = np.array(Image.open(io.BytesIO(base64.b64decode(r["image"].partition(",")[2])))).astype(int)
        arma = np.nonzero((np.abs(a - (220, 30, 30)).sum(axis=2) < 30).any(axis=0))[0]
        checa(a.shape == (256, 256, 3) and len(arma) == 32 and arma.min() > 170 and not (a.min(axis=2) > 200).any(),
              "e devolve so o perfil, olhando para a direita e sem a linha do meio")
        vazio = Sprite(["..", ".."], {".": (0, 0, 0, 0)}, "vazio")
        checa(da_erro(server.do_draw, {"text": "x", "view": "lado", "sprite": server.to_json(vazio), "seed": 1}, "vazia"), "grade vazia nao tem o que virar")
        args = json.loads((casa / "args.json").read_text())
        server.do_draw({"text": "espada", "cells": 32, "seed": 1, "kind": "objeto"})
        checa("full body" not in json.loads((casa / "pedido.json").read_text())["prompt"], "o tipo escolhido chega ao pedido")
        r = server.do_draw({"text": "fada, ", "cells": 32, "seed": 1, "details": {"cores": "rosa", "segura": "varinha"}})
        pedido = json.loads((casa / "pedido.json").read_text())["prompt"]
        checa(r["text"] == "fada, segurando varinha, cores rosa" and r["text"] in pedido and verde in pedido,
              "os campos chegam ao pedido e contam para a cor do fundo")
        v = server.do_draw({"text": r["text"], "view": "lado", "sprite": server.to_json(sp), "seed": 1, "details": {"cabelo": "loiro"}})
        checa(v["text"] == r["text"] and r["text"] in json.loads((casa / "pedido.json").read_text())["prompt"], "virar repete a frase inteira, sem juntar de novo")
        checa(da_erro(server.do_draw, {"text": " , ", "cells": 32, "seed": 1, "details": {"cores": "azul"}}, "escreva"), "so os campos, sem dizer o que e, nao basta")
        checa(args[args.index("--listen-ip") + 1] == "127.0.0.1", "o gerador so atende o proprio computador")
        checa(da_erro(server.do_draw, {"text": "", "cells": 32, "seed": 1}, "escreva") and da_erro(server.do_draw, {"text": "x", "cells": 500, "seed": 1}, "128"),
              "pedido vazio ou grade enorme sao recusados")
        checa(da_erro(server.do_draw, {"text": "queda", "cells": 32, "seed": 1}, "fechou no meio") and not ger.on, "se ele cair, a tela explica")
        checa(server.do_draw({"text": "x", "cells": 32, "seed": 1})["cells"] == 32 and ger.on, "e o proximo pedido liga de novo")
        ger.proc.kill()
        ger.proc.wait()
        checa(server.do_draw({"text": "x", "cells": 32, "seed": 1})["cells"] == 32, "gerador fechado por fora entre dois desenhos tambem religa")
        checa(server.do_generator({"off": True})["on"] is False and not ger.on, "da para desligar pela tela")
        ger.program = [sys.executable, str(casa / "quebrado.py")]
        (casa / "quebrado.py").write_text("raise SystemExit('sem placa')")
        checa(da_erro(server.do_draw, {"text": "x", "cells": 32, "seed": 1}, "gerador.log")
              and "sem placa" in (casa / "gerador.log").read_text(), "gerador que nao liga da erro com o caminho do log")
    finally:
        ger.stop()
        server.GEN = antigo

    # o PixelForge morto na marra nao pode deixar 6 GB presos na placa de video
    codigo = ("import sys, time; sys.path.insert(0, sys.argv[1]); from pixelforge.gen import Generator; g = Generator(sys.argv[2]); "
              "g.program = [sys.executable, sys.argv[2] + '/falso.py']; g.start(); print('ligado', flush=True); time.sleep(60)")
    dono = subprocess.Popen([sys.executable, "-c", codigo, str(RAIZ), str(casa)], stdout=subprocess.PIPE, text=True)
    dono.stdout.readline()
    pid = int((casa / "pid").read_text())
    antes = vivo(pid)
    dono.kill()
    dono.wait()
    if sys.platform == "win32":
        checa(antes and espera(lambda: not vivo(pid)), "o gerador fecha junto com o PixelForge, mesmo morto na marra")

    print("\ninstalar o gerador")
    fonte = tmp / "fonte"
    fonte.mkdir()
    (fonte / "modelo.gguf").write_bytes(bytes(range(256)) * 5000)
    with zipfile.ZipFile(fonte / "prog.zip", "w") as z:
        z.writestr("sd-server.exe", "x")
    lista = {f.name: (f.as_uri(), f.stat().st_size, hashlib.sha256(f.read_bytes()).hexdigest()) for f in fonte.iterdir()}
    novo = tmp / "nova"
    with contextlib.redirect_stdout(io.StringIO()):
        install(novo, lista)
    checa((novo / "programa" / "sd-server.exe").exists() and (novo / "baixados" / "modelo.gguf").read_bytes() == (fonte / "modelo.gguf").read_bytes()
          and [f.name for f in (novo / "baixados").iterdir()] == ["modelo.gguf"], "baixa, confere e abre o programa, sem deixar resto")
    with contextlib.redirect_stdout(io.StringIO()) as fala:
        install(novo, lista)
    checa("0.0 GB" in fala.getvalue() and not (novo / "baixados" / "prog.zip").exists(), "rodar de novo nao baixa nada")
    (novo / "baixados" / "modelo.gguf").unlink()
    cheio = {**lista, "modelo.gguf": (lista["modelo.gguf"][0], 10 ** 18, "0")}
    with contextlib.redirect_stdout(io.StringIO()):
        checa(da_erro(lambda f: install(novo, f), cheio, "espaco no disco"), "disco cheio e avisado antes de baixar")
    ruim = {**lista, "modelo.gguf": (*lista["modelo.gguf"][:2], "0" * 64)}
    with contextlib.redirect_stdout(io.StringIO()):
        checa(da_erro(lambda f: install(novo, f), ruim, "diferente") and not list((novo / "baixados").glob("modelo*")),
              "arquivo trocado no caminho e recusado e apagado")


if __name__ == "__main__":
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        teste_formato()
        teste_detector()
        teste_roundtrip(tmp)
        teste_tons(tmp)
        teste_imagem_real(tmp)
        teste_imagem_lisa(tmp)
        teste_franja(tmp)
        teste_render(tmp)
        teste_arquivo_de_paleta(tmp)
        teste_cor_mais_proxima()
        teste_paleta_travada(tmp)
        teste_simetria(tmp)
        teste_deslocamento()
        teste_anim(tmp)
        teste_folha(tmp)
        teste_interface(tmp)
        teste_perfil()
        teste_gerador(tmp)

    print(f"\n{'-' * 48}")
    if falhas:
        print(f"{len(falhas)} FALHA(S):")
        for f in falhas:
            print(f"  - {f}")
        sys.exit(1)
    print("todos os testes passaram")
