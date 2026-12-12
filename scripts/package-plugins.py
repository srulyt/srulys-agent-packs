"""Build opt-in Microsoft 365 Cowork plugin ZIPs without runtime dependencies."""

import argparse
import binascii
import json
from pathlib import Path
import re
import struct
import subprocess
import uuid
import zipfile
import zlib

ROOT = Path(__file__).resolve().parent.parent
CONFIG = "plugin-builds.json"
SHARED_INPUTS = {
    "scripts/package-plugins.py",
    ".github/workflows/package-plugins.yml",
    "docs/plugin-distribution.md",
}


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root)


def validate_config(config):
    developer = config["developer"]
    if not isinstance(developer["name"], str) or not 1 <= len(developer["name"]) <= 32:
        raise ValueError("Developer name must contain 1-32 characters")
    for field in ("websiteUrl", "privacyUrl", "termsOfUseUrl"):
        if not isinstance(developer[field], str) or not developer[field].startswith("https://"):
            raise ValueError(f"Developer {field} must be an HTTPS URL")
    names, ids = set(), set()
    for plugin in config["plugins"]:
        name = plugin["name"]
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name) or len(name) > 64:
            raise ValueError(f"Invalid plugin name: {name}")
        app_id = str(uuid.UUID(plugin["id"]))
        if name in names or app_id in ids:
            raise ValueError(f"Duplicate plugin name or app ID: {name}")
        names.add(name)
        ids.add(app_id)
        for field, limit in (("displayName", 30), ("shortDescription", 80)):
            if not isinstance(plugin[field], str) or not 1 <= len(plugin[field]) <= limit:
                raise ValueError(f"{name}: {field} must contain 1-{limit} characters")
    return config


def selected_plugins(root, config, base, head):
    """Compare the entire push, including new opt-ins and force-push histories."""
    if not base or set(base) == {"0"}:
        return [p["name"] for p in config["plugins"]]
    changed = {
        p.decode("utf-8") for p in git(root, "diff", "--name-only", "-z", base, head).split(b"\0") if p
    }
    if changed & SHARED_INPUTS:
        return [p["name"] for p in config["plugins"]]
    previous = None
    if CONFIG in changed:
        exists = git(root, "ls-tree", "--name-only", base, "--", CONFIG).strip()
        if not exists:
            return [p["name"] for p in config["plugins"]]
        previous = json.loads(git(root, "show", f"{base}:{CONFIG}"))
        if previous["developer"] != config["developer"]:
            return [p["name"] for p in config["plugins"]]
    old_plugins = {p["name"]: p for p in previous["plugins"]} if previous else {}
    return [
        p["name"] for p in config["plugins"]
        if any(f.startswith(f"agent-packs/{p['name']}/") for f in changed)
        or (previous is not None and old_plugins.get(p["name"]) != p)
    ]


def icon(size, outline=False):
    """A native PNG of a document glyph, including a transparent outline icon."""
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            left, right, top, bottom = size // 4, 3 * size // 4, size // 6, 5 * size // 6
            border = left <= x <= right and top <= y <= bottom and (
                x in (left, right) or y in (top, bottom)
            )
            text = left + size // 12 <= x <= right - size // 12 and y in (
                size // 3, size // 2, 2 * size // 3
            )
            row.extend((255, 255, 255, 255) if border or text else (
                (0, 0, 0, 0) if outline else (43, 87, 154, 255)
            ))
        rows.append(row)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(
            ">I", binascii.crc32(kind + data) & 0xFFFFFFFF
        )

    return b"\x89PNG\r\n\x1a\n" + chunk(
        b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    ) + chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b"")


