"""Картка для соцмереж у стилі АКМЦ.

«Меморіал» просить не публікувати в соцмережах сирі фото з сайту, бо родичам
це може бути боляче, а лише оформлені картки. Тож бот сам робить картку:
фото людини, ім'я, професія чи підрозділ, місто, роки життя, свічка й логотип.
"""
import io
import os
from pathlib import Path

import requests
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

ROOT = Path(__file__).parent
FONTS = ROOT / "fonts"
LOGO = ROOT / "logo.png"          # логотип АКМЦ (білі лінії на прозорому тлі)
MARKS = {                         # знаки «Меморіалу»: голуб — цивільні, жетон — військові
    "civilians": ROOT / "marks" / "dove.png",
    "children": ROOT / "marks" / "dove.png",
    "militaries": ROOT / "marks" / "tag.png",
}

W, H = 1080, 1080                 # квадрат — добре для Facebook, Instagram і Telegram
BG_TOP = (60, 60, 60)             # #3c3c3c — графіт з брендбука АКМЦ
BG_BOTTOM = (28, 27, 26)
WHITE = (255, 255, 255)
MUTED = (190, 198, 214)
PHOTO_DARK = (28, 27, 26)         # тіні фото — як низ тла
PHOTO_MID = (132, 128, 122)       # теплі півтони фото
PHOTO_LIGHT = (250, 247, 240)
YELLOW = (255, 204, 51)           # #FFCC33 — жовтий АКМЦ
NAME_COLOR = YELLOW               # ім'я — жовтим
YEARS_COLOR = (255, 255, 255)     # роки життя — білим
LIGHT_BLUE = (58, 94, 178)        # #3A5EB2 — світло-синій АКМЦ
ACCENT = {                        # колір рамки: білий для всіх
    "civilians": (235, 235, 235),
    "children": (235, 235, 235),
    "militaries": (235, 235, 235),
}
SUBTITLE = {                      # професія / підрозділ — без акценту, світлий текст
    "civilians": (226, 230, 238),
    "children": (226, 230, 238),
    "militaries": (226, 230, 238),
}


def font(weight, size):
    return ImageFont.truetype(str(FONTS / f"Montserrat-{weight}.ttf"), size)


