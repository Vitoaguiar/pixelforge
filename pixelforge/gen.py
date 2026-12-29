"""
Gerador por IA: liga um programa de fora e pede os desenhos a ele por HTTP.

E opcional e mora em outra pasta, porque sao 9 GB e so serve para placa NVIDIA. O
PixelForge continua so com pillow e numpy, e quem nao baixar nada usa todo o resto.
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import io
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image

HOME = Path(os.environ.get("PIXELFORGE_IA") or Path(__file__).resolve().parents[2] / "pixelforge-ia")
MODEL, READER, VAE = "flux-2-klein-4b-Q8_0.gguf", "Qwen3-4B-Q6_K.gguf", "flux2-vae.safetensors"
HF, SD = "https://huggingface.co/", "https://github.com/leejet/stable-diffusion.cpp/releases/download/master-1352-400a530/"
# versao fixa e assinatura conferida: o que foi medido aqui e o que se baixa
FILES = {
    MODEL: (HF + "leejet/FLUX.2-klein-4B-GGUF/resolve/3b1f5a9dc3abb32238b053aeb3d823c30afdacbd/" + MODEL,
            4300629440, "0bba6951258ec8f92d51114a8fa13e66828297bfff58a738f52729b3ef66fa28"),
    READER: (HF + "Qwen/Qwen3-4B-GGUF/resolve/bc640142c66e1fdd12af0bd68f40445458f3869b/" + READER,
             3306260704, "8a08533841623c2a689763b9318d8e27b3e052ad5b38015d4be4c04fa96f68a3"),
    VAE: (HF + "Comfy-Org/flux2-klein-4B/resolve/5b3abca5c0dc1ecd4eaf3340868d09063fc1c965/split_files/vae/" + VAE,
          336211292, "868fe7b343cc8f3a19dbcfcafbc3d5f888802be3f89bd81b65b3621a066ce8f3"),
    "cudart-sd-bin-win-cu12-x64.zip": (SD + "cudart-sd-bin-win-cu12-x64.zip", 563452046,
                                       "fe20366827d357c00797eebb58244dddab7fd9a348d70090c3871004c320f38d"),
    "sd-master-400a530-bin-win-cuda12-x64.zip": (SD + "sd-master-400a530-bin-win-cuda12-x64.zip", 469140199,
                                                 "5418d1f04722f90dcbe6355371769899b677ada42e02af088ad62c6f86093b54"),
}

# a mesma descricao serve para coisas diferentes, e so quem pede sabe qual: "corpo
# inteiro" evita que a guerreira saia so de rosto, e transforma a espada numa pessoa
KINDS = {
    "personagem": ("character", "full body", "same outfit, same colors, same proportions, holding the same items"),
    "objeto": ("subject", "", "same design, same colors, same proportions"),
    "rosto": ("character portrait", "portrait, head and shoulders", "same outfit, same colors, same proportions"),
}
# so o nome sai generico: "guerreira" vira um cavaleiro de capacete, e com cabelo e
# roupa vira ela. O contorno nao esta aqui porque a IA nao obedece: sai sempre preto
DETAILS = {
    "personagem": {"cabelo": "cabelo {}", "roupa": "vestindo {}", "segura": "segurando {}", "cores": "cores {}"},
    "objeto": {"material": "de {}", "cores": "cores {}"},
    "rosto": {"cabelo": "cabelo {}", "roupa": "vestindo {}", "cores": "cores {}"},
}
HOLDS = re.compile(r"segura|empunh|holding|\b(espada|escudo|lan[c\u00e7]a|arco|cajado|machado|varinha|adaga|martelo)s?\b", re.I)
VIEWS = {
    "costas": "back view, seen from behind, only the back of the head is visible, the face is not visible",
}


def describe(text: str, kind: str = "personagem", details: dict | None = None) -> str:
    """
    Junta os campos da tela numa descricao so, a mesma que depois serve para virar.

    Campo de outro tipo de desenho e ignorado: quem troca de guerreira para bau nao
    quer um bau de cabelo ruivo.
    """
    parts = [text]
    for name, form in DETAILS[kind].items():
        value = " ".join(str((details or {}).get(name) or "").split())[:160].strip(" ,.;")
        lead = form.split()[0]
        if value:  # quem ja escreveu "cabelo ruivo" no campo do cabelo nao precisa de outro
            parts.append(value if value.lower().startswith(lead + " ") else form.format(value))
    return ", ".join(parts)


def key_color(text: str, colors=()) -> str:
    """
    Fundo pedido a IA. Cor viva, para nao se confundir com o desenho.

    Em fundo cinza, o vao entre a vassoura e o corpo da bruxa ficava pintado: nada
    dizia se era fundo ou roupa. O magenta quase nunca aparece num sprite; quando
    aparece, o fundo e verde. Se ja ha desenho, as cores dele dizem mais que o texto.
    """
    if colors:
        pink = any(sum((a - b) ** 2 for a, b in zip(c, (255, 0, 255))) < 150 ** 2 for c in colors)
    else:
        pink = re.search(r"\b(rosas?|pink|magenta|f[u\u00fa]csia)\b", text, re.I)
    return "green #00FF00" if pink else "magenta #FF00FF"


def prompt(text: str, key: str, kind: str = "personagem", view: str = "") -> str:
    """Com view, o pedido e o mesmo desenho de outro jeito, a partir de uma imagem."""
    noun, frame, same = KINDS[kind]
    frame = f"{frame}, " if frame else ""
    back = f"plain solid flat {key} background"  # "no shadow" aqui faz a sombra aparecer
    if not view:
        # medido: com "game sprite of X" a pocao vira pedra e a espada, um floco de neve
        return f"pixel art sprite, {text}, {frame}game asset, {back}"
    # sem repetir a descricao, o escudo e a vassoura somem quando o personagem vira
    who = f" ({text})" if text else ""
    if view == "lado":
        # sem isto a lanca some; mas em quem nao segura nada, isto inventa uma arma
        hold = ", holding the items in front of the body" if kind == "personagem" and (not text or HOLDS.search(text)) else ""
        return (f"pixel art {noun} turnaround sheet, two views of the same {noun}{who}, {same}, {frame}standing still: "
                f"front view on the left half, strict side profile facing left{hold} on the right half, {back}")
    return f"same pixel art {noun}{who}, {same}, {frame}now in {VIEWS.get(view, view)}, {back}"


def image_side(cells: int) -> int:
    """
    Tamanho da imagem para uma grade. Na imagem menor, o que a IA desenha como pixel
    ja sai do tamanho da celula, e o fundo nao vaza para a roupa.
    """
    return 256 if cells <= 64 else 384 if cells <= 96 else 512


def reference(sp, key: str, cells: int) -> bytes:
    """O sprite como modelo, com as correcoes feitas a mao, no fundo que a IA vai repetir."""
    img = Image.new("RGBA", (cells, cells), key.split()[1])
    img.alpha_composite(sp.to_image(1), ((cells - sp.width) // 2, (cells - sp.height) // 2))
    out = io.BytesIO()
    side = image_side(cells)
    img.convert("RGB").resize((side, side), Image.NEAREST).save(out, "PNG")
    return out.getvalue()


def armed_right(sp) -> bool:
    """O que o personagem segura sai para a direita do desenho? E o lado que vai mais longe do meio."""
    xs = np.nonzero(sp.to_array()[:, :, 3])[1]
    mid = np.median(xs)
    return bool(xs.max() - mid > 1.15 * (mid - xs.min()))


def draw_side(gen: "Generator", ask: str, sp, key: str, cells: int, seed: int) -> bytes:
    """
    Perfil olhando para a direita, tirado de uma folha com duas vistas.

    Pedindo so o perfil, a IA copia o modelo ponto por ponto e vira so o rosto. Com
    a frente desenhada ao lado, ela nao tem como copiar. Quem manda no lado do olhar
    e a arma, nao o pedido, e contra ela a espada some: por isso a arma vai sempre
    para a esquerda, e o resultado e espelhado.
    """
    ref = reference(sp, key, cells)
    if armed_right(sp):
        ref = flip(ref)
    return flip(right_view(gen.draw(ask, image_side(cells), seed, ref, width=2 * image_side(cells))))


def right_view(sheet: bytes) -> bytes:
    """
    A vista da direita, no meio de um quadrado.

    Cortar no meio da folha nao basta: desenho largo passa dele, e a linha que a IA
    risca entre as vistas nem sempre para antes. O corte vai no vao mais perto.
    """
    a = np.array(Image.open(io.BytesIO(sheet)).convert("RGB"))
    bg, side = np.array(backdrop(sheet), dtype=np.uint8), a.shape[0]
    ink = np.abs(a.astype(int) - bg).sum(axis=2) > 90
    line = ink.mean(axis=0) > 0.9
    line[np.abs(np.arange(2 * side) - side) > side // 16] = False  # longe do meio, e uma lanca
    line = np.convolve(line, np.ones(7), "same") > 0  # com a beirada borrada dela
    a[:, line], ink[:, line] = bg, False
    blank = np.nonzero(~ink.any(axis=0))[0]
    blank = blank[np.abs(blank - side) < side // 4]
    cut = int(blank[np.abs(blank - side).argmin()]) if len(blank) else side
    used = cut + np.nonzero(ink[:, cut:].any(axis=0))[0]
    out = np.full((side, side, 3), bg, dtype=np.uint8)
    if len(used):
        left = int(used[0] + used[-1] + 1 - side) // 2
        lo, hi = max(left, cut), min(left + side, a.shape[1])
        out[:, lo - left:hi - left] = a[:, lo:hi]
    return to_png(out)


def to_png(arr: np.ndarray) -> bytes:
    out = io.BytesIO()
    Image.fromarray(arr).save(out, "PNG")
    return out.getvalue()


def flip(png: bytes) -> bytes:
    return to_png(np.array(Image.open(io.BytesIO(png)).convert("RGB"))[:, ::-1])


def backdrop(png: bytes) -> tuple[int, int, int]:
    """Cor que o fundo saiu de verdade: a IA nao acerta o tom pedido."""
    a = np.array(Image.open(io.BytesIO(png)).convert("RGB"))
    return tuple(int(v) for v in np.median(np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]]), axis=0))


def tie(proc: subprocess.Popen) -> None:
    """
    Faz o gerador fechar junto com o PixelForge, mesmo se ele for morto na marra.

    O Windows nao fecha os filhos sozinho, e um gerador esquecido segura 6 GB da
    placa de video. O "job" fecha quando o ultimo dono dele some.
    """
    if os.name != "nt":
        return
    k = ctypes.windll.kernel32
    k.CreateJobObjectW.restype = ctypes.c_void_p
    job = ctypes.c_void_p(k.CreateJobObjectW(None, None))
    info = ctypes.create_string_buffer(144)       # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
    struct.pack_into("I", info, 16, 0x2000)       # KILL_ON_JOB_CLOSE
    k.SetInformationJobObject(job, 9, info, 144)
    k.AssignProcessToJobObject(job, ctypes.c_void_p(int(proc._handle)))


class Generator:
    def __init__(self, home: Path = HOME):
        self.home = Path(home)
        self.program = [str(self.home / "programa" / "sd-server.exe")]
        self.proc: subprocess.Popen | None = None
        self.port = 0
        self.lock = threading.Lock()  # a placa so aguenta um desenho por vez

    @property
    def on(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def missing(self) -> list[str]:
        need = [Path(self.program[-1]), *(self.home / "baixados" / n for n in (MODEL, READER, VAE))]
        return [p.name for p in need if not p.exists()]

    def start(self) -> None:
        if self.on:
            return
        if self.missing():
            raise ValueError("falta instalar o gerador: rode python sprite.py baixar-ia")
        with socket.socket() as s:  # porta livre qualquer: 8080 e afins vivem ocupadas
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        files = self.home / "baixados"
        log = open(self.home / "gerador.log", "w", encoding="utf-8")
        with log:
            self.proc = subprocess.Popen(
                [*self.program, "--listen-ip", "127.0.0.1", "--listen-port", str(self.port),
                 "--diffusion-model", str(files / MODEL), "--llm", str(files / READER), "--vae", str(files / VAE),
                 # o leitor do texto no processador: na placa os tres juntos passam de 8 GB
                 "--backend", "te=cpu,diffusion=cuda0,vae=cuda0", "--weight-residency-ttl", "600"],
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
        tie(self.proc)
        limit = time.monotonic() + 120
        while time.monotonic() < limit:
            if not self.on:
                break
            with socket.socket() as s:
                s.settimeout(1)
                if s.connect_ex(("127.0.0.1", self.port)) == 0:
                    return
            time.sleep(0.1)
        self.stop()
        raise ValueError(f"o gerador nao ligou: veja {self.home / 'gerador.log'}")

    def stop(self) -> None:
        if self.proc:
            self.proc.kill()
            self.proc.wait()
            self.proc = None

    def draw(self, ask: str, side: int, seed: int, ref: bytes | None = None, width: int = 0) -> bytes:
        """Devolve o PNG que a IA desenhou."""
        order = {"prompt": ask, "width": width or side, "height": side, "seed": seed, "batch_size": 1,
                 "steps": 4, "cfg_scale": 1.0, "sampler_name": "euler"}
        if ref:
            order["extra_images"] = [base64.b64encode(ref).decode()]
        with self.lock:
            self.start()
            req = urllib.request.Request(f"http://127.0.0.1:{self.port}/sdapi/v1/txt2img", json.dumps(order).encode(),
                                         {"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=300) as r:
                    return base64.b64decode(json.load(r)["images"][0].rpartition(",")[2])
            except (OSError, KeyError, IndexError, json.JSONDecodeError) as e:
                try:
                    gone = self.proc is None or self.proc.wait(2) is not None  # a conexao cai antes de ele terminar
                except subprocess.TimeoutExpired:
                    gone = False
                self.stop()  # um gerador que falhou uma vez costuma falhar em todas
                what = "o gerador fechou no meio do desenho" if gone else f"o gerador nao respondeu ({e})"
                raise ValueError(f"{what}: feche jogos que usem a placa de video e tente de novo") from None


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while part := f.read(2 ** 22):
            h.update(part)
    return h.hexdigest()


def fetch(url: str, out: Path, size: int, sign: str) -> None:
    """Baixa um arquivo. Continua de onde parou, porque o maior leva 10 minutos."""
    part = out.with_name(out.name + ".part")
    have = part.stat().st_size if part.exists() else 0
    if have < size:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Range": f"bytes={have}-"})
        with urllib.request.urlopen(req, timeout=60) as r, open(part, "ab" if r.status == 206 else "wb") as f:
            while data := r.read(2 ** 20):
                f.write(data)
                print(f"\r  {out.name}  {100 * f.tell() / size:.0f}%", end="", flush=True)
        print()
    if sha256(part) != sign:
        part.unlink()
        raise ValueError(f"{out.name} chegou diferente do original e foi apagado: rode de novo")
    part.replace(out)


def install(home: Path = HOME, files: dict = FILES) -> None:
    """Deixa a pasta do gerador pronta. Pode rodar de novo: so baixa o que falta."""
    down, program = home / "baixados", home / "programa"
    down.mkdir(parents=True, exist_ok=True)
    ready = (program / "sd-server.exe").exists()
    todo = {n: v for n, v in files.items() if not (down / n).exists() and not (ready and n.endswith(".zip"))}
    need = sum(v[1] for v in todo.values())
    print(f"pasta: {home}\nfalta baixar {need / 1e9:.1f} GB")
    if shutil.disk_usage(home).free < need * 1.25:  # o programa ocupa mais depois de aberto
        raise ValueError(f"falta espaco no disco: libere {need * 1.25 / 1e9:.0f} GB")
    for name, (url, size, sign) in todo.items():
        fetch(url, down / name, size, sign)
    if not ready:
        for name in (n for n in files if n.endswith(".zip")):  # o programa vem por ultimo: sem ele nao esta pronto
            with zipfile.ZipFile(down / name) as z:
                z.extractall(program)
        for name in (n for n in files if n.endswith(".zip")):
            (down / name).unlink()
    print("gerador pronto: abra a interface e va na aba Criar")
