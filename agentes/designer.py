"""Agente designer: gera as artes do post (1080x1350) e do story (1080x1920) para cada oferta."""
import io

import requests
from PIL import ImageStat, Image, ImageDraw, ImageFont, ImageOps

from . import config

FONTES = config.RAIZ / "assets" / "fonts"
# Identidade acheipromors: roxo da marca + amarelo de destaque
COR_FUNDO = (59, 15, 122)        # #3B0F7A
COR_ROXO_ESCURO = (42, 10, 94)   # #2A0A5E
COR_DESTAQUE = (255, 210, 63)    # #FFD23F
COR_AMARELO = COR_DESTAQUE
COR_TEXTO = (255, 255, 255)
COR_CINZA = (205, 191, 234)      # lilás claro para textos secundários

NOME_LOJA = {"shopee": "SHOPEE", "mercadolivre": "MERCADO LIVRE", "amazon": "AMAZON", "magalu": "MAGALU",
             "aliexpress": "ALIEXPRESS", "americanas": "AMERICANAS",
             "terabyte": "TERABYTE", "kabum": "KABUM!", "pichau": "PICHAU", "shopinfo": "SHOPINFO", "pcyes": "PCYES"}


def fonte(tamanho, negrito=True, peso=None):
    """Poppins (a fonte da logo). peso: 500 normal, 800 negrito, 900 extra."""
    peso = peso or (800 if negrito else 500)
    try:
        return ImageFont.truetype(str(FONTES / f"poppins-latin-{peso}-normal.woff"), tamanho)
    except OSError:
        return ImageFont.truetype(str(FONTES / ("DejaVuSans-Bold.ttf" if negrito else "DejaVuSans.ttf")), tamanho)


def _icone_lupa(tam):
    """Lupa com % (a mesma da logo), desenhada em 4x e reduzida para ficar lisa."""
    k = 4
    big = Image.new("RGBA", (tam * k, tam * k), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    u = tam * k / 120  # o desenho da logo usa uma grade de 120x120
    d.ellipse(((50 - 34 - 5) * u, (50 - 34 - 5) * u, (50 + 34 + 5) * u, (50 + 34 + 5) * u), outline=COR_DESTAQUE,
              width=int(10 * u))
    d.line((75 * u, 75 * u, 104 * u, 104 * u), fill=COR_DESTAQUE, width=int(14 * u))
    r = 7 * u
    d.ellipse((104 * u - r, 104 * u - r, 104 * u + r, 104 * u + r), fill=COR_DESTAQUE)
    for cx, cy in ((40, 40), (60, 60)):
        d.ellipse(((cx - 6.5) * u, (cy - 6.5) * u, (cx + 6.5) * u, (cy + 6.5) * u), fill=COR_TEXTO)
    d.line((62 * u, 36 * u, 38 * u, 64 * u), fill=COR_TEXTO, width=int(6 * u))
    return big.resize((tam, tam), Image.LANCZOS)


def _logo(img, x, cy, altura=64):
    """Desenha a logo (lupa + achei/promo + selo RS) com o centro vertical em cy. Devolve a largura usada."""
    d = ImageDraw.Draw(img)
    icone = _icone_lupa(altura)
    img.paste(icone, (int(x), int(cy - altura / 2)), icone)
    x += altura + 14
    f = fonte(int(altura * 0.72), peso=900)
    d.text((x, cy), "achei", font=f, fill=COR_TEXTO, anchor="lm")
    x += d.textlength("achei", font=f)
    d.text((x, cy), "promo", font=f, fill=COR_DESTAQUE, anchor="lm")
    x += d.textlength("promo", font=f) + 12
    fr = fonte(int(altura * 0.3), peso=800)
    w = d.textlength("RS", font=fr) + 24
    h = altura * 0.46
    d.rounded_rectangle((x, cy - h / 2, x + w, cy + h / 2), radius=h / 2, fill=COR_DESTAQUE)
    d.text((x + w / 2, cy), "RS", font=fr, fill=COR_ROXO_ESCURO, anchor="mm")
    return x + w


def reais(valor):
    s = f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {s}"


def quebrar(draw, texto, fnt, largura, max_linhas):
    palavras, linhas, atual = texto.split(), [], ""
    for p in palavras:
        teste = f"{atual} {p}".strip()
        if draw.textlength(teste, font=fnt) <= largura:
            atual = teste
        else:
            if atual:
                linhas.append(atual)
            atual = p
        if len(linhas) == max_linhas:
            break
    if atual and len(linhas) < max_linhas:
        linhas.append(atual)
    if len(linhas) == max_linhas and " ".join(linhas) != texto:
        ult = linhas[-1]
        while draw.textlength(ult + "…", font=fnt) > largura and " " in ult:
            ult = ult.rsplit(" ", 1)[0]
        linhas[-1] = ult + "…"
    return linhas


_CACHE_IMG = {}
_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
       "Accept": "image/avif,image/webp,image/png,image/jpeg,image/*;q=0.8"}


