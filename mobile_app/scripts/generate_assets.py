# -*- coding: utf-8 -*-
"""HoopStat 훕스탯 앱 아이콘 · 스플래시 자동 생성기 (Pillow).

실행:  python scripts/generate_assets.py      (mobile_app 폴더에서)

만드는 것
  assets/icon-1024.png              1024x1024 마스터 아이콘 (다크 네이비 + 오렌지 농구공 + HS)
  assets/icon-foreground-1024.png   Android 적응형 아이콘 전경(투명 배경)
  assets/splash-2732.png            2732x2732 마스터 스플래시
  android/.../mipmap-*/             ic_launcher / ic_launcher_round / ic_launcher_foreground (mdpi~xxxhdpi)
  android/.../drawable*/splash.png  세로·가로 해상도별 스플래시
  ios/.../AppIcon.appiconset/       1024 아이콘 (Xcode가 모든 크기를 자동 생성하는 단일 아이콘 방식)
  ios/.../Splash.imageset/          2732 스플래시 3종

android/ · ios/ 폴더가 아직 없으면 해당 플랫폼 배치는 건너뛴다.
"""
import os
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "assets")
ANDROID_RES = os.path.join(ROOT, "android", "app", "src", "main", "res")
IOS_ASSETS = os.path.join(ROOT, "ios", "App", "App", "Assets.xcassets")

NAVY = (11, 18, 32)          # #0b1220
NAVY_LIGHT = (24, 38, 66)
ORANGE = (255, 122, 26)      # #ff7a1a
ORANGE_DARK = (214, 84, 6)
ORANGE_LIGHT = (255, 170, 84)
WHITE = (255, 255, 255)
MUTED = (148, 163, 184)

FONT_DIRS = [r"C:\Windows\Fonts", "/usr/share/fonts/truetype/dejavu", "/System/Library/Fonts", "/Library/Fonts"]
LATIN_BOLD = ["bahnschrift.ttf", "segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf", "Helvetica.ttc"]
KOREAN_BOLD = ["malgunbd.ttf", "malgun.ttf", "AppleSDGothicNeo.ttc", "NanumGothicBold.ttf"]


def load_font(candidates, size):
    for name in candidates:
        for d in FONT_DIRS:
            path = os.path.join(d, name)
            if os.path.exists(path):
                font = ImageFont.truetype(path, size)
                if name == "bahnschrift.ttf":
                    try:
                        font.set_variation_by_name("Bold")
                    except Exception:
                        pass
                return font
    print("  [경고] 글꼴을 찾지 못해 기본 글꼴을 씁니다:", candidates)
    return ImageFont.load_default(size)


def radial_background(size, inner=NAVY_LIGHT, outer=NAVY):
    """가운데가 살짝 밝은 다크 네이비 배경."""
    small = 256
    grad = Image.new("L", (small, small))
    px = grad.load()
    c = (small - 1) / 2
    for y in range(small):
        for x in range(small):
            d = ((x - c) ** 2 + (y - c) ** 2) ** 0.5 / (c * 1.25)
            px[x, y] = int(255 * max(0.0, 1.0 - d) ** 1.6)
    grad = grad.resize((size, size), Image.LANCZOS)
    return Image.composite(Image.new("RGB", (size, size), inner), Image.new("RGB", (size, size), outer), grad)


