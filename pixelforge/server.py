"""
Interface no navegador: um servidor local que traduz entre JSON e os modulos.

O servidor nao guarda desenho nenhum: a tela manda o sprite, recebe o resultado.
Toda regra (ler, salvar, animar, tracar) continua em um lugar so, e a interface
nao tem como dar um resultado diferente da linha de comando.
"""

from __future__ import annotations

import base64
import contextlib
import io
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import webbrowser
import zipfile
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
from PIL import Image

from .anim import PRESETS, Anim, pose, preset
from .colors import RAMP_LONG, TRANSPARENT, format_color, parse_color
from .gen import KINDS, Generator, backdrop, describe, draw_side, image_side, key_color, prompt, reference
from .model import Sprite
from .palette import load_palette
from .sheet import TRES_MARK, save_gif, save_sheet
from .trace import choose_grid, trace

HERE = Path(__file__).resolve().parent / "ui"
EXAMPLES = HERE.parent.parent / "exemplos"
FILES = {"/": ("index.html", "text/html"), "/app.css": ("app.css", "text/css")}
FILES |= {f"/{n}.js": (f"{n}.js", "text/javascript") for n in ("app", "view", "store", "anim", "create")}
MAX_BODY = 64 * 2 ** 20
MAX_CELLS = 300_000
GEN = Generator()


# --------------------------------------------------------------------------
# sprite <-> JSON
# --------------------------------------------------------------------------
def to_json(sp: Sprite) -> dict:
    return {
        "name": sp.name,
        "mirror": sp.mirror,
        "grid": [r.ljust(sp.width, TRANSPARENT) for r in sp.grid],
        "palette": [{"s": s, "c": format_color(c), "note": sp.notes.get(s, "")}
                    for s, c in sp.palette.items()],
        "anims": [{"name": a.name, "fps": a.fps, "loop": a.loop, "air": a.air,
                   "frames": [{"hold": f.hold, "moves": "  ".join(m.text for m in f.moves), "note": f.note}
                              for f in a.frames]} for a in sp.anims],
    }


def from_json(d: dict) -> Sprite:
    anims = []
    for a in d.get("anims", []):
        if not re.fullmatch(r"[^\s;]+", a["name"]):
            raise ValueError("o nome da animacao nao pode ter espaco nem ponto e virgula")
        anim = Anim(a["name"], int(a["fps"]), bool(a["loop"]), bool(a["air"]))
        for f in a["frames"]:
            anim.add_line(f"{f['hold']} {f['moves']} ; {f.get('note', '')}")
        anims.append(anim)
    sp = Sprite(list(d["grid"]), {p["s"]: parse_color(p["c"]) for p in d["palette"]},
                " ".join(d["name"].split()) or "sprite", bool(d.get("mirror")), anims)
    sp.notes = {p["s"]: p.get("note", "") for p in d["palette"]}
    # reler o proprio texto passa pelas mesmas conferencias de um arquivo aberto
    checked = Sprite.loads(sp.dumps())
    checked.mirror = sp.mirror
    return checked


def answer(sp: Sprite) -> dict:
    """O que a tela precisa depois de qualquer mudanca."""
    rows = [r.ljust(sp.width, TRANSPARENT) for r in sp.grid]
    frames = []
    for a in sp.anims:
        posed = [pose(rows, f.moves) for f in a.frames]
        frames.append([{"grid": g, "lost": lost} for g, lost in posed])
    used = Counter(c for r in rows for c in r)
    return {"sprite": to_json(sp), "text": sp.dumps(), "frames": frames,
            "used": dict(used), "size": [sp.width, sp.height]}


# --------------------------------------------------------------------------
# acoes
# --------------------------------------------------------------------------
def data_bytes(url: str) -> bytes:
    return base64.b64decode(url.partition(",")[2] or url)


def read_palette(d: dict | None):
    if not d:
        return None
    # load_palette decide o formato pela extensao, entao precisa de um arquivo
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / file_name(d["name"])
        path.write_text(d["text"], encoding="utf-8")
        return load_palette(path)