def wrap(draw, text, fnt, max_w):
    words, lines, cur = text.split(), [], ""
    for w in words:
        test = (cur + " " + w).strip()
        if draw.textlength(test, font=fnt) <= max_w or not cur:
            cur = test
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def gradient(size, top, bottom):
    g = Image.new("RGB", (1, size[1]))
    for y in range(size[1]):
        t = y / (size[1] - 1)
        g.putpixel((0, y), tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    return g.resize(size)


def _knob(name, default):
    """Налаштування для порівняльних тестів (card-compare). Без змінної — як зараз."""
    v = os.environ.get(name)
    return float(v) if v else default


def fade_mask(size, left=0.35, top=0.25, right=0.10, bottom=0.18):
    """Маска, щоб фото плавно розчинялося в тлі зліва і зверху."""
    w, h = size
    mask = Image.new("L", size, 255)
    px = mask.load()
    lw, th = int(w * left), int(h * top)
    for y in range(h):
        for x in range(w):
            a = 255
            if x < lw:
                a = min(a, int(255 * (x / lw) ** 1.4))
            if y < th:
                a = min(a, int(255 * (y / th) ** 1.4))
            bh = int(h * bottom)
            if bh and y > h - bh:
                a = min(a, int(255 * ((h - y) / bh) ** 1.4))
            rw = int(w * right)
            if rw and x > w - rw:
                a = min(a, int(255 * ((w - x) / rw) ** 1.4))
            px[x, y] = a
    return mask


def draw_pin(d, x, y, color, s=1.0):
    r = int(13 * s)
    d.ellipse((x - r, y - r, x + r, y + r), fill=color)
    d.polygon([(x - r * 0.85, y + r * 0.45), (x + r * 0.85, y + r * 0.45), (x, y + r * 2.3)], fill=color)
    d.ellipse((x - r * 0.4, y - r * 0.4, x + r * 0.4, y + r * 0.4), fill=BG_TOP)


def draw_candle(d, x, y, color):
    """Проста свічка: полум'я + тіло."""
    d.rounded_rectangle((x - 9, y + 18, x + 9, y + 62), 4, fill=WHITE)
    d.line((x, y + 12, x, y + 19), fill=MUTED, width=2)
    d.ellipse((x - 8, y - 10, x + 8, y + 14), fill=color)
    d.polygon([(x - 7, y - 1), (x + 7, y - 1), (x, y - 22)], fill=color)


_SESSION = None

# Скільки місця займає людина: висота обличчя = 20% висоти картки,
# центр обличчя — праворуч (70% ширини), трохи нижче середини (47% висоти).
FACE_H = 0.20
FACE_CX, FACE_CY = 0.66, 0.47


def is_silhouette(photo: Image.Image) -> bool:
    """Сірий/темний силует-заглушка «Меморіалу» замість фото (16.12: 27 людей зі 1642).
    Ознаки: детектор не бачить обличчя і майже немає дрібних деталей
    (у силуетів «деталі» 0,5–3,5, у справжніх фото без знайденого обличчя – понад 12)."""
    import cv2
    import numpy as np
    small = photo.convert("RGB")
    small.thumbnail((320, 320))
    g = cv2.cvtColor(np.asarray(small), cv2.COLOR_RGB2GRAY)
    detail = float(np.abs(cv2.Laplacian(g, cv2.CV_32F)).mean())
    return detail < 6 and find_face(photo) is None


def find_face(photo: Image.Image):
    """Найнадійніше обличчя на фото (детектор YuNet, OpenCV): (x, y, w, h) або None."""
    try:
        import cv2
        import numpy as np
    except ImportError:
        return None
    model = ROOT / "models" / "face_detection_yunet_2023mar.onnx"
    if not model.exists():
        return None
    img = cv2.cvtColor(np.asarray(photo.convert("RGB")), cv2.COLOR_RGB2BGR)
    h, w = img.shape[:2]
    det = cv2.FaceDetectorYN.create(str(model), "", (w, h), score_threshold=0.7)
    _, faces = det.detect(img)
    if faces is None or len(faces) == 0:
        return None
    best = max(faces, key=lambda f: f[14] * f[2] * f[3])     # впевненість × розмір
    x, y, fw, fh = (int(v) for v in best[:4])
    return x, y, fw, fh


ESRGAN_URL = "https://huggingface.co/SceneWorks/real-esrgan-onnx/resolve/main/real_esrgan_x2.onnx"
_UPSCALER = None


def _models_dir() -> Path:
    import os
    return Path(os.environ.get("U2NET_HOME", Path.home() / ".u2net"))


def upscale(photo: Image.Image) -> Image.Image:
    """Збільшує маленьке фото вдвічі нейромережею Real-ESRGAN (з домальовуванням деталей).
    Фото з Меморіалу зазвичай 400×500 — після збільшення контур і обличчя чіткіші.
    Якщо модель недоступна — повертає фото як є."""
    global _UPSCALER
    if max(photo.size) >= 1000:
        return photo
    try:
        import numpy as np
        import onnxruntime as ort
        if _UPSCALER is None:
            path = _models_dir() / "real_esrgan_x2.onnx"
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                with requests.get(ESRGAN_URL, stream=True, timeout=120) as r:
                    r.raise_for_status()
                    with open(path.with_suffix(".part"), "wb") as f:
                        for chunk in r.iter_content(1 << 20):
                            f.write(chunk)
                path.with_suffix(".part").rename(path)
            _UPSCALER = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
        x = np.asarray(photo.convert("RGB"), dtype="float32").transpose(2, 0, 1)[None] / 255.0
        y = _UPSCALER.run(None, {_UPSCALER.get_inputs()[0].name: x})[0][0]
        y = (y.clip(0, 1) * 255).round().astype("uint8").transpose(1, 2, 0)
        return Image.fromarray(y)
    except Exception as e:                                   # без збільшення картка все одно буде
        print("upscale: пропущено —", e)
        return photo


def plain_background(rgb: Image.Image) -> bool:
    """Чи фото вже на рівному однотонному тлі (його обробив Меморіал)."""
    import numpy as np
    g = np.asarray(ImageOps.grayscale(rgb)).astype("float32")
    h, w = g.shape
    bw = max(4, int(min(h, w) * 0.04))
    top = g[:bw, :]
    sides = np.concatenate([g[: h * 2 // 3, :bw].ravel(), g[: h * 2 // 3, -bw:].ravel()])
    band = np.concatenate([top.ravel(), sides])
    # рівний фон: мало «шуму» і плавні зміни (допускаємо легкий градієнт)
    smooth = np.abs(np.diff(top, axis=1)).mean() < 2.5
    return band.std() < 14 and smooth


def cut_with_contour(rgb: Image.Image, contour):
    """Вирізання з підказкою редакторки: контур (точки 0..999 від розміру фото) задає, де людина.
    Контур головний: за ним — тло, глибоко всередині — людина; край уточнює birefnet."""
    import cv2
    import numpy as np
    from rembg import remove
    w, h = rgb.size
    poly = np.array([[x * (w - 1) / 999, y * (h - 1) / 999] for x, y in contour], dtype=np.int32)
    inside = np.zeros((h, w), np.uint8)
    cv2.fillPoly(inside, [poly], 255)
    # Контур редакторки — головний: усе далі ніж ~1.5% за її лінію відрізається, навіть якщо
    # нейромережа бачить там людину (сусіди за столом, чужі плечі). Глибоко всередині контуру —
    # завжди людина (світлий одяг на світлому тлі не «простріляє» діркою). Лише у вузькій смузі
    # вздовж лінії край уточнює birefnet.
    def morph(img, r, grow):
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (r * 2 + 1, r * 2 + 1))
        return cv2.dilate(img, k) if grow else cv2.erode(img, k)
    outer = morph(inside, max(3, int(min(w, h) * 0.015)), True)
    core = morph(inside, max(5, int(min(w, h) * 0.03)), False)
    out = remove(rgb, session=_SESSION[0])
    a = np.array(out.getchannel("A")).astype("float32")
    a = np.minimum(a, outer.astype("float32"))
    a = np.maximum(a, cv2.GaussianBlur(core, (0, 0), 3).astype("float32"))
    # лишаємо тільки шматок, з'єднаний з головною фігурою (найбільший)
    n, lab, st, _ = cv2.connectedComponentsWithStats((a > 128).astype(np.uint8))
    if n > 2:
        main = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))
        a[(lab != main) & (lab != 0)] = 0
    # дірки всередині силуету (пропущена панама, тінь на одязі) заповнюємо
    fig = (a > 128).astype(np.uint8)
    flood = fig.copy()
    mask = np.zeros((h + 2, w + 2), np.uint8)
    cv2.floodFill(flood, mask, (0, 0), 1)
    holes = (flood == 0) & (inside > 0)
    a[holes] = 255
    out.putalpha(Image.fromarray(a.clip(0, 255).astype("uint8")))
    return out


def apply_erase(cut, erase):
    """Гумка редакторки: мазки пальцем {"r": радіус, "s": [[[x, y], ...], ...]} (0..999 від розміру фото)
    — усе під ними прозоре."""
    if cut is None or not erase or not erase.get("s"):
        return cut
    w, h = cut.size
    r = max(2, int(erase.get("r", 18) * w / 999))
    m = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(m)
    for stroke in erase["s"]:
        pts = [(x * (w - 1) / 999, y * (h - 1) / 999) for x, y in stroke]
        if len(pts) > 1:
            d.line(pts, fill=255, width=2 * r, joint="curve")
        for x, y in pts:
            d.ellipse((x - r, y - r, x + r, y + r), fill=255)
    m = m.filter(ImageFilter.GaussianBlur(2))
    cut = cut.copy()
    cut.putalpha(ImageChops.subtract(cut.getchannel("A"), m))
    return cut


def cut_person(photo: Image.Image, contour=None, erase=None):
    """Вирізання + гумка редакторки. Якщо є мазки гумки, а автоматичне вирізання не вдалося,
    беремо сирий результат birefnet — редакторка сама прибрала зайве."""
    cut = _cut_person(photo, contour)
    if erase and erase.get("s"):
        if cut is None and _SESSION is not None:
            from rembg import remove
            cut = remove(photo.convert("RGB"), session=_SESSION[0])
        before = cut
        cut = apply_erase(cut, erase)
        # обличчя гумка не чіпає: мазок упритул до щоки не «відкусить» пів голови
        face = find_face(photo) if cut is not None else None
        if face is not None:
            fx, fy, fw, fh = face
            sx, sy = cut.width / photo.width, cut.height / photo.height
            guard = Image.new("L", cut.size, 0)
            ImageDraw.Draw(guard).ellipse(((fx + fw * 0.06) * sx, (fy - fh * 0.25) * sy,
                                           (fx + fw * 0.94) * sx, (fy + fh * 1.0) * sy), fill=255)
            guard = guard.filter(ImageFilter.GaussianBlur(3))
            a = Image.composite(before.getchannel("A"), cut.getchannel("A"), guard)
            cut.putalpha(a)
    return cut


def fill_torso(a, face):
    """Під обличчям, у смузі тулуба, тла бути не може: світлий одяг на світлому тлі модель інколи
    «простріляє» діркою (Хетчиков, 10.11). У кожному рядку від підборіддя донизу заповнюємо
    проміжок між крайніми точками силуету в межах тулуба. Простір між рукою й боком лежить
    ширше за цю смугу, його не чіпаємо."""
    import numpy as np
    fx, fy, fw, fh = face
    h, w = a.shape
    cx = fx + fw / 2
    x0, x1 = max(0, int(cx - 1.1 * fw)), min(w, int(cx + 1.1 * fw))
    if x1 - x0 < 10:
        return a
    a = a.copy()
    for y in range(min(h, int(fy + 1.15 * fh)), h):
        idx = np.flatnonzero(a[y, x0:x1] > 128)
        if idx.size and idx[-1] - idx[0] > 0.6 * (x1 - x0):
            a[y, x0 + idx[0]:x0 + idx[-1] + 1] = 255
    return a


def _cut_person(photo: Image.Image, contour=None):
    """Вирізає людину з фото (прибирає тло).

    Контур веде birefnet-portrait з обробкою країв (alpha matting) — так акуратніше волосся.
    Друга модель, u2net_human_seg, «бачить» лише людину: великі шматки, які birefnet
    вважає людиною, а вона — ні (рюкзак, чужа рука), вирізаються. Дрібні розбіжності
    по краю не чіпаємо, щоб контур лишався рівним.
    Якщо моделі сильно не згодні між собою (темний одяг на темному тлі тощо) — повертає
    None, і картка бере фото м'яким овалом без вирізання."""
    global _SESSION
    try:
        import cv2
        import numpy as np
        from rembg import new_session, remove
    except ImportError:
        return None
    if _SESSION is None:
        _SESSION = [new_session("birefnet-portrait"), new_session("u2net_human_seg")]
    rgb = photo.convert("RGB")
    if contour:
        return cut_with_contour(rgb, contour)
    try:
        # без alpha matting: на світлому тлі він лишав «пух» зі шматочків стіни навколо обличчя
        out = remove(rgb, session=_SESSION[0])
    except Exception:                                        # matting інколи падає — тоді без нього
        out = remove(rgb, session=_SESSION[0])
    a = np.array(out.getchannel("A")).astype("float32")
    if plain_background(rgb):
        # Меморіал часто вже прибрав тло (рівний сірий фон) — тут точна модель не помиляється,
        # а «чистка» другою моделлю лише відрізає спорядження й одяг. Беремо контур як є.
        out.putalpha(Image.fromarray(a.clip(0, 255).astype("uint8")))
        return out
    b = np.array(remove(rgb, session=_SESSION[1]).getchannel("A")).astype("float32")
    # великі «чужі» шматки: є в birefnet, немає в human_seg
    foreign = ((a > 128) & (b < 40)).astype("uint8")
    face = find_face(photo)
    if face is not None:
        # голову (панама, кепка, шолом) не чистимо: тут точна модель надійніша,
        # а human_seg часто «відкушує» головні убори
        fx, fy, fw, fh = face
        hh, ww = a.shape
        foreign[max(0, int(fy - 1.1 * fh)):min(hh, int(fy + 0.9 * fh)),
                max(0, int(fx - 1.1 * fw)):min(ww, int(fx + 2.1 * fw))] = 0
    k = max(5, int(min(a.shape) * 0.035)) | 1
    foreign = cv2.morphologyEx(foreign, cv2.MORPH_OPEN, np.ones((k, k), "uint8"))
    foreign = cv2.dilate(foreign, np.ones((7, 7), "uint8"))
    a = a * (1 - foreign)
    # шматки, що тримаються за фігуру лише тонким «перешийком» (чужа рука, предмет збоку):
    # розділяємо фігуру великим «розмиканням» і лишаємо тільки частину, де голова й торс
    fig = (a > 128).astype("uint8")
    kk = max(9, int(min(a.shape) * 0.09)) | 1
    core = cv2.morphologyEx(fig, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kk, kk)))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(core, 8)
    if n > 2:
        main = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        keep = cv2.dilate((labels == main).astype("uint8"),
                          cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kk * 2 + 1, kk * 2 + 1)))
        if face is not None:           # поля панами, вуха, козирок — тонкі, але їх не відрізаємо
            fx, fy, fw, fh = face
            keep[max(0, int(fy - 1.1 * fh)):int(fy + 0.9 * fh),
                 max(0, int(fx - 1.1 * fw)):int(fx + 2.1 * fw)] = 1
        a = a * keep
    # наскільки моделі згодні щодо силуету
    am, bm = a > 128, b > 128
    union = (am | bm).sum()
    iou = (am & bm).sum() / union if union else 0
    if iou < 0.80:
        print(f"cut_person: моделі не згодні (IoU {iou:.2f}) — фото без вирізання")
        return None
    if face is not None:
        a = fill_torso(a, face)
    out.putalpha(Image.fromarray(a.clip(0, 255).astype("uint8")))
    return out


