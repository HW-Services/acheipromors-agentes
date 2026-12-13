"""Agente designer: gera as artes do post (1080x1350) e do story (1080x1920) para cada oferta."""
import io

import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps

from . import config

FONTES = config.RAIZ / "assets" / "fonts"
COR_FUNDO = (22, 22, 29)
COR_DESTAQUE = (255, 90, 31)
COR_AMARELO = (255, 210, 63)
COR_TEXTO = (245, 245, 247)
COR_CINZA = (160, 160, 172)

NOME_LOJA = {"shopee": "SHOPEE", "mercadolivre": "MERCADO LIVRE", "amazon": "AMAZON", "magalu": "MAGALU",
             "aliexpress": "ALIEXPRESS", "americanas": "AMERICANAS"}


def fonte(tamanho, negrito=True):
    return ImageFont.truetype(str(FONTES / ("DejaVuSans-Bold.ttf" if negrito else "DejaVuSans.ttf")), tamanho)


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


def carregar_imagem(url):
    if not url:
        return None
    try:
        if url.startswith("file://"):
            return Image.open(url[7:]).convert("RGB")
        r = requests.get(url, timeout=30)
        r.raise_for_status()
        return Image.open(io.BytesIO(r.content)).convert("RGB")
    except Exception:
        return None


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
    d.text((cx, cy - 18), f"-{pct:.0f}%", font=fonte(62), fill=COR_FUNDO, anchor="mm")
    d.text((cx, cy + 40), "OFF", font=fonte(34), fill=COR_FUNDO, anchor="mm")


def _desenhar(oferta, largura, altura, story, chamada):
    img = Image.new("RGB", (largura, altura), COR_FUNDO)
    d = ImageDraw.Draw(img)
    margem = 70

    # Topo: marca e loja
    topo = 110 if story else 60
    d.text((margem, topo), config.MARCA, font=fonte(48), fill=COR_DESTAQUE, anchor="lm")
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
                            fill=COR_DESTAQUE)
        d.text((x_prod + 24 + w / 2, y_prod + tam - 49), txt, font=f, fill=(255, 255, 255), anchor="mm")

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
    d.text((margem + 80, y - 18), reais(float(oferta["preco"])), font=fonte(110 if story else 92), fill=COR_AMARELO)
    y += 110

    # Rodapé
    f_cham = fonte(40 if story else 34)
    rodape_y = altura - (250 if story else 160)
    d.rounded_rectangle((margem, rodape_y, largura - margem, rodape_y + 90), radius=45, fill=COR_DESTAQUE)
    d.text((largura / 2, rodape_y + 45), chamada, font=f_cham, fill=(255, 255, 255), anchor="mm")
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
