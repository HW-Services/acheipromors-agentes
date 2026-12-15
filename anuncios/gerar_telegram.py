"""Gera as artes do anúncio do canal do Telegram (post 1080x1350 e story 1080x1920).
Uso (no PC): pip install qrcode && python anuncios/gerar_telegram.py"""
import sys
from pathlib import Path

import qrcode
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agentes.designer import COR_DESTAQUE, COR_FUNDO, COR_ROXO_ESCURO, COR_TEXTO, COR_CINZA, _logo, fonte  # noqa

LINK = "t.me/acheipromors"
PASTA = Path(__file__).resolve().parent


def _qr(tam):
    qr = qrcode.QRCode(border=2, box_size=10, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data("https://" + LINK)
    qr.make(fit=True)
    img = qr.make_image(fill_color=COR_ROXO_ESCURO, back_color=(255, 255, 255)).convert("RGB")
    return img.resize((tam, tam), Image.NEAREST)


def _aviao(d, cx, cy, r):
    """Ícone de avião de papel (símbolo do Telegram), num círculo amarelo."""
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=COR_DESTAQUE)
    k = r / 100
    pts = [(cx - 52 * k, cy + 2 * k), (cx + 50 * k, cy - 40 * k), (cx + 30 * k, cy + 48 * k),
           (cx + 2 * k, cy + 22 * k)]
    d.polygon(pts, fill=COR_ROXO_ESCURO)
    d.polygon([(cx + 2 * k, cy + 22 * k), (cx - 10 * k, cy + 44 * k), (cx - 14 * k, cy + 12 * k)],
              fill=(90, 40, 160))


def _centro(d, y, texto, f, cor, larg):
    d.text((larg / 2, y), texto, font=f, fill=cor, anchor="ma")


def post():
    W, H = 1080, 1350
    img = Image.new("RGB", (W, H), COR_FUNDO)
    d = ImageDraw.Draw(img)
    _logo(img, 70, 90, 64)
    _aviao(d, W / 2, 330, 120)
    _centro(d, 490, "Agora temos um", fonte(64, peso=800), COR_TEXTO, W)
    _centro(d, 570, "canal no Telegram!", fonte(84, peso=900), COR_DESTAQUE, W)
    _centro(d, 700, "Ofertas de todos os tipos,", fonte(42, peso=500), COR_CINZA, W)
    _centro(d, 754, "compartilhadas todos os dias.", fonte(42, peso=500), COR_CINZA, W)
    q = _qr(300)
    x = (W - 300) // 2
    d.rounded_rectangle((x - 20, 850, x + 320, 1170), radius=28, fill=(255, 255, 255))
    img.paste(q, (x, 860))
    d.rounded_rectangle((140, 1200, W - 140, 1290), radius=45, fill=COR_DESTAQUE)
    _centro(d, 1222, LINK, fonte(46, peso=900), COR_ROXO_ESCURO, W)
    return img


def story():
    W, H = 1080, 1920
    img = Image.new("RGB", (W, H), COR_FUNDO)
    d = ImageDraw.Draw(img)
    _logo(img, 70, 140, 64)
    _aviao(d, W / 2, 470, 150)
    _centro(d, 680, "Agora temos um canal", fonte(70, peso=800), COR_TEXTO, W)
    _centro(d, 770, "de ofertas no Telegram!", fonte(76, peso=900), COR_DESTAQUE, W)
    _centro(d, 910, "Todos os tipos de ofertas,", fonte(46, peso=500), COR_CINZA, W)
    _centro(d, 970, "compartilhadas diariamente.", fonte(46, peso=500), COR_CINZA, W)
    _centro(d, 1110, "Toque no link e entre:", fonte(48, peso=800), COR_TEXTO, W)
    # espaço livre (1190-1380) para a figurinha de link do Instagram
    q = _qr(260)
    x = (W - 260) // 2
    d.rounded_rectangle((x - 18, 1440, x + 278, 1736), radius=26, fill=(255, 255, 255))
    img.paste(q, (x, 1458))
    _centro(d, 1770, LINK, fonte(44, peso=900), COR_DESTAQUE, W)
    return img


if __name__ == "__main__":
    post().save(PASTA / "telegram_post.jpg", quality=92)
    story().save(PASTA / "telegram_story.jpg", quality=92)
    print("Artes salvas em", PASTA)