def skill_files(skill):
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", skill.name) or len(skill.name) > 64:
        raise ValueError(f"Invalid skill folder name: {skill.name}")
    files = []
    for file in sorted(skill.rglob("*")):
        relative = file.relative_to(skill)
        if file.is_symlink():
            raise ValueError(f"Symlinks are not supported: {file}")
        for part in relative.parts:
            if not re.fullmatch(r"[A-Za-z0-9_ .!-]+", part) or part.startswith(".") or (
                re.fullmatch(r"CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]", part.split(".")[0], re.I)
            ):
                raise ValueError(f"Unsafe companion path: {relative}")
        if file.is_file():
            files.append(file)
    main = skill / "SKILL.md"
    if main not in files:
        raise ValueError(f"Missing SKILL.md: {skill}")
    text = main.read_text(encoding="utf-8")
    match = re.match(r"\A---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)", text)
    if not match:
        raise ValueError(f"Missing skill frontmatter: {skill}")
    fields = dict(re.findall(r"^([a-z-]+):[ \t]*(.+)$", match[1], re.M))
    if fields.get("name") != skill.name:
        raise ValueError(f"Skill name must match folder: {skill}")
    description = fields.get("description", "").strip('"\'')
    if not 1 <= len(description) <= 1024:
        raise ValueError(f"Invalid skill description: {skill}")
    companions = [f for f in files if f != main]
    if len(companions) > 20 or any(f.stat().st_size > 5 * 1024**2 for f in companions) or (
        sum(f.stat().st_size for f in companions) > 10 * 1024**2
    ):
        raise ValueError(f"Cowork companion file limits exceeded: {skill}")
    return files


def build_plugin(root, config, name, output):
    entry = next((p for p in config["plugins"] if p["name"] == name), None)
    if entry is None:
        raise ValueError(f"Plugin is not opted in: {name}")
    pack = root / "agent-packs" / name
    if pack.is_symlink() or (pack / "skills").is_symlink():
        raise ValueError(f"Symlinks are not supported: {pack}")
    source = json.loads((pack / "plugin.json").read_text(encoding="utf-8"))
    if source["name"] != name or not re.fullmatch(r"\d+\.\d+\.\d+", source["version"]):
        raise ValueError(f"Invalid plugin identity or numeric version: {name}")
    if not 1 <= len(source["description"]) <= 4000:
        raise ValueError(f"Invalid plugin description: {name}")
    skills = sorted((pack / "skills").iterdir())
    if not skills or any(not s.is_dir() or s.is_symlink() for s in skills):
        raise ValueError(f"Expected only skill directories: {name}")
    files = [(s, skill_files(s)) for s in skills]
    manifest = {
        "$schema": "https://developer.microsoft.com/json-schemas/teams/v1.28/MicrosoftTeams.schema.json",
        "manifestVersion": "1.28",
        "version": source["version"],
        "id": entry["id"],
        "developer": config["developer"],
        "name": {"short": entry["displayName"], "full": entry["displayName"]},
        "description": {"short": entry["shortDescription"], "full": source["description"]},
        "icons": {"color": "color.png", "outline": "outline.png"},
        "accentColor": "#2B579A",
        "agentSkills": [{"folder": f"./skills/{s.name}"} for s in skills],
    }
    output.mkdir(parents=True, exist_ok=True)
    target = output / f"{name}-cowork.zip"
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest, indent=2) + "\n")
        archive.writestr("color.png", icon(192))
        archive.writestr("outline.png", icon(32, outline=True))
        for skill, companions in files:
            for file in companions:
                archive.write(file, f"skills/{skill.name}/{file.relative_to(skill).as_posix()}")
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("select", "build"))
    parser.add_argument("--base")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--plugin")
    parser.add_argument("--output", type=Path, default=ROOT / "dist" / "plugins")
    args = parser.parse_args()
    config = validate_config(json.loads((ROOT / CONFIG).read_text(encoding="utf-8")))
    if args.command == "select":
        print(json.dumps(selected_plugins(ROOT, config, args.base, args.head)))
    else:
        names = [args.plugin] if args.plugin else [p["name"] for p in config["plugins"]]
        for name in names:
            print(build_plugin(ROOT, config, name, args.output))


if __name__ == "__main__":
    main()