def draw_ball(diameter, label="HS"):
    """오렌지 농구공 + 가운데 HS 심볼. 투명 배경 RGBA(지름 x 지름)."""
    ss = 2  # 슈퍼샘플링
    d = diameter * ss
    ball = Image.new("RGBA", (d, d), (0, 0, 0, 0))

    # 공 본체: 위 왼쪽이 밝은 입체감
    body = Image.new("RGB", (d, d), ORANGE_DARK)
    shade = Image.new("L", (d, d), 0)
    ImageDraw.Draw(shade).ellipse([-d * 0.25, -d * 0.30, d * 0.85, d * 0.80], fill=255)
    shade = shade.filter(ImageFilter.GaussianBlur(d * 0.12))
    body = Image.composite(Image.new("RGB", (d, d), ORANGE), body, shade)
    hi = Image.new("L", (d, d), 0)
    ImageDraw.Draw(hi).ellipse([d * 0.12, d * 0.08, d * 0.52, d * 0.42], fill=120)
    hi = hi.filter(ImageFilter.GaussianBlur(d * 0.09))
    body = Image.composite(Image.new("RGB", (d, d), ORANGE_LIGHT), body, hi)

    # 솔기(seam) 선
    seams = ImageDraw.Draw(body)
    w = max(2, int(d * 0.028))
    seams.line([(d / 2, 0), (d / 2, d)], fill=NAVY, width=w)
    seams.line([(0, d / 2), (d, d / 2)], fill=NAVY, width=w)
    seams.arc([-d * 0.62, d * 0.02, d * 0.30, d * 0.98], -90, 90, fill=NAVY, width=w)
    seams.arc([d * 0.70, d * 0.02, d * 1.62, d * 0.98], 90, 270, fill=NAVY, width=w)

    mask = Image.new("L", (d, d), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, d - 1, d - 1], fill=255)
    ball.paste(body, (0, 0), mask)

    # HS 글자: 흰색 + 네이비 외곽선
    font = load_font(LATIN_BOLD, int(d * 0.46))
    draw = ImageDraw.Draw(ball)
    draw.text((d / 2, d / 2), label, font=font, fill=WHITE, anchor="mm",
              stroke_width=max(2, int(d * 0.035)), stroke_fill=NAVY)
    return ball.resize((diameter, diameter), Image.LANCZOS)


def with_shadow(canvas, layer, pos, blur, offset_y, opacity=150):
    shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    alpha = layer.split()[3].point(lambda a: int(a * opacity / 255))
    shadow.paste((0, 0, 0, 255), (pos[0], pos[1] + offset_y), alpha)
    shadow = shadow.filter(ImageFilter.GaussianBlur(blur))
    canvas.alpha_composite(shadow)
    canvas.alpha_composite(layer, pos)