def halo(size, center, radius, color, strength):
    """М'яке світле коло за людиною, щоб вирізане фото не виглядало пласким."""
    layer = Image.new("RGBA", size, color + (0,))
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).ellipse((center[0] - radius, center[1] - radius,
                                   center[0] + radius, center[1] + radius), fill=strength)
    layer.putalpha(mask.filter(ImageFilter.GaussianBlur(radius * 0.45)))
    return layer


def keep_main_figure(alpha: Image.Image) -> Image.Image:
    """Залишає в масці лише найбільшу суцільну фігуру (людину), прибирає залишки тла."""
    import cv2
    import numpy as np
    a = np.array(alpha)
    n, labels, stats, _ = cv2.connectedComponentsWithStats((a > 100).astype("uint8"), 8)
    if n <= 2:
        return alpha
    main = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    keep = cv2.dilate((labels == main).astype("uint8"), np.ones((7, 7), "uint8"))
    return Image.fromarray((a * keep).astype("uint8"))


MEMORIAL_LOGO_FILE = "memorial_white.png"   # лого «Меморіалу» внизу картки (варіанти — у папці marks)

BACKGROUNDS = {                   # підкладка від дизайнера: рваний папір кольору категорії
    "civilians": ROOT / "backgrounds" / "civilians_birds.jpg",  # графіт із птахами + теплий графітово-синій папір
    "children": ROOT / "backgrounds" / "civilians_birds.jpg",
    "militaries": ROOT / "backgrounds" / "militaries.jpg",
}


