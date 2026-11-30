"""Pure, testable UI data helpers."""
from pathlib import Path
from .state import plain
from .worker import canonical_id

def references(root: Path) -> list[Path]:
    folder = root / "references"
    if not folder.exists() and not folder.is_symlink():
        return []
    plain(folder)
    return sorted(p for p in folder.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png"))


def gallery_image(root: Path, record: dict) -> Path:
    ident = canonical_id(record["id"])
    filename = record["imageFile"]
    if filename not in (ident + ".jpg", ident + ".png"):
        raise ValueError("Invalid gallery path.")
    path = root / "wallpapers" / filename
    plain(path)
    if not path.is_file():
        raise ValueError("Gallery image is missing.")
    return path


def record_details(record: dict) -> str:
    fields = [record["concept"], f'{record["createdUtc"]} | {record["width"]} × {record["height"]}',
              "Favorite" if record["favorite"] else "", record["rating"] or ""]
    metadata = record.get("generation")
    if isinstance(metadata, dict):
        for label, key in (("Reported image prompt (not independently verified)", "reportedImagePrompt"),
                           ("Creative instructions", "directorPrompt")):
            value = metadata.get(key)
            if isinstance(value, str) and value:
                fields += [label + ":", value]
        if isinstance(metadata.get("generationSeconds"), (float, int)):
            fields.append(f'Generation: {metadata["generationSeconds"]} s')
    return "\n\n".join(str(v) for v in fields if v)




def diagnostic_summary(report: dict, synthetic: bool = False) -> str:
    if report.get("ok"):
        if synthetic:
            size = report.get("imageSize", [])
            if len(size) == 2:
                return f"Synthetic image received: {size[0]} × {size[1]}. File isolation is not yet verified."
            return "Synthetic image test passed. File isolation is not yet verified."
        selected = report.get("selected", {})
        return f"Signed in with ChatGPT · {selected.get('version', '')} · {selected.get('store', '')}"
    if report.get("authOk"):
        return "Signed in with ChatGPT, but required CLI capabilities are missing. Copy diagnostic for details."
    return str(report.get("message") or report.get("code") or "Codex diagnostic failed.")[:400]
