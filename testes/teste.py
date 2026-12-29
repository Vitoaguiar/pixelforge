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

import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from sprite import (RAMP, RAMP_LONG, Sprite, detect_cell_size,  # noqa: E402
                    load_palette, nearest_colors, oklab, trace)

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


DB16 = ("140c1c 442434 30346d 4e4a4e 854c30 346524 d04648 757161 "
        "597dce d27d2c 8595a1 6daa2c d2aa99 6dc2ca dad45e deeed6").split()


def grava_gpl(caminho: Path, cores: list[str], cabecalho="", alfa="") -> Path:
    linhas = [" ".join(f"{int(c[i:i + 2], 16):3d}" for i in (0, 2, 4)) + f"{alfa}\tcor {c}"
              for c in cores]
    caminho.write_text(f"GIMP Palette\nName: teste\n{cabecalho}Columns: 4\n#\n"
                       + "\n".join(linhas) + "\n", encoding="utf-8")
    return caminho


def da_erro(caminho: Path, trecho: str) -> bool:
    try:
        load_palette(caminho)
    except ValueError as e:
        return trecho in str(e)
    return False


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
    checa(da_erro(tmp / "ruim.gpl", "linha 3"), "linha com erro de digitacao diz qual linha")
    (tmp / "vazia.hex").write_text("\n")
    checa(da_erro(tmp / "vazia.hex", "nenhuma cor"), "paleta vazia da erro")
    checa(da_erro(tmp / "p.txt", ".gpl"), "extensao desconhecida diz o que aceita")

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
    r = subprocess.run([sys.executable, str(RAIZ / "sprite.py"), "trace", str(img), "--bg", "auto",
                        "--palette", str(tmp / "db16.gpl"), "-o", str(saida)],
                       capture_output=True, text=True)
    checa(r.returncode == 0 and "aviso:" in r.stderr
          and set(Sprite.load(saida).palette.values()) <= set(db16.values()) | {(0, 0, 0, 0)},
          "a flag --palette funciona pela linha de comando e avisa a colisao")


if __name__ == "__main__":
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        teste_formato()
        teste_detector()
        teste_roundtrip(tmp)
        teste_render(tmp)
        teste_arquivo_de_paleta(tmp)
        teste_cor_mais_proxima()
        teste_paleta_travada(tmp)

    print(f"\n{'-' * 48}")
    if falhas:
        print(f"{len(falhas)} FALHA(S):")
        for f in falhas:
            print(f"  - {f}")
        sys.exit(1)
    print("todos os testes passaram")