def _bg_path(category):
    import os
    alt = os.environ.get("CIVIL_BG")
    if alt and category in ("civilians", "children"):
        return ROOT / "backgrounds" / alt
    return BACKGROUNDS.get(category)


def background(category: str):
    """Підкладка картки: файл дизайнера, обрізаний до квадрата (низ із папером зберігається)."""
    path = _bg_path(category)
    if not path or not Path(path).exists():
        return gradient((W, H), BG_TOP, BG_BOTTOM)
    bg = Image.open(path).convert("RGB")
    bg = bg.resize((W, round(bg.height * W / bg.width)), Image.LANCZOS)
    bg = bg.crop((0, bg.height - H, W, bg.height))
    if Path(path).stem.endswith("_birds"):        # тло з птахами вже готове: темний графіт, світлі птахи
        return bg
    # темна частина підкладки майже чорна — піднімаємо її до графіту АКМЦ (#3c3c3c),
    # зберігаючи ледь помітну текстуру; папір і кольорова смуга не змінюються
    dark = ImageOps.grayscale(bg).point(lambda v: 255 if v < 40 else max(0, 255 - (v - 40) * 12))
    lifted = ImageChops.add(gradient((W, H), BG_TOP, BG_BOTTOM), bg.point(lambda v: int(v * 0.9)))
    return Image.composite(lifted, bg, dark.filter(ImageFilter.GaussianBlur(1)))



def decontaminate_edge(duo, alpha):
    """Прибирає світлий ореол: на краю вирізу пікселі ще містять колір старого тла фото.
    У смузі біля контуру замінюємо колір на колір сусідніх внутрішніх пікселів людини."""
    import numpy as np
    core = alpha.point(lambda v: 255 if v > 220 else 0).filter(ImageFilter.MinFilter(9))
    c = np.asarray(core, dtype=np.float32) / 255.0
    img = np.asarray(duo, dtype=np.float32)
    acc = np.zeros_like(img)
    wsum = np.zeros_like(c)
    for r in (4, 10, 22):                      # дедалі ширше — щоб дотягнутись до краю
        cb = np.asarray(core.filter(ImageFilter.GaussianBlur(r)), dtype=np.float32) / 255.0
        pb = np.stack([np.asarray(Image.fromarray((img[..., i] * c).astype(np.uint8)).filter(
            ImageFilter.GaussianBlur(r)), dtype=np.float32) / 255.0 for i in range(3)], -1) * 255.0
        take = (wsum < 0.5) & (cb > 0.02)
        acc[take] = pb[take] / cb[take][:, None]
        wsum[take] = 1.0
    inside = np.where(wsum[..., None] > 0, acc, img * 0.6)
    band = 1.0 - np.asarray(core.filter(ImageFilter.GaussianBlur(2)), dtype=np.float32) / 255.0
    band = band[..., None]
    out = img * (1 - band) + np.minimum(inside, img) * band   # лише темніше, ніколи не світліше
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))