def do_trace(d: dict) -> dict:
    raw = data_bytes(d["image"])
    try:
        arr = np.array(Image.open(io.BytesIO(raw)).convert("RGBA"))
    except OSError:
        raise ValueError("nao consegui abrir esta imagem: use PNG, JPG, WEBP ou GIF") from None
    start = time.perf_counter()
    cols, rows, colors = (int(d[k]) if d.get(k) else None for k in ("cols", "rows", "colors"))
    smooth = d.get("smooth")  # None: a tela ainda nao escolheu
    xs, ys, cell, flat = choose_grid(arr, cols, rows, smooth)
    if (len(xs) - 1) * (len(ys) - 1) > MAX_CELLS:
        raise ValueError("grade grande demais: diminua colunas e linhas" if flat or (cols and rows) else
                         "nao achei os blocos desta imagem: marque Imagem lisa ou informe colunas e linhas")
    log = io.StringIO()
    with contextlib.redirect_stderr(log):
        sp = trace(io.BytesIO(raw), cols, rows, colors, d.get("bg") or None, d["name"],
                   read_palette(d.get("palette")), smooth)
    notes = [ln.strip().removeprefix("aviso: ") for ln in log.getvalue().splitlines() if "aviso:" in ln]
    return {**answer(sp), "xs": xs.tolist(), "ys": ys.tolist(), "cell": [round(c, 1) for c in cell], "smooth": flat,
            "warnings": notes, "ms": round((time.perf_counter() - start) * 1000)}


def do_open(d: dict) -> dict:
    sp = Sprite.loads(d["text"].lstrip("\ufeff"))
    sp.name = d.get("name") or sp.name
    return answer(sp)


def do_sync(d: dict) -> dict:
    return answer(from_json(d["sprite"]))


def do_new(d: dict) -> dict:
    w, h = int(d["width"]), int(d["height"])
    if not (1 <= w <= 256 and 1 <= h <= 256):
        raise ValueError("a grade vai de 1 a 256 em cada lado")
    colors = read_palette(d.get("palette")) or {
        "@": "#1a1a2e", "M": "#7f5af0", "S": "#e94560", "T": "#f9c74f",
        "o": "#4ade80", "-": "#2cb1bc", ":": "#f2f2f2"}
    pal = {TRANSPARENT: (0, 0, 0, 0)}
    pal |= {s: parse_color(c) if isinstance(c, str) else c for s, c in colors.items()}
    return answer(Sprite([TRANSPARENT * w] * h, pal, d.get("name") or "novo"))


def do_mirror(d: dict) -> dict:
    sp = from_json(d["sprite"])
    if d.get("off"):
        sp.mirror = False
        return {**answer(sp), "changed": 0}
    changed = sp.fold(d.get("side", "left"))
    return {**answer(sp), "changed": changed}


def do_pad(d: dict) -> dict:
    sp = from_json(d["sprite"])
    sp.pad(*(int(d.get(k) or 0) for k in ("left", "top", "right", "bottom")))
    return answer(sp)


def do_preset(d: dict) -> dict:
    sp = from_json(d["sprite"])
    if any(a.name == d["preset"] for a in sp.anims):
        raise ValueError(f"ja existe uma animacao chamada {d['preset']}")
    sp.anims.append(preset(d["preset"], [r.ljust(sp.width, TRANSPARENT) for r in sp.grid]))
    return answer(sp)


def file_name(name: str) -> str:
    """So o nome, sem pasta: vem da tela e vira arquivo no disco."""
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .") or "sprite"


