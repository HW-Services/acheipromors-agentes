"""Converte links comuns das lojas em links de afiliado, sem precisar do painel."""
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import requests

from . import config

RE_ASIN = re.compile(r"/(?:dp|gp/product|gp/aw/d|exec/obidos/ASIN|d)/([A-Z0-9]{10})(?:[/?]|$)", re.I)


def _resolver(link):
    """Segue links curtos (amzn.to, a.co) até a página do produto."""
    try:
        r = requests.get(link, allow_redirects=True, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
        return r.url
    except requests.RequestException:
        return link


def afiliar_amazon(link):
    """Qualquer link da Amazon vira https://www.amazon.com.br/dp/<ASIN>?tag=<seu código>."""
    if not config.AMAZON_TAG:
        return link
    alvo = link
    # links de compartilhar (amzn.to, a.co, link.amazon, amzlinks...) levam até a página do produto
    if not re.search(r"//(www\.)?amazon\.com\.br/", link, re.I):
        alvo = _resolver(link)
    m = RE_ASIN.search(alvo)
    if m:
        return f"https://www.amazon.com.br/dp/{m.group(1).upper()}?tag={config.AMAZON_TAG}"
    if "amazon." in alvo.lower():  # página da Amazon sem código de produto: só acrescenta o tag
        partes = urlsplit(alvo)
        q = dict(parse_qsl(partes.query))
        q["tag"] = config.AMAZON_TAG
        return urlunsplit((partes.scheme or "https", partes.netloc, partes.path, urlencode(q), ""))
    return link


def afiliar(link, loja):
    if loja == "amazon":
        return afiliar_amazon(link)
    return link
