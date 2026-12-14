"""Leitor de página: abre o link do produto e tenta pegar foto, nome e preço sozinho.
Funciona bem no Mercado Livre e na maioria das lojas; a Amazon às vezes bloqueia robôs,
e aí o agente usa só o que você escreveu."""
import html
import json
import re

import requests

CABECALHOS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/131.0 Safari/537.36",
    "Accept-Language": "pt-BR,pt;q=0.9",
    "Accept": "text/html,application/xhtml+xml",
}


def _meta(pagina, *nomes):
    for nome in nomes:
        for padrao in (
            rf'<meta[^>]+(?:property|name|itemprop)=["\']{re.escape(nome)}["\'][^>]+content=["\']([^"\']+)["\']',
            rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name|itemprop)=["\']{re.escape(nome)}["\']',
        ):
            m = re.search(padrao, pagina, re.IGNORECASE)
            if m:
                return html.unescape(m.group(1)).strip()
    return None


def _num(txt):
    if txt is None:
        return None
    txt = str(txt).strip()
    if "," in txt and "." in txt:
        txt = txt.replace(".", "").replace(",", ".")
    elif "," in txt:
        txt = txt.replace(",", ".")
    try:
        v = float(txt)
        return v if v > 0 else None
    except ValueError:
        return None


def _preco_jsonld(pagina):
    for bloco in re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', pagina, re.S | re.I):
        try:
            dados = json.loads(bloco.strip())
        except ValueError:
            continue
        itens = dados if isinstance(dados, list) else [dados]
        for item in itens:
            if not isinstance(item, dict):
                continue
            ofertas = item.get("offers")
            if isinstance(ofertas, list) and ofertas:
                ofertas = ofertas[0]
            if isinstance(ofertas, dict):
                preco = _num(ofertas.get("price") or ofertas.get("lowPrice"))
                if preco:
                    return preco
    return None


def _limpar_nome(nome):
    if not nome:
        return None
    nome = re.sub(r"\s*[|\-–]\s*(Mercado Livre|Amazon\.com\.br|Amazon|Shopee Brasil|Magalu).*$", "", nome, flags=re.I)
    nome = re.sub(r"^Amazon\.com\.br\s*:\s*", "", nome, flags=re.I)
    return nome.strip()[:140] or None


def ler(link, timeout=20):
    """Devolve {'imagem_url', 'nome', 'preco', 'url_final'} com o que conseguir achar (campos podem vir None)."""
    vazio = {"imagem_url": None, "nome": None, "preco": None, "url_final": link}
    try:
        r = requests.get(link, headers=CABECALHOS, timeout=timeout, allow_redirects=True)
        if r.status_code >= 400:
            return vazio
        pagina = r.text
    except requests.RequestException:
        return vazio

    imagem = _meta(pagina, "og:image", "og:image:secure_url", "twitter:image")
    if not imagem:  # Amazon
        m = re.search(r'id=["\']landingImage["\'][^>]+data-old-hires=["\']([^"\']+)', pagina) or \
            re.search(r'"hiRes":"(https:[^"]+)"', pagina)
        imagem = m.group(1) if m else None

    nome = _limpar_nome(_meta(pagina, "og:title", "twitter:title"))
    if not nome:
        m = re.search(r'id=["\']productTitle["\'][^>]*>\s*([^<]+)', pagina)
        nome = _limpar_nome(html.unescape(m.group(1))) if m else None

    preco = _num(_meta(pagina, "product:price:amount", "price", "og:price:amount")) or _preco_jsonld(pagina)
    if not preco:  # Amazon
        m = re.search(r'class=["\']a-offscreen["\']>\s*R\$\s*([\d.,]+)', pagina)
        preco = _num(m.group(1)) if m else None

    return {"imagem_url": imagem, "nome": nome, "preco": preco, "url_final": r.url}
