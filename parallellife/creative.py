"""Port of the existing weighted creative rotation; no new creative categories."""
from datetime import date
import math
import random

NUDGES = {'creative': {'unhinged': 'Creative nudge: be delightfully unhinged. Push an unexpectedly playful or beautifully absurd idea without disturbing imagery.', 'sexuality': 'Creative nudge: sexuality and non-explicit adult sexual themes are open creative territory if they inspire an original idea. This may concern other fictional adult characters or the atmosphere and subject of the scene, without involving the reference person. When this nudge is selected, explore a visibly relevant, non-explicit adult premise if permitted; otherwise use a safe alternative. Never infer real intimate traits.', 'location': 'Creative nudge: let a strongly imagined sense of place shape the composition, drawing on any city, country, culture or invented world. A caption is never required.', 'occasion': 'Creative nudge: build the visible premise around a genuinely known occasion near the date if relevant; otherwise invent a fictional occasion without claiming a real holiday.', 'novelty': 'Creative nudge: depart sharply from the recent visual language and storytelling approach. Invent a new aesthetic rather than choosing from a list.'}, 'presence': {'discoverable': 'Composition nudge: integrate the reference person as a subtle, discoverable part of a wider scene. Preserve their identity, but let the world share the attention.', 'shared-focus': 'Composition nudge: give the scene or other characters meaningful visual weight alongside the reference person.'}, 'season': {'seasonal': 'Seasonal nudge: explore a genuinely relevant seasonal or cultural atmosphere, celebration or approaching occasion suggested by the calendar date. Combine it with other directions when useful. Choose a different premise freely if nothing fits. Do not assume actual local weather.'}, 'detail': {'rich': 'Detail nudge: create an exceptionally rich, intricate image that rewards repeated viewing. Invent many meaningful small details and coherent textures, secondary stories and discoveries across the composition, including beyond the main subject. Favor visual craftsmanship over random clutter; preserve a coherent composition and readable wallpaper.'}}


def direction(base: str, today: date, prior: dict | None = None,
              rolls: tuple[int, int, int, int] | None = None) -> dict:
    if rolls is None:
        rolls = tuple(random.randrange(100) for _ in range(4))
    if len(rolls) != 4 or any(type(r) is not int or not 0 <= r < 100 for r in rolls):
        raise ValueError("Four rolls in 0..99 required")
    old = prior.get("misses", {}) if isinstance(prior, dict) else {}
    if not isinstance(old, dict):
        old = {}
    distance = min(abs((today - date(year, month, day)).days)
                   for year in range(max(1, today.year - 1), min(9999, today.year + 1) + 1)
                   for month, day in ((12, 25), (1, 1)))
    season = 15 + round(30 * max(0, 1 - distance / 35))
    groups = {
        "creative": {"unhinged": 10, "sexuality": 8, "location": 7,
                     "occasion": 7, "novelty": 8, "free": 60},
        "presence": {"discoverable": 20, "shared-focus": 10, "free": 70},
        "season": {"seasonal": season, "free": 100 - season},
        "detail": {"rich": 25, "free": 75},
    }
    selected, misses = {}, {}
    for (group, weights), roll in zip(groups.items(), rolls):
        ages = {name: old.get(f"{group}.{name}", 0) for name in weights}
        ages = {name: age if type(age) is int and 0 <= age <= 1000 else 0
                for name, age in ages.items()}
        tickets = {name: weight + 2 * ages[name] for name, weight in weights.items()}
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
    return {"text": "\n\n".join(parts), "creativeMode": selected["creative"],
            "presenceMode": selected["presence"], "rotation": {"selected": selected, "misses": misses}}
