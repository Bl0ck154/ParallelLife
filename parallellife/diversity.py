"""Local visual novelty guidance. No scenario catalog, extra model call, or photo upload."""
from __future__ import annotations

import random
from pathlib import Path
from statistics import mean

from PIL import Image

from .state import plain


def signature(path: Path) -> dict[str, float]:
    """Describe actual rendered wallpaper colors, not the model's claimed style."""
    plain(path)
    with Image.open(path) as image:
        if image.format not in ("PNG", "JPEG") or image.width * image.height > 64_000_000:
            raise ValueError("Invalid history image.")
        image.thumbnail((64, 64))
        with image.convert("RGB") as rgb:
            pixels = list(rgb.get_flattened_data() if hasattr(rgb, "get_flattened_data") else rgb.getdata())
    return {
        "lightness": round(mean((.2126*r + .7152*g + .0722*b)/255 for r,g,b in pixels), 3),
        "warmth": round(mean((r-b)/255 for r,g,b in pixels), 3),
        "chroma": round(mean((max(p)-min(p))/255 for p in pixels), 3),
    }


def history_signatures(archive: Path, records: list[dict]) -> list[dict[str, float]]:
    result = []
    for record in records[:4]:
        try:
            name = record["imageFile"]
            if not isinstance(name, str) or Path(name).name != name or Path(name).suffix.lower() not in (".png", ".jpg"):
                continue
            result.append(signature(archive / name))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return result


def guidance(recent: list[dict[str, float]], *, rng=None) -> dict:
    """Continuous exploratory controls, biased away from the latest visual cluster."""
    rng = rng or random.SystemRandom()
    baseline = {key: mean(x[key] for x in recent) for key in ("lightness", "warmth", "chroma")} if recent else None
    if baseline:
        # Contrast against observed images, not merely different text concepts.
        bright = baseline["lightness"] < .5
        warm = baseline["warmth"] < 0
        vivid = baseline["chroma"] < .34
    else:
        bright, warm, vivid = (rng.random() >= .5 for _ in range(3))
    # Vary spatial emphasis independently; no fixed subject, story, genre or style.
    target = {
        "lightness": round(rng.uniform(.62,.85) if bright else rng.uniform(.18,.38), 2),
        "warmth": round(rng.uniform(.12,.32) if warm else rng.uniform(-.32,-.12), 2),
        "chroma": round(rng.uniform(.38,.60) if vivid else rng.uniform(.08,.27), 2),
        "horizontalEmphasis": round(rng.uniform(.08,.92), 2),
    }
    text = (
        "VISUAL NOVELTY: the subject and setting are completely open, but do not recycle the visual "
        "formula of recent wallpapers. Invent a fundamentally different visual language and story. "
        f"Prefer {'high-key, luminous' if bright else 'low-key, subdued'} overall lighting; "
        f"{'warm-leaning' if warm else 'cool-leaning'} color relationships; "
        f"{'more saturated' if vivid else 'more restrained'} chroma. "
        f"As loose palette guidance, aim near {target['lightness']:.2f} on a 0–1 overall lightness scale, "
        f"{target['warmth']:+.2f} warm/cool balance, and {target['chroma']:.2f} chroma. "
        f"Explore a focal balance around {round(target['horizontalEmphasis']*100)}% of frame width "
        "(a loose composition cue, not a required person position). "
        "Change at least three major visible dimensions relative to the recent concepts: lighting/color, "
        "composition/camera/subject scale, and artistic treatment or scene structure. "
        "Do not substitute a different backdrop into the same portrait formula. "
        "Do not habitually reserve the whole left side as dark negative space. "
        "Keep recognizable identity and practical desktop readability. These are exploratory directions, "
        "not a prescribed genre or fixed scenario; choose the specific visual approach yourself."
    )
    return {"target": target, "recentMean": baseline, "sampleCount": len(recent), "text": text}
