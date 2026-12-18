"""Make the Series wizard's card illustrations with Cloudflare Workers AI (FLUX.1 schnell, free daily allowance).

    ENVIRONMENT=production .venv/Scripts/python.exe scripts/make_series_covers.py [key ...] [--seeds N]

Writes frontend/public/series/topic-<key>.webp and art-<key>.webp. Topic covers share one 3D look so the grid
feels like a set; art-style samples show the same scene in each style so the difference is easy to see.
With --seeds N it makes N candidates per card (…-1.webp, -2.webp) to pick from by hand.
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import SessionLocal  # noqa: E402
from app.modules.series.catalog import ART_STYLES  # noqa: E402
from app.providers import images  # noqa: E402
from app.security import get_secret  # noqa: E402

OUT = Path(__file__).resolve().parents[2] / "frontend" / "public" / "series"

LOOK = ("premium stylised 3D render, miniature diorama, soft volumetric cinematic lighting, rich jewel-tone colours, "
        "glowing accents, shallow depth of field, dark atmospheric background, highly detailed, charming, no text, "
        "no letters, no watermark, no logo")

TOPICS = {
    "history_people": "an explorer's desk at night: a glowing antique globe, a bronze bust wearing a laurel wreath, "
                      "a quill, wax-sealed letters and a brass telescope, warm candlelight",
    "myths": "a majestic white winged pegasus soaring out of storm clouds, a golden lightning bolt, a tiny marble "
             "Greek temple on a mountain peak below, epic and magical",
    "true_stories": "a tiny wooden lifeboat with a lantern drifting on a vast glowing turquoise ocean under an "
                    "enormous moon, a distant lighthouse beam, hopeful",
    "mysteries": "a vintage radio receiver glowing on a dusty desk beside a map pinned with red string, a "
                 "magnifying glass and an old photograph, a strange green light through the window",
    "scary": "a small campfire in a dark misty forest at night, crooked trees, pairs of glowing yellow eyes "
             "watching between the trunks, a full moon, eerie but cosy",
    "stoic": "a serene white marble philosopher statue sitting calmly on a cliff edge above a sea of golden clouds "
             "at sunrise, peaceful and wise",
    "science": "a floating astronaut helmet whose visor reflects a spiral galaxy, small planets and a glowing DNA "
               "helix orbiting around it, sparkling particles, wonder",
    "events": "a large ornate brass hourglass; inside the falling sand forms tiny landmarks: pyramids, a castle, "
              "a steam train and a rocket launching, dramatic light",
    "morals": "a wise little fox and a tiny tortoise sharing a glowing lantern on a mossy log in an enchanted "
              "storybook forest, fireflies, heartwarming",
    "custom": "a magical open book with colourful ideas swirling out of the pages: stars, tiny planets, a paper "
              "boat, a lightbulb and musical notes, sparkling and inventive",
}

# a scene with no signs or carvings: FLUX tends to write gibberish letters on anything that could hold text
ART_SCENE = ("a lone cloaked traveller with a staff on a winding cliff path, looking at a distant castle on a "
             "mountain peak under a dramatic glowing sky, wide shot")


def save(data: bytes, path: Path, aspect: float, width: int) -> None:
    im = Image.open(io.BytesIO(data)).convert("RGB")
    w, h = im.size
    ch = int(round(w / aspect))
    top = max(0, int((h - ch) * 0.45))  # keep a little more of the upper half (skies, faces)
    im = im.crop((0, top, w, top + ch)).resize((width, int(round(width / aspect))), Image.LANCZOS)
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path, "WEBP", quality=82, method=6)
    print("wrote", path.name, path.stat().st_size // 1024, "KB")


def main(argv: list[str]) -> None:
    seeds = 1
    if "--seeds" in argv:
        i = argv.index("--seeds")
        seeds = int(argv[i + 1])
        argv = argv[:i] + argv[i + 2:]
    only = set(argv)
    db = SessionLocal()
    key, acct = get_secret(db, "CLOUDFLARE_API_TOKEN"), get_secret(db, "CLOUDFLARE_ACCOUNT_ID")
    if not key or not acct:
        sys.exit("Cloudflare Workers AI isn't set up (Admin → Integrations)")
    jobs = [(f"topic-{k}", f"{v}. {LOOK}", 16 / 10, 640) for k, v in TOPICS.items()]
    jobs += [(f"art-{k}", f"{ART_SCENE}, {a['prompt']}, no text, no letters, no signs, no watermark", 16 / 10, 480)
             for k, a in ART_STYLES.items()]
    for name, prompt, aspect, width in jobs:
        if only and name not in only and name.split("-", 1)[1] not in only:
            continue
        for n in range(seeds):
            suffix = f"-{n + 1}" if seeds > 1 else ""
            # FLUX schnell on Workers AI takes no seed, so each call is a fresh variation
            save(images.cloudflare_raw(prompt, key, acct, steps=8), OUT / f"{name}{suffix}.webp", aspect, width)


if __name__ == "__main__":
    main(sys.argv[1:])