def do_export(d: dict) -> dict:
    """Grava numa pasta, ou devolve o arquivo para o navegador baixar."""
    kind, outline = d["kind"], d.get("outline") or None
    sprites = [from_json(s) for s in d["sprites"]]
    sp, name = sprites[0], file_name(d["name"])
    scale = int(d.get("scale") or 1)
    if not 1 <= scale <= 64:
        raise ValueError("a escala vai de 1 a 64")
    ext = {"sprite": [".sprite"], "png": [".png"], "gif": [".gif"],
           "sheet": [".png", ".json", ".tres"]}[kind]

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / (name + ext[0])
        if kind == "sprite":
            sp.save(out)
        elif kind == "png":
            sp.render(out, scale, outline)
        elif kind == "gif":
            save_gif(sp, out, d.get("anim") or None, scale, outline)
        else:
            stems = [file_name(s.name) for s in sprites]
            twice = [s for s, n in Counter(stems).items() if n > 1]
            if twice:
                raise ValueError(f"dois sprites se chamam {twice[0]}: mude o nome de um deles")
            if d.get("folder"):
                keep = Path(d["folder"]) / f"{name}.tres"
                if keep.exists():  # save_sheet preserva o uid do arquivo antigo
                    out.with_suffix(".tres").write_bytes(keep.read_bytes())
            save_sheet(dict(zip(stems, sprites)), out, outline, force=True)
        made = [out.with_suffix(e) for e in ext]

        if not d.get("folder"):
            if len(made) == 1:
                blob, label = out.read_bytes(), out.name
            else:
                buf = io.BytesIO()
                with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                    for f in made:
                        z.write(f, f.name)
                blob, label = buf.getvalue(), name + ".zip"
            shown = base64.b64encode(out.read_bytes()).decode()
            return {"file": label, "data": base64.b64encode(blob).decode(), "preview": shown}

        folder = Path(d["folder"])
        if not folder.is_dir():
            raise ValueError(f"a pasta {folder} nao existe")
        there = [f.name for f in made if (folder / f.name).exists()]
        # refazer a propria folha e o uso normal; qualquer outro arquivo com esse
        # nome pode ser a imagem original ou um desenho corrigido a mao
        tres = folder / f"{name}.tres"
        ours = kind == "sheet" and tres.exists() and TRES_MARK in tres.read_text(encoding="utf-8", errors="replace")
        if there and not ours and not d.get("force"):
            return {"exists": there, "folder": str(folder)}
        for f in made:
            (folder / f.name).write_bytes(f.read_bytes())
        return {"saved": [str(folder / f.name) for f in made]}


def do_folder(d: dict) -> dict:
    """Janela do sistema para escolher a pasta; o navegador nao conta o caminho."""
    code = ("import sys, tkinter as tk; from tkinter import filedialog as f; r = tk.Tk(); r.withdraw(); "
            "r.attributes('-topmost', True); sys.stdout.buffer.write("
            "(f.askdirectory(parent=r, initialdir=sys.argv[1] or None, title='Onde gravar') or '').encode())")
    done = subprocess.run([sys.executable, "-c", code, d.get("start") or ""], capture_output=True)
    if done.returncode:
        raise ValueError("nao consegui abrir a janela de pastas: escreva o caminho")
    return {"folder": str(Path(done.stdout.decode())) if done.stdout else ""}


def do_generator(d: dict) -> dict:
    if d.get("off"):
        GEN.stop()
    return {"missing": GEN.missing(), "on": GEN.on, "home": str(GEN.home)}


def do_draw(d: dict) -> dict:
    """So a imagem: quem a transforma em grade e o mesmo trace de qualquer outra."""
    # ao virar, o texto ja vem com os campos dentro, e por isso cabe mais
    text, view = (" ".join((d.get(k) or "").split())[:1400] for k in ("text", "view"))
    kind = d.get("kind") if d.get("kind") in KINDS else "personagem"
    text = text.strip(" ,.;")
    if text and not view:
        text = describe(text, kind, d.get("details"))
    ref, key, cells = None, key_color(text), int(d.get("cells") or 0)
    if view:
        sp = from_json(d["sprite"])
        cells = max(sp.width, sp.height)
        if not sp.to_array()[:, :, 3].any():
            raise ValueError("a grade esta vazia: nao ha o que virar")
        if cells <= 128:
            key = key_color(text, [c for c in sp.palette.values() if c[3]])
            ref = reference(sp, key, cells)
    elif not text:
        raise ValueError("escreva o que desenhar")
    if not 1 <= cells <= 128:
        raise ValueError("a IA desenha em grades de ate 128 pixels de lado")
    ask, seed = prompt(text, key, kind, view), int(d["seed"])
    png = draw_side(GEN, ask, sp, key, cells, seed) if view == "lado" else GEN.draw(ask, image_side(cells), seed, ref)
    return {"image": "data:image/png;base64," + base64.b64encode(png).decode(), "cells": cells, "text": text,
            "bg": "#%02x%02x%02x" % backdrop(png),
            # acima disso so aparecem pretos quase iguais, ruins de corrigir a mao
            "colors": 16 if cells <= 64 else 24}


