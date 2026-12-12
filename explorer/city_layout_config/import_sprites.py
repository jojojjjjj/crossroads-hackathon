"""Prepare the pinned Blender renders for the research city. Run in the checkout."""
from io import BytesIO
from pathlib import Path
from hashlib import sha256
import json
import subprocess

from PIL import Image

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "static/city/assets"


def blob(revision, path):
    return subprocess.check_output(["git", "show", f"{revision}:{path}"], cwd=HERE)


def hit_polygon(sprite):
    alpha = sprite.getchannel("A").resize((40, 40))
    left, right = [], []
    for y in (0, 3, 8, 14, 20, 26, 32, 37, 39):
        fill = [x for x in range(40) if alpha.getpixel((x, y)) > 48]
        if fill:
            left.append([round(min(fill)*100/39), round(y*100/39)])
            right.append([round(max(fill)*100/39), round(y*100/39)])
    return left + right[::-1]


def main():
    frames = {}
    domains = json.loads((HERE / "domains.json").read_text())
    styles = {}
    for domain in domains.values():
        biome, commit = domain["biomeId"], domain["commit"]
        styles.setdefault((biome, commit), set()).update(domain["masters"])
    for (biome, commit), masters in styles.items():
        prefix = f"explorer/assets/{biome}/"
        manifest = json.loads(blob(commit, prefix + "manifest.json"))
        for frame in manifest["frames"]:
            master, angle = frame["id"], frame["angle"]
            if master not in masters or angle not in (0, 90):
                continue
            raw = blob(commit, prefix + frame["path"])
            with Image.open(BytesIO(raw)) as sprite:
                assert sprite.mode == "RGBA" and list(sprite.size) == frame["size"]
                anchor = [round(a / size, 5) for a, size in zip(frame["anchor"], sprite.size)]
                assert all(-0.15 <= v <= 1.15 for v in anchor)
                sprite.thumbnail((440, 440), Image.Resampling.LANCZOS)
                filename = f"{biome}/{master}-{angle:03d}.webp"
                path = OUT / filename
                path.parent.mkdir(exist_ok=True, parents=True)
                sprite.save(path, "WEBP", quality=86, method=6)
                frames[filename[:-5]] = dict(assetUrl="/city/assets/" + filename, size=sprite.size,
                                             anchor=anchor, name=frame["name"], orientation=angle,
                                             source=frame["path"], sha256=sha256(raw).hexdigest(), hit=hit_polygon(sprite))
    (HERE / "frames.json").write_text(json.dumps(frames, ensure_ascii=False, indent=2) + "\n")
    print(f"{len(frames)} frames; {sum(f.stat().st_size for f in OUT.rglob('*.webp')):,} bytes")


if __name__ == "__main__":
    main()
