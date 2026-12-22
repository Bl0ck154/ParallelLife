"""Weighted creative rotation: optional nudges for theme, prominence, season, detail and realism."""
from datetime import date
import math
import random

NUDGES = {
    "creative": {
        "unhinged": "Creative nudge: be delightfully unhinged. Push an unexpectedly playful or beautifully "
                    "absurd idea without disturbing imagery.",
        "glamour": "Creative nudge: glamour and attraction between adults. Make allure the visible heart of the "
                   "image, as a fashion editorial, a screen romance or a night at the cabaret would: charged "
                   "glances, confident poses, beautiful fabric and skin, evening wear, swimwear or boudoir "
                   "elegance. Everyone involved is clearly an adult, and the result is tasteful and non-explicit. "
                   "The reference person may take part or simply be passing through. Commit to the mood instead of "
                   "replacing it with an unrelated harmless scene, and never infer anyone's real private life. "
                   "Skip this nudge completely if anyone in the reference photographs could be under 18.",
        "location": "Creative nudge: let a strongly imagined sense of place shape the composition, drawing on any "
                    "city, country, culture or invented world. A caption is never required.",
        "occasion": "Creative nudge: build the visible premise around a genuinely known occasion near the date if "
                    "relevant; otherwise invent a fictional occasion without claiming a real holiday.",
        "novelty": "Creative nudge: depart sharply from the recent visual language and storytelling approach. "
                   "Invent a new aesthetic rather than choosing from a list.",
    },
    "presence": {
        "discoverable": "Composition nudge: integrate the reference person as a subtle, discoverable part of a wider "
                        "scene. Preserve their identity, but let the world share the attention.",
        "shared-focus": "Composition nudge: give the scene or other characters meaningful visual weight alongside "
                        "the reference person.",
        "close": "Composition nudge: come close. A private, intimate scale with very few elements and no crowd, "
                 "where a face, a gesture or a single object carries the picture.",
    },
    "season": {
        "seasonal": "Seasonal nudge: explore a genuinely relevant seasonal or cultural atmosphere, celebration or "
                    "approaching occasion suggested by the calendar date. Combine it with other directions when "
                    "useful. Choose a different premise freely if nothing fits. Do not assume actual local weather.",
    },
    "detail": {
        "rich": "Detail nudge: create an exceptionally rich, intricate image that rewards repeated viewing. Invent "
                "many meaningful small details and coherent textures, secondary stories and discoveries across the "
                "composition, including beyond the main subject. Favor visual craftsmanship over random clutter; "
                "preserve a coherent composition and readable wallpaper.",
        "simple": "Detail nudge: keep it strikingly simple. One clear idea, few elements, generous calm space and "
                  "nothing decorative that the idea does not need.",
    },
    "rendering": {
        "photographic": "Rendering nudge: this must look like a real photograph that someone took. Believable lens "
                        "and light, natural skin and materials, small imperfections, nothing smooth, glossy or "
                        "over-detailed. If the premise is impossible, show it as if it truly stood before the camera. "
                        "The kind of photography is yours to invent; do not repeat the kind used recently.",
        "crafted": "Rendering nudge: make this clearly not a photograph. Commit to one physical, graphic or animated "
                   "medium with its own honest marks and limits, and stay away from the generic glossy digital "
                   "fantasy illustration look.",
    },
}


# Last word in the prompt unless the owner switched glamour on (setup --glamour on, or /GLAMOUR=1 for the installer).
WITHOUT_GLAMOUR = ("HOUSEHOLD SETTING, overrides everything above: glamour, romance, flirtation and attraction are off. "
                   "Nobody in the image is alluring, seductive, kissing or in a romantic pairing, and everyone wears "
                   "ordinary, modest clothing that suits the scene. No swimwear, lingerie, boudoir or nudity, also not in "
                   "artworks, posters or statues inside the scene. Keep every other kind of boldness, humor and invention.")


