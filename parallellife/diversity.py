"""Local visual novelty guidance. No scenario catalog, extra model call, or photo upload."""
from __future__ import annotations

import random
from pathlib import Path
from statistics import mean

from PIL import Image

from .state import plain


WARM_HUES = ("crimson", "brick red", "burnt orange", "amber", "lemon yellow", "olive", "rose pink", "chocolate brown")
# What the initial applies to; without it nearly every scene paired the person with an animal.
DRAW_KINDS = ("an object", "an object", "a structure or vehicle", "a natural phenomenon", "another human character",
              "an animal")
COOL_HUES = ("emerald", "sage green", "teal", "sky blue", "cobalt", "indigo", "violet", "slate gray")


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


def recent_context(records: list[dict], limit: int = 30, prompts: int = 4) -> list[dict]:
    """History for the model: captions, feedback and the look each image already used.

    Captions deliberately avoid style words, so without this the model cannot see that
    yesterday's image was, say, a warm screen print. Records made before styles were
    reported fall back to their image prompt, for the newest few only."""
    # Retain the newest prompt-bearing entries; use spare neutral slots for older
    # explicit ratings instead of silently forgetting feedback on archived images.
    selected = records[:limit]
    slots = [i for i in range(len(selected) - 1, prompts - 1, -1)
             if selected[i].get("rating") not in ("like", "dislike")]
    older = [r for r in records[limit:] if r.get("rating") in ("like", "dislike")][:len(slots)]
    dropped = set(slots[:len(older)])
    selected = [r for i, r in enumerate(selected) if i not in dropped] + older
    result = []
    for index, record in enumerate(selected):
        entry = {key: record.get(key) for key in ("concept", "favorite", "rating")}
        if str(entry["concept"]).startswith("ParallelLife wallpaper (Codex did not return"):
            del entry["concept"]  # placeholder caption: says nothing about the image
        generation = record.get("generation")
        generation = generation if isinstance(generation, dict) else {}
        style, prompt = generation.get("style"), generation.get("reportedImagePrompt")
        if isinstance(style, str) and style.strip():
            entry["style"] = style.strip()
        elif index < prompts and isinstance(prompt, str) and prompt.strip():
            # Full old prompts invite imitation, so they only stand in for a missing style.
            entry["imagePrompt"] = prompt.strip()[:1600]
        for report, planned, max_len in (("style", "plannedStyle", 300), ("imagePrompt", "plannedImagePrompt", 1600)):
            value = generation.get(planned)
            if (index < prompts and report not in entry and not (report == "imagePrompt" and
                    ("style" in entry or "plannedStyle" in entry)) and isinstance(value, str) and value.strip()):
                entry[planned] = value.strip()[:max_len]
        observed = generation.get("visualObserved")
        if isinstance(observed, dict):
            valid = {key: observed[key] for key, low, high in (
                ("lightness", 0, 1), ("warmth", -1, 1), ("chroma", 0, 1))
                if type(observed.get(key)) in (int, float) and low <= observed[key] <= high}
            if valid:
                entry["visualObserved"] = valid
        result.append(entry)
    return result


def guidance(recent: list[dict[str, float]], *, recent_styles: list[str] | None = None, rng=None) -> dict:
    """Continuous exploratory controls, biased away from the latest visual cluster."""
    rng = rng or random.SystemRandom()
    baseline = {key: mean(x[key] for x in recent) for key in ("lightness", "warmth", "chroma")} if recent else None
    if baseline:
        # Contrast against observed images, not merely different text concepts. Only a clear
        # cluster forces the opposite; otherwise each axis is free, so the palette does not
        # swing back and forth between the same two extremes.
        def contrast(value: float, low: float, high: float) -> bool:
            return value < low or (value <= high and rng.random() >= .5)
        bright = contrast(baseline["lightness"], .36, .64)
        warm = contrast(baseline["warmth"], -.1, .1)
        vivid = contrast(baseline["chroma"], .2, .42)
    else:
        bright, warm, vivid = (rng.random() >= .5 for _ in range(3))
    # Vary spatial emphasis independently; no fixed subject, story, genre or style.
    target = {
        "lightness": round(rng.uniform(.62,.85) if bright else rng.uniform(.18,.38), 2),
        "warmth": round(rng.uniform(.12,.32) if warm else rng.uniform(-.32,-.12), 2),
        "chroma": round(rng.uniform(.38,.60) if vivid else rng.uniform(.08,.27), 2),
        "horizontalEmphasis": round(rng.uniform(.08,.92), 2),
    }
    # Only the newest looks matter: judging a month of history kept one correction
    # switched on for weeks and turned it into the next monotonous series.
    styles = [style.strip() for style in (recent_styles or []) if isinstance(style, str) and style.strip()][:4]
    style_break = "STYLE BREAK: make a visibly different kind of picture from the newest wallpapers"
    if styles:
        style_break += ", whose looks were: " + "; ".join(f"({i}) {style[:240]}" for i, style in enumerate(styles, 1))
    style_break += (
        ". Do not repeat their medium together with their kind of scene, camera distance or number of people. "
        "Do not hide a repeated formula behind a new subject or place."
    )
    # Asked to "be different", a model still returns to its few favourite ideas, so the
    # randomness is drawn here. Letters and a hue add it without any catalog of subjects.
    letters = {key: rng.choice("ABCDEFGHIKLMNOPRSTW") for key in ("subject", "setting", "action", "medium")}
    kind = rng.choice(DRAW_KINDS)
    hue = rng.choice(WARM_HUES if warm else COOL_HUES)
    text = (
        "VISUAL NOVELTY: the subject and setting are completely open, but do not recycle the visual "
        "formula of recent wallpapers. "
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
        "not a prescribed genre or fixed scenario; choose the specific visual approach yourself.\n\n"
        + style_break
        + "\n\nRANDOM DRAW (this image only): build the premise from these initials instead of the first idea that "
        f"comes to mind. Besides the reference person, the scene centers on {kind} starting with {letters['subject']}; the setting "
        f"starts with {letters['setting']}, and the main action starts with {letters['action']} (all in English). "
        f"If the image is not a photograph, its medium starts with {letters['medium']}. The dominant color is {hue}. "
        "Prefer unexpected words over the obvious ones and make them belong together in one coherent, appealing scene. "
        "The selected creative emphasis still leads. Never mention the initials or show letters in the image."
    )
    return {"target": target, "draw": {**letters, "kind": kind, "hue": hue}, "recentMean": baseline, "sampleCount": len(recent),
            "text": text}