def _para_rgb(img):
    """PNG com fundo transparente vira produto sobre fundo branco (sem isso pode sumir)."""
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        fundo = Image.new("RGB", img.size, (255, 255, 255))
        fundo.paste(img, mask=img.split()[-1])
        return fundo
    return img.convert("RGB")


def _imagem_util(img):
    """Recusa imagem minúscula ou praticamente de uma cor só (em branco)."""
    if img.width < 120 or img.height < 120:
        return False
    desvio = ImageStat.Stat(img.convert("L").resize((64, 64))).stddev[0]
    return desvio > 6


def carregar_imagem(url):
    if not url:
        return None
    if url in _CACHE_IMG:
        return _CACHE_IMG[url]
    img = None
    try:
        if url.startswith("file://"):
            img = _para_rgb(Image.open(url[7:]))
        else:
            for tentativa in range(2):
                try:
                    r = requests.get(url, timeout=30, headers=_UA)
                    r.raise_for_status()
                    img = _para_rgb(Image.open(io.BytesIO(r.content)))
                    break
                except Exception:
                    if tentativa == 0:
                        import time
                        time.sleep(2)
        if img is not None and not _imagem_util(img):
            img = None
    except Exception:
        img = None
    _CACHE_IMG[url] = img
    return img


def tem_imagem(oferta):
    """True se a foto do produto baixa e é utilizável. Oferta sem foto não é publicada."""
    return carregar_imagem(oferta.get("imagem_url")) is not None