def preferences(records: list[dict]) -> dict[str, float]:
    """How thumbs change the chance of each nudge: {"creative.novelty": 0.8, ...}.

    Every dislike takes a fifth off and a like gives it back, within limits: a style becomes
    rarer or more frequent but is never excluded, so it can still win the owner over later.
    "free" is the absence of a nudge, so a rating says nothing about it.
    """
    scores = {}
    for record in records:
        vote = {"like": 1, "dislike": -1}.get(record.get("rating"))
        rotation = record.get("creativeRotation")
        selected = rotation.get("selected") if isinstance(rotation, dict) else None
        if vote is None or not isinstance(selected, dict):
            continue
        for group, name in selected.items():
            if isinstance(name, str) and name in NUDGES.get(group, {}):
                key = f"{group}.{name}"
                scores[key] = scores.get(key, 0) + vote
    return {key: min(2.5, max(0.25, 1.25 ** score)) for key, score in scores.items() if score}


def direction(base: str, today: date, prior: dict | None = None,
              rolls: tuple[int, ...] | None = None, *, glamour: bool = True,
              liking: dict[str, float] | None = None) -> dict:
    if rolls is None:
        rolls = tuple(random.randrange(100) for _ in range(5))
    if len(rolls) != 5 or any(type(r) is not int or not 0 <= r < 100 for r in rolls):
        raise ValueError("Five rolls in 0..99 required")
    old = prior.get("misses", {}) if isinstance(prior, dict) else {}
    if not isinstance(old, dict):
        old = {}
    distance = min(abs((today - date(year, month, day)).days)
                   for year in range(max(1, today.year - 1), min(9999, today.year + 1) + 1)
                   for month, day in ((12, 25), (1, 1)))
    season = 10 + round(20 * max(0, 1 - distance / 35))
    groups = {
        "creative": {"unhinged": 10, "glamour": 8, "location": 7,
                     "occasion": 7, "novelty": 8, "free": 60},
        "presence": {"discoverable": 15, "shared-focus": 10, "close": 20, "free": 55},
        "season": {"seasonal": season, "free": 100 - season},
        "detail": {"rich": 15, "simple": 20, "free": 65},
        "rendering": {"photographic": 50, "crafted": 20, "free": 30},
    }
    if not glamour:
        del groups["creative"]["glamour"]
    groups = {group: {name: weight * (liking or {}).get(f"{group}.{name}", 1) for name, weight in weights.items()}
              for group, weights in groups.items()}
    selected, misses = {}, {}
    for (group, weights), roll in zip(groups.items(), rolls):
        ages = {name: old.get(f"{group}.{name}", 0) for name in weights}
        ages = {name: age if type(age) is int and 0 <= age <= 1000 else 0
                for name, age in ages.items()}
        # Waiting raises the chance too, but no faster than the owner's ratings allow.
        tickets = {name: weight + 2 * ages[name] * (liking or {}).get(f"{group}.{name}", 1)
                   for name, weight in weights.items()}
        overdue = [name for name, weight in weights.items() if ages[name] >= math.ceil(200 / weight)]
        if overdue:
            choice = max(overdue, key=ages.get)
        else:
            target = roll * sum(tickets.values()) / 100
            cumulative = 0
            for name, count in tickets.items():
                cumulative += count
                if target < cumulative:
                    choice = name
                    break
        selected[group] = choice
        misses.update({f"{group}.{name}": 0 if name == choice else min(1000, age + 1)
                       for name, age in ages.items()})
    weekdays = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
    parts = [base.rstrip(), f"Local calendar date: {today.isoformat()} ({weekdays[today.weekday()]}). "
             "This is optional creative context, not a required theme. Do not invent a holiday."]
    for group, choice in selected.items():
        if choice in NUDGES[group]:
            parts.append(NUDGES[group][choice])
    active = [f"{group}={choice}" for group, choice in selected.items() if choice != "free"]
    if active:
        parts.append("SELECTED CREATIVE EMPHASIS: " + ", ".join(active) + ". "
                     "Treat these selected nudges as the main creative starting point, not background suggestions. "
                     "Express each applicable nudge through visible choices in the actual image-tool prompt. "
                     "Invent the specific subject, medium and story freely; respect identity, safety and desktop readability. "
                     "If a nudge is unsuitable, adapt its intent rather than forcing it.")
    if not glamour:
        parts.append(WITHOUT_GLAMOUR)
    return {"text": "\n\n".join(parts), "creativeMode": selected["creative"],
            "presenceMode": selected["presence"], "rotation": {"selected": selected, "misses": misses}}