def make_card(photo: Image.Image, *, category, name, subtitle, city, years, credit=True, nocut=False,
              contour=None, erase=None, silhouette=None) -> bytes:
    """silhouette: None – звичайне фото; "line" – тонка світла лінія по контуру силуету;
    "glow" – напівпрозорий силует зі світінням по контуру (16.12, тест)."""
    accent = ACCENT.get(category, ACCENT["civilians"])
    card = background(category)

    # --- фото: чорно-біле, праворуч унизу, з м'яким переходом у тло
    # Фото: людина праворуч, тло фото прибране, краї плавно розчиняються.
    # Масштаб — за обличчям, щоб на всіх картках воно було однакового розміру.
    photo = upscale(photo)
    gray = ImageOps.autocontrast(ImageOps.grayscale(photo), cutoff=1)
    duo = ImageOps.colorize(gray, black=PHOTO_DARK, white=PHOTO_LIGHT, mid=PHOTO_MID)
    face = find_face(photo)
    floated = False
    if face is not None:
        fx, fy, fw, fh = face
        fcy = fy + fh / 2
        scale = FACE_H * H / fh
        # якщо фото по плечі — збільшуємо, щоб низ фото діставав до низу картки (не «висіло» в повітрі),
        # але обличчя не більше 32% висоти картки
        scale = max(scale, (1 - FACE_CY) * H / max(1, photo.height - fcy))
        paper = bool(BACKGROUNDS.get(category))
        scale = min(scale, (_knob("CARD_FACECAP", 0.38) if paper else 0.32) * H / fh, 2.4 * H / photo.height)
        ox = int(FACE_CX * W - (fx + fw / 2) * scale)
        oy = int(FACE_CY * H - (fy + fh / 2) * scale)
        # фото по плечі, яке не дістає до низу: опускаємо його (обличчя не нижче 60% висоти),
        # щоб людина не «висіла» в повітрі
        bottom = oy + photo.height * scale
        target = H if paper else H - 31        # на папері людина стоїть на самому низу картки
        if bottom < target:
            max_shift = int((_knob("CARD_MAXDOWN", 0.62) if paper else 0.60) * H - (oy + fcy * scale))
            oy += max(0, min(int(target - bottom), max_shift))
            floated = oy + photo.height * scale < target - 4
    else:                                                  # обличчя не знайдено — як раніше
        floated = False
        scale = 0.80 * H / photo.height
        ox = W - int(photo.width * scale * 0.90)
        oy = H - int(photo.height * scale)
    size = (max(1, int(photo.width * scale)), max(1, int(photo.height * scale)))
    duo = duo.resize(size, Image.LANCZOS).filter(ImageFilter.UnsharpMask(radius=2, percent=60, threshold=2))

    cut = None if nocut else cut_person(photo, contour, erase)       # nocut — редакторка попросила фото без вирізання
    on_paper = cut is not None and BACKGROUNDS.get(category)
    if on_paper:
        # на підкладці з папером людина вирізана чітко по контуру, без розчинення країв;
        # плавно зникає лише низ, якщо фото не дістає до низу картки
        alpha = cut.getchannel("A").resize(size, Image.LANCZOS)
        # контур уже акуратний (matting); прибираємо ледь помітний серпанок і м'яко розмиваємо край на 1–2 px
        # чіткий край: напівпрозору облямівку (там змішане тло) відрізаємо, підтягуємо край
        # на 1–2 px всередину і лише потім ледь розмиваємо
        raw = alpha
        alpha = alpha.point(lambda v: 0 if v < 110 else min(255, int((v - 110) * 255 / 100)))
        alpha = keep_main_figure(alpha)
        alpha = alpha.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(1.1))
        if face is not None:
            # біля голови поля панами й козирки тонкі й напівпрозорі для моделі — тут поріг м'якший
            soft = raw.point(lambda v: 0 if v < 70 else min(255, int((v - 70) * 255 / 110)))
            soft = soft.filter(ImageFilter.MinFilter(3))
            box = (max(0, int((fx - 1.1 * fw) * scale)), max(0, int((fy - 1.1 * fh) * scale)),
                   min(size[0], int((fx + 2.1 * fw) * scale)), min(size[1], int((fy + 0.9 * fh) * scale)))
            if box[2] > box[0] and box[3] > box[1]:
                zone = Image.new("L", size, 0)
                ImageDraw.Draw(zone).rectangle(box, fill=255)
                zone = zone.filter(ImageFilter.GaussianBlur(fw * scale * 0.15))
                alpha = ImageChops.lighter(alpha, ImageChops.multiply(soft.filter(ImageFilter.GaussianBlur(1.0)), zone))
        # людина не заходить на колонку тексту: зсуваємо праворуч (обличчя лишається в кадрі)
        bbox = alpha.point(lambda v: 255 if v > 40 else 0).getbbox()
        if bbox and ox + bbox[0] < 545:
            face_x = ox + (fx + fw / 2) * scale if face is not None else ox + size[0] / 2
            ox += int(max(0, min(545 - (ox + bbox[0]), W - 260 - face_x)))
        # голова (з вухами) не виходить за білу рамку праворуч
        # Праву межу голови беремо з самого вирізу (рядки від маківки до підборіддя), а не з рамки
        # обличчя: в обличчя, повернутого вбік (Степаненко, 13.11), вухо й потилиця далеко праворуч.
        head_r = None
        if face is not None:
            head_r = (fx + fw * 1.12) * scale
            # лише рядки від маківки до рівня вух: нижче (біля підборіддя) уже комір і плече —
            # вони не голова, і через них тіло не діставало до краю картки й розмивалося (Кузьменко, 21.11)
            y0, y1 = max(0, int((fy - 0.9 * fh) * scale)), min(size[1], int((fy + 0.65 * fh) * scale))
            x1 = min(size[0], int((fx + fw * 2.4) * scale))
            if y1 > y0 and x1 > 0:
                hb = alpha.crop((0, y0, x1, y1)).point(lambda v: 255 if v > 60 else 0).getbbox()
                if hb:
                    head_r = max(head_r, hb[2])
            head_right = ox + head_r
            if head_right > W - 34:
                ox -= int(head_right - (W - 34))
        # тіло обрізане правим краєм фото → ставимо цей зріз упритик до правого краю картки
        # (якщо при цьому голова з вухами лишається в рамці)
        a_np = alpha.crop((size[0] - 10, 0, size[0], size[1])).getextrema()
        if a_np[1] > 60:
            ox_edge = W - size[0]
            if face is not None:                # вухо не далі ніж на 40 px від краю картки
                ox_edge = min(ox_edge, int(W - 34 - head_r))
            ox = max(ox, ox_edge)
        # людина зрізана знизу вище за край фото (стіл, контур редакторки) — опускаємо, щоб
        # нижній край вирізу ліг на низ картки: людина стоїть, а не висить у повітрі
        rows = alpha.point(lambda v: 255 if v > 60 else 0).getbbox()
        if rows and rows[3] < size[1] - 4 and oy + rows[3] < H:
            oy += min(H - (oy + rows[3]), int(0.3 * H))      # не більше 30% — обличчя лишається вгорі
        right_in = ox + size[0] < W - 2
        # спершу чіткий контур, а розчиняється лише вузька смужка (~35 px) біля краю фото
        edge = 35 / size[0]
        top_cut = alpha.crop((0, 0, size[0], 3)).getextrema()[1] > 100      # голова обрізана верхом фото
        left_f = edge
        right_f = edge if right_in else 0
        if face is not None:
            # рука чи плече, обрізані краєм фото збоку, не «висять у повітрі»: плавно розчиняємо
            # усе від краю фото майже до самого тіла (обличчя й плечі лишаються щільними)
            fl = (fx - fw * 0.55) * scale                          # трохи лівіше обличчя
            fr = size[0] - (fx + fw * 1.55) * scale                # трохи правіше обличчя
            if alpha.crop((0, 0, 10, size[1])).getextrema()[1] > 60 and fl > 60:
                left_f = max(edge, min(0.45, fl * 0.85 / size[0]) * _knob("CARD_SIDEFADE", 0.6))
                if _knob("CARD_SIDEFADE_PX", 55):        # 17.12 (Юля): фіксована вузька смуга розчинення біля краю фото, 55 px (було – до третини фото)
                    left_f = max(edge, _knob("CARD_SIDEFADE_PX", 55) / size[0])
            if right_in and alpha.crop((size[0] - 10, 0, size[0], size[1])).getextrema()[1] > 60 and fr > 60:
                right_f = max(edge, min(0.45, fr * 0.85 / size[0]) * _knob("CARD_SIDEFADE", 0.6))
                if _knob("CARD_SIDEFADE_PX", 55):
                    right_f = max(edge, _knob("CARD_SIDEFADE_PX", 55) / size[0])
        alpha = ImageChops.multiply(alpha, fade_mask(size, left=left_f, top=(35 / size[1]) if top_cut else 0,
                                                     right=right_f,
                                                     bottom=_knob("CARD_BOTTOMFADE", 0.14) if floated else 0))
    elif cut is not None:
        alpha = cut.getchannel("A").resize(size, Image.LANCZOS)
        alpha = alpha.filter(ImageFilter.MinFilter(5)).filter(ImageFilter.GaussianBlur(8))
        alpha = ImageChops.multiply(alpha, fade_mask(size, left=0, top=0, right=0.06, bottom=0.18))
    elif BACKGROUNDS.get(category):
        # вирізати надійно не вийшло — фото м'яким овалом навколо обличчя, без різких меж
        alpha = Image.new("L", size, 0)
        cx = (fx + fw / 2) * scale if face is not None else size[0] / 2
        cy = (fy + fh / 2) * scale if face is not None else size[1] * 0.4
        r = (fw * scale if face is not None else size[0] * 0.3)
        ImageDraw.Draw(alpha).ellipse((cx - r * 1.6, cy - r * 1.5, cx + r * 1.6, cy + r * 3.2), fill=255)
        alpha = alpha.filter(ImageFilter.GaussianBlur(r * 0.45))
        # краї самого фото (особливо верх) теж розчиняємо, щоб не було прямих зрізів
        alpha = ImageChops.multiply(alpha, fade_mask(size, left=0.2, top=0.2, right=0.1, bottom=0))
    else:
        alpha = fade_mask(size, left=0.35, top=0.25, right=0.06, bottom=0.18)

    if on_paper:
        duo = decontaminate_edge(duo, alpha)
    layer = Image.new("RGB", (W, H))
    mask = Image.new("L", (W, H), 0)
    layer.paste(duo, (ox, oy))
    mask.paste(alpha, (ox, oy))
    # ліва колонка з текстом лишається чистою: людина м'яко зникає ліворуч
    ramp = Image.linear_gradient("L").rotate(90, expand=True).resize((W, H))   # 0 зліва → 255 справа
    ramp = ramp.point(lambda v: 0 if v < 100 else min(255, int((v - 100) * 255 / 70)))
    if on_paper:
        ramp = Image.new("L", (W, H), 255)      # людина ціла, текст лягає поверх
    pmask = ImageChops.multiply(mask, ramp)
    if silhouette == "glow":
        # напівпрозора темна фігура: крізь неї приглушено просвічує тло й папір (Юля 16.12 – «як душа»),
        # однаково для світлих і темних силуетів, щоб світлий контур був контрастним
        card.paste((18, 18, 20), (0, 0), pmask.point(lambda v: int(v * 0.72)))
    elif silhouette == "glow_solid":
        # суцільна сіра фігура (варіант, який Юля обвела 16.12): папір не просвічує,
        # колір однаковий для світлих і темних силуетів
        card.paste((84, 84, 82), (0, 0), pmask)
    elif silhouette == "glow_grey":
        # фігура «з паперу»: колір нижнього паперу протягнуто на всю фігуру, без рваного краю
        # і без темного верху голови (Юля 16.12, на прикладі Сліпцова)
        import numpy as _np
        region = _np.asarray(card.convert("RGB").crop((int(W * 0.55), int(H * 0.80), int(W * 0.95), int(H * 0.90))))
        paper_col = tuple(int(c) for c in _np.median(region.reshape(-1, 3), axis=0))
        card.paste(paper_col, (0, 0), pmask)
        dark = _knob("SIL_PAPER_DARK", 0.42)    # 16.12: Юля попросила на пів тону темніше (було 0.25)
        card.paste((18, 18, 20), (0, 0), pmask.point(lambda v: int(v * dark)))
    else:
        card.paste(layer, (0, 0), pmask)
    if silhouette:
        hard = pmask.point(lambda v: 255 if v > 110 else 0)
        edge = ImageChops.subtract(hard.filter(ImageFilter.MaxFilter(5)), hard.filter(ImageFilter.MinFilter(3)))
        # лінію малюємо лише по обрису людини, не по зрізу фото і не по краю картки
        inner = Image.new("L", (W, H), 0)
        aw, ah = alpha.size
        ImageDraw.Draw(inner).rectangle((max(ox, 0) + 10, max(oy, 0) + 10,
                                         min(ox + aw, W) - 11, min(oy + ah, H) - 11), fill=255)
        edge = ImageChops.multiply(edge, inner.filter(ImageFilter.GaussianBlur(6)))
        edge = edge.filter(ImageFilter.GaussianBlur(0.8))
        if silhouette in ("glow", "glow_grey", "glow_solid"):
            glow = edge.filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.GaussianBlur(10))
            card.paste((235, 235, 230), (0, 0), glow.point(lambda v: int(v * 0.55)))
            card.paste((245, 245, 240), (0, 0), edge.point(lambda v: int(v * 0.75)))
        else:
            card.paste((240, 240, 235), (0, 0), edge.point(lambda v: int(v * 0.85)))

    if BACKGROUNDS.get(category):
        # м'яка тінь у правому нижньому куті: тіло плавно темніє і зливається з тлом —
        # так ховаються дрібні недоліки вирізання збоку. Обличчя тінь не зачіпає.
        gx = Image.linear_gradient("L").rotate(90, expand=True).resize((W, H))          # 0 зліва → 255 справа
        gy = Image.linear_gradient("L").resize((W, H))                                   # 0 вгорі → 255 внизу
        diag = ImageChops.multiply(gx.point(lambda v: max(0, (v - 150) * 255 // 105)),
                                   gy.point(lambda v: max(0, (v - 90) * 255 // 165)))
        if face is not None:
            fcx, fcy_ = ox + (fx + fw / 2) * scale, oy + (fy + fh / 2) * scale
            r = fw * scale * 1.1
            protect = Image.new("L", (W, H), 255)
            ImageDraw.Draw(protect).ellipse((fcx - r, fcy_ - r * 1.3, fcx + r, fcy_ + r * 1.3), fill=0)
            diag = ImageChops.multiply(diag, protect.filter(ImageFilter.GaussianBlur(r * 0.5)))
        person_m = ImageChops.multiply(mask, ramp)
        strength = ImageChops.add(person_m.point(lambda v: int(v * 0.55)), Image.new("L", (W, H), 45))
        card.paste((24, 23, 22), (0, 0), ImageChops.multiply(diag, strength))

    # затемнення внизу, щоб підпис читався поверх фото
    shade_h = 300
    shade = Image.new("RGBA", (W, shade_h), BG_BOTTOM + (0,))
    sa = Image.linear_gradient("L").resize((W, shade_h)).point(lambda v: int(v * (0.55 if BACKGROUNDS.get(category) else 0.9)))
    shade.putalpha(sa)
    card.paste(shade, (0, H - shade_h), shade)

    if BACKGROUNDS.get(category):
        # темна підкладка під підписом «Хвилина мовчання» зліва внизу — для контрасту
        fh_, fw_ = 300, 760
        vy = Image.linear_gradient("L").resize((fw_, fh_))                       # 0 вгорі → 255 внизу
        hx = Image.linear_gradient("L").rotate(90, expand=True).resize((fw_, fh_))
        hx = ImageOps.invert(hx)                                                 # 255 зліва → 0 справа
        fm = ImageChops.multiply(vy.point(lambda v: min(255, int(v * 1.6))), hx.point(lambda v: min(255, int(v * 1.5))))
        card.paste((10, 10, 12), (0, H - fh_), fm.point(lambda v: int(v * 0.85)))

    d = ImageDraw.Draw(card)
    margin = 72
    col_w = 470                    # ліва колонка тексту — не заходить на обличчя

    # --- тонка рамка
    d.rectangle((28, 28, W - 29, H - 29), outline=accent, width=3)

    # --- ім'я: кожне слово з нового рядка; шрифт зменшується, якщо слово довге
    y = 96
    size = 84
    while size > 52 and max(d.textlength(p, font=font("Bold", size)) for p in name.split()) > col_w + 60:
        size -= 4
    name_font = font("Bold", size)
    for part in name.split():
        d.text((margin, y), part, font=name_font, fill=NAME_COLOR)
        y += int(size * 1.13)
    y += 14

    # --- роки життя одразу під ім'ям
    if years:
        d.text((margin, y), years, font=font("SemiBold", 36), fill=YEARS_COLOR)
        y += 62

    # --- професія / підрозділ
    if subtitle:
        sub_font = font("Medium", 34)
        for line in wrap(d, subtitle, sub_font, col_w)[:3]:
            d.text((margin, y), line, font=sub_font, fill=SUBTITLE.get(category, YELLOW))
            y += 44
        y += 20

    # --- місто
    if city:
        draw_pin(d, margin + 13, y + 14, YELLOW)
        city_font = font("SemiBold", 34)
        for line in wrap(d, city, city_font, col_w - 44)[:2]:
            d.text((margin + 42, y), line, font=city_font, fill=WHITE)
            y += 44

    # --- низ: «Хвилина мовчання» + лого «Меморіалу» (на прохання платформи — замість голуба й жетона)
    MEMORIAL_LOGO = ROOT / "marks" / MEMORIAL_LOGO_FILE
    lines = []
    if MEMORIAL_LOGO.exists():
        ml = Image.open(MEMORIAL_LOGO).convert("RGBA")
        mw = 300
        ml = ml.resize((mw, int(ml.height * mw / ml.width)), Image.LANCZOS)
        ly = H - 78 - ml.height
        lines.append(((margin, ly - 58), "Хвилина мовчання", font("Bold", 36), YELLOW))
    else:
        ml, ly = None, 0
        lines.append(((margin, H - 160), "Хвилина мовчання", font("Bold", 34), YELLOW))
    # м'яка тінь під підписом — читається і на папері, і на одязі людини
    sh = Image.new("L", (W, H), 0)
    sd = ImageDraw.Draw(sh)
    for xy, text, f, _ in lines:
        sd.text((xy[0] + 2, xy[1] + 3), text, font=f, fill=230)
    card.paste((0, 0, 0), (0, 0), sh.filter(ImageFilter.GaussianBlur(5)))
    for xy, text, f, color in lines:
        d.text(xy, text, font=f, fill=color)
    if ml is not None:
        shadow = ml.getchannel("A").filter(ImageFilter.GaussianBlur(5)).point(lambda v: int(v * 0.8))
        card.paste((0, 0, 0), (margin + 2, ly + 3), shadow)
        card.paste(ml, (margin, ly), ml)
    if LOGO.exists():
        # лінії логотипа вже потовщені у файлі logo.png, тут лише якісне зменшення
        logo = Image.open(LOGO).convert("RGBA")
        lw = 140
        logo = logo.resize((lw, int(logo.height * lw / logo.width)), Image.LANCZOS)
        card.paste(logo, (W - lw - 64, 64), logo)   # правий верхній кут — там темне тло

    out = io.BytesIO()
    card.save(out, "JPEG", quality=92)
    return out.getvalue()


_SIL_CACHE = {}


def photo_is_silhouette(url: str) -> bool:
    """Чи стоїть на «Меморіалі» замість фото силует-заглушка (результат запам'ятовується)."""
    if not url:
        return False
    if url not in _SIL_CACHE:
        try:
            _SIL_CACHE[url] = is_silhouette(Image.open(io.BytesIO(requests.get(url, timeout=60).content)))
        except Exception:
            _SIL_CACHE[url] = False
    return _SIL_CACHE[url]


def card_for_person(person, city: str, nocut: bool = False, contour=None, erase=None, silhouette=None) -> bytes:
    from memorial import parse_date
    raw = requests.get(person.photo, timeout=60).content
    photo = Image.open(io.BytesIO(raw))
    if silhouette is None and photo_is_silhouette(person.photo):
        # 16.12 (Юля): силует замість фото – фігура кольору паперу на пів тону темніша зі світним контуром;
        # «Без вирізання» для силуету не має сенсу
        silhouette, nocut = "glow_grey", False
    if person.cat == "militaries":
        subtitle = ", ".join(person.fields.get("Військовий підрозділ", [])[:1]) or person.occupation
    else:
        subtitle = person.occupation
    b = parse_date(person.f("Дата народження"))
    dd = parse_date(person.f("Дата загибелі"))
    years = f"{b[0]} — {dd[0]}" if b and dd else ""
    return make_card(photo, category=person.cat, name=person.name, subtitle=subtitle,
                     city=city, years=years, nocut=nocut, contour=contour, erase=erase, silhouette=silhouette)
