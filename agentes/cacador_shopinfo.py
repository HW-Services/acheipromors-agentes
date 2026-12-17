"""Agente caçador da Shopinfo (shopinfo.com.br).

A Shopinfo migrou para a Shopify e o catálogo dela na Lomadee ficou velho (preço errado, foto fora do ar,
link quebrado). Este agente lê o catálogo público da loja (products.json da Shopify: preço atual,
preço "de", foto e disponibilidade) e gera o link de afiliado na hora pelo encurtador da Lomadee,
já apontando para a página nova do produto.
"""
import time

import requests

from . import config

BASE = "https://shopinfo.com.br"
ORG_LOMADEE = "99d04b75-a41a-4c87-a016-543c7e3634f3"  # Shopinfo na Lomadee
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0 Safari/537.36", "Accept": "application/json"}
MAX_PAGINAS = 20          # 250 produtos por página
MAX_LINKS_NOVOS = 60      # links novos por caçada (o encurtador tem limite por minuto)


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def catalogo(log=print):
    produtos = []
    for pagina in range(1, MAX_PAGINAS + 1):
        r = None
        for tentativa in range(3):
            try:
                r = requests.get(f"{BASE}/products.json", params={"limit": 250, "page": pagina}, headers=UA, timeout=40)
                if r.status_code == 429:
                    time.sleep(10)
                    continue
                break
            except requests.RequestException:
                time.sleep(5)
        if r is None or not r.ok:
            log(f"  ! Shopinfo: página {pagina} falhou ({getattr(r, 'status_code', 'sem resposta')})")
            break
        lote = r.json().get("products") or []
        produtos += lote
        if len(lote) < 250:
            break
        time.sleep(1)
    return produtos


def normalizar(p):
    """Melhor variante disponível com preço 'de' maior que o atual."""
    melhor = None
    for v in p.get("variants") or []:
        if not v.get("available", True):
            continue
        preco, de = _f(v.get("price")), _f(v.get("compare_at_price"))
        if preco <= 0:
            continue
        if melhor is None or preco < melhor[0]:
            melhor = (preco, de)
    if not melhor:
        return None
    # variações com preços diferentes: a página abre em outro valor, então não publicamos
    precos = {round(_f(v.get("price")), 2) for v in p.get("variants") or [] if v.get("available", True)}
    if len(precos) > 1:
        return None
    preco, de = melhor
    imagens = p.get("images") or []
    foto = imagens[0].get("src") if imagens else None
    if foto and foto.startswith("//"):
        foto = "https:" + foto
    desconto = round((1 - preco / de) * 100, 1) if de > preco else 0
    return {
        "id": f"shopinfo:{p.get('id')}",
        "loja": "shopinfo",
        "nome": (p.get("title") or "").strip()[:140],
        "preco": round(preco, 2),
        "preco_antigo": round(de, 2) if de > preco else None,
        "desconto_pct": desconto,
        "comissao_pct": None,
        "vendas": None,
        "avaliacao": None,
        "imagem_url": foto,
        "link_afiliado": f"{BASE}/products/{p.get('handle')}",
        "categoria": (p.get("product_type") or "tecnologia")[:60],
        "origem": "api",
    }


def cacar(db, api, desconto_minimo=None, log=print):
    desconto_minimo = float(desconto_minimo if desconto_minimo is not None
                            else config.env("DESCONTO_MINIMO_TECH", 10))
    produtos = catalogo(log)
    ofertas = [o for o in (normalizar(p) for p in produtos)
               if o and o["imagem_url"] and o["desconto_pct"] >= desconto_minimo]
    ofertas.sort(key=lambda o: o["desconto_pct"], reverse=True)
    prontas, novos_links = [], 0
    for o in ofertas:
        existente = db.obter_oferta(o["id"])
        if existente and str(existente.get("link_afiliado", "")).startswith("https://lmdee.link/"):
            o["link_afiliado"] = existente["link_afiliado"]
        else:
            if novos_links >= MAX_LINKS_NOVOS:
                continue
            try:
                o["link_afiliado"] = api.link_afiliado(ORG_LOMADEE, o["link_afiliado"])
                novos_links += 1
                time.sleep(1.1)
            except Exception as e:
                log(f"  ! Shopinfo sem link de afiliado para '{o['nome'][:40]}': {str(e)[:100]}")
                continue
        prontas.append(dict(o, status="nova"))
    novas = db.salvar_ofertas(prontas)
    db.registrar_precos([(o["id"], o["preco"]) for o in prontas])
    exemplos = [f"{o['nome'][:35]} | R$ {o['preco']} (de {o['preco_antigo']}) {o['desconto_pct']}%" for o in prontas[:3]]
    log(f"Caçador Shopinfo: {len(produtos)} produtos no catálogo, {len(ofertas)} com desconto ≥ {desconto_minimo:g}%, "
        f"{len(prontas)} com link ({novos_links} links novos), {novas} novas. Exemplos: {exemplos}")
    return novas
