"""turn a list of png screenshots into one looping gif with pillow"""

import io
from pathlib import Path

from PIL import Image


def frames_to_gif(pngs: list[bytes], out: Path, width: int = 900, ms: int = 1500) -> tuple[int, tuple[int, int]]:
    if not pngs:
        raise ValueError("no frames")
    frames = []
    for png in pngs:
        img = Image.open(io.BytesIO(png)).convert("RGB")
        h = round(img.height * width / img.width)  # keep the aspect ratio
        frames.append(img.resize((width, h), Image.LANCZOS))
    size = frames[0].size
    frames = [f if f.size == size else f.resize(size, Image.LANCZOS) for f in frames]  # a gif has one canvas size
    pal = [f.quantize(colors=128, method=Image.MEDIANCUT) for f in frames]  # 128 colors is plenty for a white page with charts
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    pal[0].save(out, save_all=True, append_images=pal[1:], duration=ms, loop=0, optimize=True)  # loop 0 means forever
    return len(pal), size
