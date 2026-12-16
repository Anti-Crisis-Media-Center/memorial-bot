"""Пошук людей, у яких на «Меморіалі» замість фото – сірий силует.
Запуск: python tools/find_silhouettes.py → timings.txt (список), cutout_test.jpg (мініатюри підозрілих)."""
import io, json, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cv2, numpy as np, requests
from PIL import Image, ImageDraw
import card

people = json.load(open("state/index.json"))
people = people.get("people", people)
KNOWN = {"4176", "5359"}          # Рева, Вишняков – відомі силуети


def metrics(item):
    pid, info = item
    try:
        r = requests.get(info["photo"], timeout=40)
        im = Image.open(io.BytesIO(r.content)).convert("RGB")
    except Exception as e:
        return pid, None, str(e)
    small = im.copy(); small.thumbnail((320, 320))
    g = cv2.cvtColor(np.asarray(small), cv2.COLOR_RGB2GRAY)
    detail = float(np.abs(cv2.Laplacian(g, cv2.CV_32F)).mean())        # дрібні деталі
    face = card.find_face(im)
    return pid, {"detail": round(detail, 2), "face": face is not None, "thumb": small,
                 "sil": card.is_silhouette(im)}, None


with ThreadPoolExecutor(12) as ex:
    res = list(ex.map(metrics, people.items()))

rows, errs = [], []
for pid, m, err in res:
    if m is None:
        errs.append(f"{pid} ERR {err}")
    else:
        rows.append((pid, m))
rows.sort(key=lambda r: r[1]["detail"])
lines = [f"всього {len(rows)}, помилок {len(errs)}",
         "відомі силуети: " + ", ".join(f"{p} detail={m['detail']} face={m['face']}" for p, m in rows if p in KNOWN)]
sus = [(p, m) for p, m in rows if not m["face"] or m["detail"] < 4]
lines.append("is_silhouette: " + str(sum(m["sil"] for _, m in rows)) + " – " + " ".join(p for p, m in rows if m["sil"]))
lines.append(f"підозрілих (без обличчя або detail<4): {len(sus)}")
for p, m in sus:
    i = people[p]
    lines.append(f"{p}\t{m['detail']}\tface={m['face']}\t{i['cat']}\t{i['name']}\t{i['url']}")
lines += errs
open("timings.txt", "w").write("\n".join(lines))

T, cols = 200, 8
sheet = Image.new("RGB", (cols * T, max(1, (len(sus) + cols - 1) // cols) * (T + 18)), (255, 255, 255))
d = ImageDraw.Draw(sheet)
for k, (p, m) in enumerate(sus[:400]):
    x, y = (k % cols) * T, (k // cols) * (T + 18)
    t = m["thumb"].copy(); t.thumbnail((T - 4, T - 4))
    sheet.paste(t, (x + 2, y + 18))
    d.text((x + 4, y + 3), f"{p} d={m['detail']}{'' if m['face'] else ' NF'}", fill=(0, 0, 0))
sheet.save("cutout_test.jpg", quality=80)