def make_icon(size=1024):
    canvas = radial_background(size).convert("RGBA")
    dia = int(size * 0.68)
    ball = draw_ball(dia)
    pos = ((size - dia) // 2, (size - dia) // 2)
    with_shadow(canvas, ball, pos, blur=size * 0.03, offset_y=int(size * 0.02))
    return canvas.convert("RGB")  # iOS 아이콘은 투명(알파) 금지


def make_foreground(size=1024):
    """Android 적응형 아이콘 전경. 가운데 66% 안전 영역 안에만 그린다."""
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    dia = int(size * 0.52)
    ball = draw_ball(dia)
    canvas.alpha_composite(ball, ((size - dia) // 2, (size - dia) // 2))
    return canvas


def make_splash(size=2732):
    canvas = radial_background(size).convert("RGBA")
    dia = int(size * 0.20)
    ball = draw_ball(dia)
    cx = size // 2
    top = int(size * 0.5 - dia * 0.95)
    with_shadow(canvas, ball, (cx - dia // 2, top), blur=size * 0.012, offset_y=int(size * 0.008))

    draw = ImageDraw.Draw(canvas)
    word_font = load_font(LATIN_BOLD, int(size * 0.062))
    y_word = top + dia + int(size * 0.058)
    hoop_w = draw.textlength("Hoop", font=word_font)
    stat_w = draw.textlength("Stat", font=word_font)
    x0 = cx - (hoop_w + stat_w) / 2
    draw.text((x0, y_word), "Hoop", font=word_font, fill=WHITE, anchor="lm")
    draw.text((x0 + hoop_w, y_word), "Stat", font=word_font, fill=ORANGE, anchor="lm")

    sub_font = load_font(KOREAN_BOLD, int(size * 0.022))
    draw.text((cx, y_word + int(size * 0.058)), "훕스탯 · 아마추어 농구 기록의 모든 것", font=sub_font, fill=MUTED, anchor="mm")
    return canvas.convert("RGB")


def save(img, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    img.save(path, "PNG", optimize=True)
    print(f"  {os.path.relpath(path, ROOT):<70} {img.size[0]}x{img.size[1]}")


def rounded(img, radius_ratio):
    size = img.size[0]
    ss = 4
    mask = Image.new("L", (size * ss, size * ss), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, size * ss - 1, size * ss - 1], radius=int(size * ss * radius_ratio), fill=255)
    out = img.convert("RGBA")
    out.putalpha(mask.resize((size, size), Image.LANCZOS))
    return out


def cover_crop(master, w, h):
    """정사각 마스터를 (w, h)를 꽉 채우도록 줄인 뒤 가운데를 잘라 낸다. 로고는 항상 중앙에 남는다."""
    side = max(w, h)
    scaled = master.resize((side, side), Image.LANCZOS)
    left, top = (side - w) // 2, (side - h) // 2
    return scaled.crop((left, top, left + w, top + h))


def place_android(icon, foreground, splash):
    if not os.path.isdir(ANDROID_RES):
        print("  [건너뜀] android/ 폴더가 없습니다. `npx cap add android` 후 다시 실행하세요.")
        return
    densities = {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}
    for name, px in densities.items():
        folder = os.path.join(ANDROID_RES, f"mipmap-{name}")
        base = icon.resize((px, px), Image.LANCZOS)
        save(rounded(base, 0.20), os.path.join(folder, "ic_launcher.png"))
        save(rounded(base, 0.50), os.path.join(folder, "ic_launcher_round.png"))
        fg = int(px * 108 / 48)
        save(foreground.resize((fg, fg), Image.LANCZOS), os.path.join(folder, "ic_launcher_foreground.png"))

    splashes = {
        "drawable": (480, 320),
        "drawable-land-mdpi": (480, 320), "drawable-land-hdpi": (800, 480), "drawable-land-xhdpi": (1280, 720),
        "drawable-land-xxhdpi": (1600, 960), "drawable-land-xxxhdpi": (1920, 1280),
        "drawable-port-mdpi": (320, 480), "drawable-port-hdpi": (480, 800), "drawable-port-xhdpi": (720, 1280),
        "drawable-port-xxhdpi": (960, 1600), "drawable-port-xxxhdpi": (1280, 1920),
    }
    for folder, (w, h) in splashes.items():
        save(cover_crop(splash, w, h), os.path.join(ANDROID_RES, folder, "splash.png"))


def place_ios(icon, splash):
    if not os.path.isdir(IOS_ASSETS):
        print("  [건너뜀] ios/ 폴더가 없습니다. `npx cap add ios` 후 다시 실행하세요.")
        return
    save(icon, os.path.join(IOS_ASSETS, "AppIcon.appiconset", "AppIcon-512@2x.png"))
    for name in ("splash-2732x2732.png", "splash-2732x2732-1.png", "splash-2732x2732-2.png"):
        save(splash, os.path.join(IOS_ASSETS, "Splash.imageset", name))


def main():
    print("[1/3] 마스터 이미지 생성")
    icon = make_icon(1024)
    foreground = make_foreground(1024)
    splash = make_splash(2732)
    save(icon, os.path.join(ASSETS, "icon-1024.png"))
    save(foreground, os.path.join(ASSETS, "icon-foreground-1024.png"))
    save(splash, os.path.join(ASSETS, "splash-2732.png"))
    # Google Play 스토어 등록용 512 아이콘
    save(icon.resize((512, 512), Image.LANCZOS), os.path.join(ASSETS, "play-store-icon-512.png"))
    print("[2/3] Android 배치")
    place_android(icon, foreground, splash)
    print("[3/3] iOS 배치")
    place_ios(icon, splash)
    print("완료")


if __name__ == "__main__":
    sys.exit(main())