def _cartao_produto(img, tam):
    """Imagem do produto dentro de um cartão branco com cantos arredondados."""
    cartao = Image.new("RGB", (tam, tam), (255, 255, 255))
    if img:
        produto = ImageOps.contain(img, (tam - 60, tam - 60), Image.LANCZOS)
        cartao.paste(produto, ((tam - produto.width) // 2, (tam - produto.height) // 2))
    else:
        d = ImageDraw.Draw(cartao)
        d.text((tam // 2, tam // 2), config.MARCA, font=fonte(64), fill=COR_CINZA, anchor="mm")
    mascara = Image.new("L", (tam, tam), 0)
    ImageDraw.Draw(mascara).rounded_rectangle((0, 0, tam - 1, tam - 1), radius=40, fill=255)
    return cartao, mascara


def _selo_desconto(d, cx, cy, pct):
    r = 105
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=COR_AMARELO, outline=COR_FUNDO, width=8)
    d.text((cx, cy - 14), f"-{pct:.0f}%", font=fonte(54, peso=900), fill=COR_ROXO_ESCURO, anchor="mm")
    d.text((cx, cy + 42), "OFF", font=fonte(32), fill=COR_ROXO_ESCURO, anchor="mm")


def _desenhar(oferta, largura, altura, story, chamada):
    img = Image.new("RGB", (largura, altura), COR_FUNDO)
    d = ImageDraw.Draw(img)
    margem = 70

    # Topo: marca e loja
    topo = 110 if story else 60
    _logo(img, margem, topo, 64)
    loja = NOME_LOJA.get(oferta.get("loja"), (oferta.get("loja") or "OFERTA").upper())
    lw = d.textlength(loja, font=fonte(30)) + 44
    d.rounded_rectangle((largura - margem - lw, topo - 30, largura - margem, topo + 30), radius=30,
                        outline=COR_TEXTO, width=3)
    d.text((largura - margem - lw / 2, topo), loja, font=fonte(30), fill=COR_TEXTO, anchor="mm")

    # Produto
    tam = 900 if story else 700
    y_prod = topo + (110 if story else 70)
    x_prod = (largura - tam) // 2
    cartao, mascara = _cartao_produto(carregar_imagem(oferta.get("imagem_url")), tam)
    img.paste(cartao, (x_prod, y_prod), mascara)

    desconto = oferta.get("desconto_pct") or 0
    if desconto >= 5:
        _selo_desconto(d, x_prod + tam - 70, y_prod + 75, desconto)
    if oferta.get("desconto_real"):
        txt = "MENOR PREÇO DO MÊS"
        f = fonte(28)
        w = d.textlength(txt, font=f) + 40
        d.rounded_rectangle((x_prod + 24, y_prod + tam - 74, x_prod + 24 + w, y_prod + tam - 24), radius=25,
                            fill=COR_FUNDO)
        d.text((x_prod + 24 + w / 2, y_prod + tam - 49), txt, font=f, fill=COR_DESTAQUE, anchor="mm")

    # Nome
    y = y_prod + tam + 50
    f_nome = fonte(46 if story else 38, negrito=False)
    for linha in quebrar(d, oferta["nome"], f_nome, largura - 2 * margem, 3 if story else 2):
        d.text((margem, y), linha, font=f_nome, fill=COR_TEXTO)
        y += 60 if story else 48

    # Preços
    y += 20
    if oferta.get("preco_antigo"):
        f_ant = fonte(40 if story else 36, negrito=False)
        d.text((margem, y), "De ", font=f_ant, fill=COR_CINZA)
        x0 = margem + d.textlength("De ", font=f_ant)
        valor = reais(float(oferta["preco_antigo"]))
        d.text((x0, y), valor, font=f_ant, fill=COR_CINZA)
        meio = y + (25 if story else 22)
        d.line((x0 - 4, meio, x0 + d.textlength(valor, font=f_ant) + 4, meio), fill=COR_CINZA, width=3)
        y += 58 if story else 52
    d.text((margem, y), "por", font=fonte(36, negrito=False), fill=COR_TEXTO)
    d.text((margem + 80, y - 18), reais(float(oferta["preco"])), font=fonte(110 if story else 92, peso=900),
           fill=COR_AMARELO)
    y += 110

    # Rodapé
    f_cham = fonte(40 if story else 34)
    rodape_y = altura - (250 if story else 160)
    d.rounded_rectangle((margem, rodape_y, largura - margem, rodape_y + 90), radius=45, fill=COR_DESTAQUE)
    d.text((largura / 2, rodape_y + 45), chamada, font=f_cham, fill=COR_ROXO_ESCURO, anchor="mm")
    d.text((largura / 2, rodape_y + 130), f"{config.ARROBA} • #publi • preço sujeito a alteração",
           font=fonte(26, negrito=False), fill=COR_CINZA, anchor="mm")
    return img


def para_jpeg(img):
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def arte_post(oferta, chamada="LINK NA LEGENDA"):
    return para_jpeg(_desenhar(oferta, 1080, 1350, False, chamada))


def arte_story(oferta, chamada="LINK NO GRUPO • VEJA A BIO"):
    return para_jpeg(_desenhar(oferta, 1080, 1920, True, chamada))
