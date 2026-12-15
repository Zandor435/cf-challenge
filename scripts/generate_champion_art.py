#!/usr/bin/env python3
"""generate_champion_art.py -- the front-page photo for champion.html.

NOT part of the weekly pipeline. Run by hand, after build_champion_packet.py:

    python scripts/generate_champion_art.py --dry-run              # print prompts, bill nothing
    python scripts/generate_champion_art.py                        # all four groups, 2 variants each
    python scripts/generate_champion_art.py --groups panel --n 3
    python scripts/generate_champion_art.py --promote output/champions/panel/panel_champion_zach_painted_01.png

The scene: the champion in the foreground at full fidelity hoisting the
Over-Under Cup; the rest of the league behind, heads in hands. Depth-rack
staging (learnings: lead at full fidelity, others readable by silhouette).

Who comes from where:
  - champion      docs/data/<g>/champion.json (computed from final standings)
  - champion ref  docs/assets/profiles/<g>/<id>.webp (or <id>_01.webp)
  - loser refs    docs/assets/portraits/<g>/<id>-face.webp
Gemini allows MAX_REFS references, the champion takes one, so at most
(MAX_REFS - 1) losers get a face reference: Zach first if he lost (it is his
pool), then by final rank. Anyone past that is staged as a deeper, softer
figure with no reference -- never an invented face.

Rules carried from learnings / generate_scenes.py:
  - illustrated only (painted default; painted beat comic on scene work)
  - body wording in the TEXT (reference carries face, text carries build)
  - NO baked text or numbers: the cup carries a blank ribbon, and the lower
    third stays clean for the page caption
  - --skip-if-exists by default; --force re-bills
  - one call path: gemini_image.generate(), budget-tallied per attempt

Output: output/champions/<g>/<g>_champion_<id>_<style>_<nn>.png
--promote converts the keeper to docs/assets/champions/<g>/<id>.webp and
records it as champion.json "art", which champion.html already prefers.
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gemini_image  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
GROUPS = ["panel", "family", "church", "browns"]

STYLES = {
    "painted": ("rendered as a GOUACHE SPORTS ILLUSTRATION: visible brushwork, "
                "warm pigment, painterly edges, the look of a hand-painted "
                "sports magazine plate"),
    "comic": ("rendered as COMIC BOOK ART: bold black ink linework, heavy "
              "halftone dot shading, saturated flat color fills, strong "
              "graphic blacks"),
}

BANNED = re.compile(r"photo(graph|real)|cinematic|35mm|film stock|lens|bokeh|dslr",
                    re.I)

CUP = ("THE OVER-UNDER CUP: an oversized, gleaming silver loving cup with two "
       "huge looping handles, mounted on a squat black wooden plinth. Around "
       "the plinth runs a BLANK polished ribbon band with nothing engraved on it.")

BUILD = (" Keep every person's body shape, size and build exactly as it appears "
         "in their reference image. Do NOT slim anyone down, do NOT give anyone "
         "an athletic build. Faces must match the references.")

NO_TEXT = (" The image must contain no readable lettering, numbers, scoreboards "
           "or signage; the cup's ribbon is blank. Keep the bottom sixth of the "
           "frame visually quiet (floor, confetti, shadow) with no faces in it.")


def profile_ref(g, mid):
    for name in (f"{mid}.webp", f"{mid}_01.webp"):
        p = DOCS / "assets" / "profiles" / g / name
        if p.exists():
            return p
    p = DOCS / "assets" / "portraits" / g / f"{mid}.webp"
    return p if p.exists() else None


def face_ref(g, mid):
    p = DOCS / "assets" / "portraits" / g / f"{mid}-face.webp"
    return p if p.exists() else None


def plan(group, style, model):
    pk = json.loads((DOCS / "data" / group / "champion.json").read_text())
    champ = pk["champion"]
    others = [r for r in pk["final_table"] if r["manager_id"] != champ["manager_id"]]
    # Zach first if he lost (it is his pool), then by final rank.
    others.sort(key=lambda r: (r["manager_id"] != "zach", r["rank"]))

    cref = profile_ref(group, champ["manager_id"])
    if cref is None:
        raise SystemExit(f"{group}: no profile art for champion {champ['manager_id']}")

    slots = gemini_image.ref_limit(model) - 1
    referenced, unreferenced = [], []
    for r in others:
        f = face_ref(group, r["manager_id"])
        (referenced if f and len(referenced) < slots else unreferenced).append((r, f))

    refs = [cref] + [f for _, f in referenced]
    roles = [f"Reference image #1 is {champ['display_name']}, THE CHAMPION."]
    for i, (r, _) in enumerate(referenced, start=2):
        roles.append(f"Reference image #{i} is {r['display_name']}, one of the losers.")

    extra = ""
    if unreferenced:
        extra = (f" Further back, {len(unreferenced)} more dejected league member(s) "
                 "slump in soft focus, faces hidden in their hands or turned away.")

    prompt = (
        "A triumphant season-finale newspaper front-page illustration, "
        f"{STYLES[style]}. "
        f"In the FOREGROUND, large and sharp, {champ['display_name']} (reference #1) "
        "hoists the Over-Under Cup high over their head with both arms, mouth "
        f"open in a victory roar, confetti streaming down. {CUP} "
        f"BEHIND them, smaller and at depth, {len(referenced)} people "
        "(references #2 onward) sit or stand slumped in defeat: heads buried in "
        "their hands, elbows on knees, one staring at the floor -- clearly the "
        "losers, each still recognizable by face and build." + extra +
        " Setting: an empty late-night stadium concourse under hard floodlights."
        + BUILD + NO_TEXT + " " + " ".join(roles)
    )
    if BANNED.search(prompt):
        raise SystemExit(f"{group}: banned photographic term in prompt")
    return champ["manager_id"], refs, prompt


def mime(p):
    return {".webp": "image/webp", ".png": "image/png",
            ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}[p.suffix.lower()]


def promote(src):
    src = Path(src).resolve()
    m = re.match(r"(?P<g>[a-z]+)_champion_(?P<id>[a-z0-9_]+?)_(?P<style>[a-z]+)_\d+\.png$", src.name)
    if not m:
        raise SystemExit(f"not a champion art file: {src.name}")
    g, mid = m["g"], m["id"]
    from PIL import Image
    out = DOCS / "assets" / "champions" / g / f"{mid}.webp"
    out.parent.mkdir(parents=True, exist_ok=True)
    im = Image.open(src).convert("RGB")
    if im.width > 1600:
        im = im.resize((1600, round(im.height * 1600 / im.width)), Image.LANCZOS)
    im.save(out, "WEBP", quality=84)
    pk_path = DOCS / "data" / g / "champion.json"
    pk = json.loads(pk_path.read_text())
    if pk["champion"]["manager_id"] != mid:
        raise SystemExit(f"{src.name} shows {mid}, but {g}'s champion is "
                         f"{pk['champion']['manager_id']}")
    pk["art"] = f"assets/champions/{g}/{mid}.webp"
    pk_path.write_text(json.dumps(pk, indent=2) + "\n")
    print(f"promoted -> {out.relative_to(ROOT)} ({out.stat().st_size // 1024} KB)")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--groups", default=",".join(GROUPS))
    ap.add_argument("--style", default="painted", choices=list(STYLES))
    ap.add_argument("--n", type=int, default=2, help="variants per group")
    ap.add_argument("--aspect", default="16:9")
    ap.add_argument("--model", default=gemini_image.DEFAULT_MODEL)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--daily-warn", type=int, default=80)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--promote", metavar="PNG")
    args = ap.parse_args()

    if args.promote:
        promote(args.promote)
        return 0

    jobs = []
    for g in [x.strip() for x in args.groups.split(",") if x.strip()]:
        if g not in GROUPS:
            raise SystemExit(f"unknown group {g!r}")
        mid, refs, prompt = plan(g, args.style, args.model)
        for i in range(1, args.n + 1):
            out = ROOT / "output" / "champions" / g / f"{g}_champion_{mid}_{args.style}_{i:02d}.png"
            jobs.append((out, refs, prompt))

    if args.dry_run:
        seen = set()
        for out, refs, prompt in jobs:
            if prompt in seen:
                continue
            seen.add(prompt)
            print(f"\n=== {out.parent.name} ({len(refs)} refs)")
            for r in refs:
                print("   ref", r.relative_to(ROOT))
            print(prompt)
        print(f"\n{len(jobs)} images planned; dry run, nothing billed.")
        return 0

    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        print("ERROR: GEMINI_API_KEY missing from .env", file=sys.stderr)
        return 1

    budget = gemini_image.load_budget()
    made = failed = 0
    for out, refs, prompt in jobs:
        out.parent.mkdir(parents=True, exist_ok=True)
        if out.exists() and not args.force:
            print(f"  skip (exists): {out.relative_to(ROOT)}")
            continue
        print(f"  {out.name} ...", flush=True)
        try:
            img = gemini_image.generate(key, args.model,
                                        [(p.read_bytes(), mime(p)) for p in refs],
                                        prompt, args.aspect, budget=budget,
                                        daily_warn=args.daily_warn)
        except Exception as e:  # one bad render must not sink the batch
            print(f"  FAILED {out.name}: {type(e).__name__}: {e}", file=sys.stderr)
            failed += 1
            continue
        out.write_bytes(img)
        made += 1
        print(f"  wrote {out.relative_to(ROOT)}")
    print(f"\ndone: {made} generated, {failed} failed. "
          f"Pick a keeper, then: python scripts/generate_champion_art.py --promote <png>")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
