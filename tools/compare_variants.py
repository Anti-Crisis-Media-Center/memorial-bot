"""Порівняння «як зараз» і варіантів налаштувань картки на конкретних людях.
Запуск: python tools/compare_variants.py ID [ID ...] → cutout_test.jpg
Кожен рядок – одна людина: Зараз | Варіант 1 | Варіант 2."""
import hashlib, io, json, os, signal, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from PIL import Image, ImageDraw, ImageFont
import bot, card, memorial

VARIANTS = [
    ("Зараз", {}),   # з 05.12: Гоман/Ткаченко – колишній «Варіант 2» став типовим
    ("Варіант 1", {"CARD_FACECAP": "0.46", "CARD_SIDEFADE": "0.4"}),
    ("Варіант 2", {"CARD_MAXDOWN": "0.62", "CARD_BOTTOMFADE": "0.14", "CARD_SIDEFADE": "0.6"}),
]
KNOBS = ("CARD_FACECAP", "CARD_SIDEFADE", "CARD_MAXDOWN", "CARD_BOTTOMFADE")

# вирізання й покращення фото однакові для всіх варіантів – рахуємо один раз
def memo(fn):
    cache = {}
    def w(photo, *a, **k):
        key = (hashlib.sha1(photo.tobytes()).hexdigest(), photo.size, repr(a), repr(sorted(k.items())))
        if key not in cache:
            cache[key] = fn(photo, *a, **k)
        r = cache[key]
        return r.copy() if r is not None else None
    return w
card.upscale = memo(card.upscale)
card.cut_person = memo(card.cut_person)

index = json.load(open("state/index.json"))
people = index.get("people", index)
T = 600
fnt = ImageFont.truetype(str(Path(card.__file__).parent / "fonts" / "Montserrat-SemiBold.ttf"), 30)
rows, log = [], []
for pid in [a for a in sys.argv[1:] if a != "cmp"]:
    t0 = time.time()
    signal.signal(signal.SIGALRM, lambda *a: (_ for _ in ()).throw(TimeoutError()))
    signal.alarm(420)
    try:
        info = people[pid]
        p = memorial.parse_person(memorial.fetch(info["url"]), info["url"], info["cat"])
        region = "luhansk" if "Луган" in json.dumps(info, ensure_ascii=False) else "donetsk"
        tiles = []
        for title, env in VARIANTS:
            for k in KNOBS:
                os.environ.pop(k, None)
            os.environ.update(env)
            tiles.append(Image.open(io.BytesIO(bot.make_card(p, region))).convert("RGB").resize((T, T)))
        rows.append((info["name"], tiles))
        log.append(f"{pid}: {time.time() - t0:.0f} s")
    except Exception as e:
        log.append(f"{pid}: {type(e).__name__} {e}")
    signal.alarm(0)
    open("timings.txt", "w").write("\n".join(log))

head = 50
out = Image.new("RGB", (len(VARIANTS) * (T + 20) + 20, len(rows) * (T + head + 20) + 20), (245, 245, 245))
d = ImageDraw.Draw(out)
for r, (name, tiles) in enumerate(rows):
    y = 20 + r * (T + head + 20)
    for c, t in enumerate(tiles):
        x = 20 + c * (T + 20)
        d.text((x, y + 8), f"{name} – {VARIANTS[c][0]}", fill=(20, 20, 20), font=fnt)
        out.paste(t, (x, y + head))
out.save("cutout_test.jpg", quality=86)
