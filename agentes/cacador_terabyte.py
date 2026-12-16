"""Agente caçador da TeraByte (terabyteshop.com.br).

A TeraByte não manda catálogo para a Lomadee, então o agente lê a página pública de promoções da loja,
pega nome, preço "de/por" (Pix), imagem e link do produto, e transforma o link em link de afiliado
pelo encurtador da Lomadee (a sua afiliação à TeraByte já foi aprovada lá).
"""
import html
import json
import re
import time

import requests

from . import config

BASE = "https://www.terabyteshop.com.br"
PAGINAS = ["/promocoes"]
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0 Safari/537.36")


def _preco(txt):
    m = re.search(r"R\$\s*([\d\.]+,\d{2})", txt or "")
    return float(m.group(1).replace(".", "").replace(",", ".")) if m else None


def baixar(caminho):
    r = requests.get(BASE + caminho, headers={"User-Agent": UA, "Accept-Language": "pt-BR,pt;q=0.9",
                                              "Accept": "text/html,application/xhtml+xml"}, timeout=40)
    if r.status_code != 200 or "product-item" not in r.text:
        raise RuntimeError(f"TeraByte {caminho}: HTTP {r.status_code} ({len(r.text)} bytes, provável bloqueio)")
    return r.text


def extrair(pagina):
    """Lista de produtos da página (sem repetir)."""
    produtos, vistos = [], set()
    for bloco in pagina.split('<div class="product-item">')[1:]:
        link = re.search(r'href="(https://www\.terabyteshop\.com\.br/produto/(\d+)/[^"]+)"', bloco)
        nome = re.search(r'class="product-item__name"[^>]*title="([^"]+)"', bloco)
        img = re.search(r'<img[^>]+class="image-thumbnail"[^>]+src="([^"]+)"', bloco) or \
            re.search(r'<img[^>]+src="(https://img\.terabyteshop\.com\.br/produto/[^"]+)"', bloco)
        antigo = re.search(r'product-item__old-price.*?<span>(R\$[^<]+)</span>', bloco, re.S)
        novo = re.search(r'product-item__new-price.*?<span>(R\$[^<]+)</span>', bloco, re.S)
        if not (link and nome and novo) or link.group(2) in vistos:
            continue
        vistos.add(link.group(2))
        preco, preco_antigo = _preco(novo.group(1)), _preco(antigo.group(1) if antigo else None)
        produtos.append({
            "codigo": link.group(2), "url": link.group(1), "nome": html.unescape(nome.group(1)).strip(),
            "imagem": (img.group(1) if img else "").replace("/produto/p/", "/produto/g/"),
            "preco": preco, "preco_antigo": preco_antigo,
            "esgotado": "tbt_cart" not in bloco,
            "cupom": "attr_cupom" in bloco,
        })
    return produtos
