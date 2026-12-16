"""Тест оформлення силуетів: python tools/silhouette_variants.py sil ID ... → cutout_test.jpg
Рядок – людина: як зараз | тонка лінія | світіння."""
import io, json, os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from PIL import Image, ImageDraw, ImageFont
import bot, card, memorial

people = json.load(open("state/index.json")); people = people.get("people", people)
V = [("Колір паперу – було", "glow_grey", "0.25"), ("Пів тону темніше", "glow_grey", "0.42"), ("Ще темніше", "glow_grey", "0.55")]
T, head = 600, 50
fnt = ImageFont.truetype(str(Path(card.__file__).parent / "fonts" / "Montserrat-SemiBold.ttf"), 28)
rows, log = [], []
for pid in [a for a in sys.argv[1:] if a != "sil"]:
    info = people[pid]
    p = memorial.parse_person(memorial.fetch(info["url"]), info["url"], info["cat"])
    region = "luhansk" if "Луган" in json.dumps(info, ensure_ascii=False) else "donetsk"
    city = bot.city_line_city(p, region)
    tiles = []
    for _, s, dk in V:
        os.environ["SIL_PAPER_DARK"] = dk
        tiles.append(Image.open(io.BytesIO(card.card_for_person(p, city, silhouette=s))).convert("RGB").resize((T, T)))
    rows.append((info["name"], tiles))
    log.append(f"{pid} ok")
out = Image.new("RGB", (len(V) * (T + 20) + 20, len(rows) * (T + head + 20) + 20), (245, 245, 245))
d = ImageDraw.Draw(out)
for r, (name, tiles) in enumerate(rows):
    y = 20 + r * (T + head + 20)
    for c, t in enumerate(tiles):
        x = 20 + c * (T + 20)
        d.text((x, y + 8), f"{name} – {V[c][0]}", fill=(20, 20, 20), font=fnt)
        out.paste(t, (x, y + head))
out.save("cutout_test.jpg", quality=86)
open("timings.txt", "w").write("\n".join(log))