ACTIONS = {"trace": do_trace, "open": do_open, "sync": do_sync, "new": do_new, "mirror": do_mirror,
           "pad": do_pad, "preset": do_preset, "export": do_export, "folder": do_folder,
           "generator": do_generator, "draw": do_draw}
# esperam a pessoa ou a placa de video: nao podem travar o resto
SLOW = (do_folder, do_generator, do_draw)
# o trace captura o stderr do processo inteiro, entao so um de cada vez
BUSY = threading.Lock()


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------
class Server(ThreadingHTTPServer):
    daemon_threads = True
    # no Windows, reusar o endereco deixa dois servidores na mesma porta
    allow_reuse_address = os.name != "nt"

    def __init__(self, port: int):
        super().__init__(("127.0.0.1", port), Handler)
        self.token = secrets.token_urlsafe(16)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_port}/"


class Handler(BaseHTTPRequestHandler):
    server: Server

    def log_message(self, *args) -> None:
        pass

    def reply(self, body: bytes, kind: str = "application/json", status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind + ("; charset=utf-8" if "image" not in kind else ""))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data: blob:; "
                         "style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def ours(self) -> bool:
        # um site aberto em outra aba consegue mandar pedidos para 127.0.0.1, e
        # esta interface grava arquivos: so vale quem chegou pelo endereco certo
        return self.headers.get("Host") in {f"{h}:{self.server.server_port}" for h in ("127.0.0.1", "localhost")}

    def do_GET(self) -> None:
        path = self.path.partition("?")[0]
        if not self.ours():
            return self.reply(b"{}", status=403)
        if path in FILES:
            name, kind = FILES[path]
            body = (HERE / name).read_text(encoding="utf-8")
            if name == "index.html":
                setup = json.dumps({"token": self.server.token, "ramp": RAMP_LONG, "presets": list(PRESETS)})
                body = body.replace("__SETUP__", setup.replace("&", "&amp;").replace('"', "&quot;")
                                    .replace("<", "&lt;"))
            return self.reply(body.encode(), kind)
        example = {"/exemplo.png": "falsa_pixelart.png", "/exemplo.sprite": "slime_animado.sprite"}.get(path)
        if example and (EXAMPLES / example).exists():
            return self.reply((EXAMPLES / example).read_bytes(),
                              "image/png" if example.endswith("png") else "text/plain")
        self.reply(b"{}", status=404)

    def do_POST(self) -> None:
        action = ACTIONS.get(self.path.removeprefix("/api/"))
        size = int(self.headers.get("Content-Length") or 0)
        if not self.ours() or not secrets.compare_digest(self.headers.get("X-Token") or "", self.server.token):
            return self.reply(b'{"error": "pedido recusado"}', status=403)
        if not action or size > MAX_BODY:
            return self.reply(b'{"error": "pedido invalido ou grande demais"}', status=400)
        try:
            data = json.loads(self.rfile.read(size))
            if action in SLOW:
                result = action(data)
            else:
                with BUSY:
                    result = action(data)
            status = 200
        except (ValueError, OSError) as e:
            result, status = {"error": str(e)}, 422
        except Exception as e:  # um defeito aqui nao pode derrubar a tela sem dizer nada
            result, status = {"error": f"defeito interno: {type(e).__name__}: {e}"}, 500
        self.reply(json.dumps(result, ensure_ascii=False).encode(), status=status)


def already_open(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=2) as r:
            return b"<title>PixelForge</title>" in r.read()
    except OSError:
        return False


def run(port: int = 8765, browser: bool = True) -> None:
    try:
        server = Server(port)
    except OSError:
        url = f"http://127.0.0.1:{port}/"
        # o navegador guarda os desenhos por endereco: em outra porta a lista
        # apareceria vazia, e pareceria que tudo se perdeu
        if already_open(url):
            print(f"o PixelForge ja esta aberto em {url}")
            if browser:
                webbrowser.open(url)
            return
        server = Server(0)
    print(f"PixelForge aberto em {server.url}\nfeche com Ctrl+C", flush=True)
    if browser:
        webbrowser.open(server.url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        GEN.stop()
        server.server_close()
