"""Agente caçador da Lomadee (TeraByte e outras lojas em que você estiver aprovado).

Como funciona (API oficial: docs.lomadee.com.br):
1. descobre o ID das lojas escolhidas (GET /affiliate/brands);
2. busca produtos por palavra-chave nessas lojas (GET /affiliate/products, 10 consultas por minuto);
3. calcula o desconto (preço "de" x preço atual);
4. só para os produtos com desconto, gera o link de afiliado no encurtador (POST /affiliate/shortener/url).
"""
import json
import time

import requests

from . import config

API = config.env("LOMADEE_API_URL", "https://api.lomadee.com.br")
PAUSA_PRODUTOS = 6.5  # o endpoint de produtos aceita 10 consultas por minuto


class LomadeeAPI:
    def __init__(self, token=None):
        self.token = token or config.env("LOMADEE_TOKEN")
        if not self.token:
            raise RuntimeError("Falta LOMADEE_TOKEN (Lomadee › seu nome › Credenciais de API)")
        self.h = {"x-api-key": self.token, "Accept": "application/json"}

    def _get(self, caminho, params):
        for tentativa in range(3):
            r = requests.get(f"{API}{caminho}", headers=self.h, params=params, timeout=40)
            if r.status_code == 429:
                time.sleep(int(r.headers.get("Retry-After", 10)) + 1)
                continue
            if r.status_code >= 400:
                raise RuntimeError(f"Lomadee {caminho} {r.status_code}: {r.text[:200]}")
            return r.json()
        raise RuntimeError(f"Lomadee {caminho}: limite de consultas")

    def marcas(self, busca):
        return self._get("/affiliate/brands", {"search": busca, "limit": 20}).get("data") or []

    def produtos(self, busca, org_ids=None, limite=100):
        params = {"search": busca, "isAvailable": "true", "limit": limite, "page": 1}
        if org_ids:
            params["organizationIds"] = ",".join(org_ids)
        return self._get("/affiliate/products", params).get("data") or []

    def marca(self, org_id):
        b = self._get(f"/affiliate/brands/{org_id}", {})
        return b.get("data", b) if isinstance(b, dict) else {}

    def link_afiliado(self, org_id, url):
        r = requests.post(f"{API}/affiliate/shortener/url", headers=dict(self.h, **{"Content-Type": "application/json"}),
                          data=json.dumps({"organizationId": org_id, "type": "Custom", "url": url}), timeout=40)
        if r.status_code == 429:
            time.sleep(int(r.headers.get("Retry-After", 10)) + 1)
            return self.link_afiliado(org_id, url)
        if r.status_code >= 400:
            raise RuntimeError(f"encurtador {r.status_code}: {r.text[:200]}")
        canais = r.json() if isinstance(r.json(), list) else (r.json().get("data") or [])
        avisos = []
        for canal in canais:
            if canal.get("shortUrls"):
                return canal["shortUrls"][0]
            if canal.get("message"):
                avisos.append(canal["message"])
        raise RuntimeError("sem link: " + ("; ".join(avisos) or "nenhum canal liberado"))


def lojas_escolhidas():
    """Lojas da Lomadee que o caçador usa (variável LOMADEE_LOJAS, separadas por vírgula).
    "*" (padrão) = todas as lojas com catálogo que liberam link para você."""
    return [x.strip() for x in config.env("LOMADEE_LOJAS", "PCYES").split(",") if x.strip()]


def info_loja(db, api, org_id, log=print):
    """Nome, comissão e se a loja libera link para você. Fica guardado no banco por 7 dias."""
    cache = json.loads(db.get_estado("lomadee_info_lojas") or "{}")
    item = cache.get(org_id)
    if item and time.time() - item.get("t", 0) < 7 * 86400:
        return item
    try:
        b = api.marca(org_id)
        bloqueio = "; ".join({c.get("message") for c in (b.get("channels") or []) if c.get("message")})
        item = {"nome": b.get("name") or "Loja", "slug": _slug(b.get("name")),
                "comissao": (b.get("commission") or {}).get("value"), "liberada": not bloqueio,
                "motivo": bloqueio, "t": time.time()}
    except Exception as e:
        item = {"nome": "?", "slug": "lomadee", "comissao": None, "liberada": False, "motivo": str(e)[:80],
                "t": time.time() - 6 * 86400}  # tenta de novo amanhã
    cache[org_id] = item
    db.set_estado("lomadee_info_lojas", json.dumps(cache))
    time.sleep(1.1)
    return item


def nichos_tech():
    arq = config.RAIZ / "nichos_tech.json"
    if arq.exists():
        return json.loads(arq.read_text(encoding="utf-8"))
    return ["placa de video", "ssd", "processador", "monitor"]


def _slug(nome):
    return "".join(c for c in (nome or "").lower() if c.isalnum()) or "lomadee"


def resolver_lojas(db, api, log=print):
    """{org_id: {"nome", "slug", "comissao"}}. Guarda no banco para não consultar sempre."""
    salvo = db.get_estado("lomadee_lojas")
    nomes = lojas_escolhidas()
    if salvo:
        dados = json.loads(salvo)
        if sorted(dados.get("pedidas", [])) == sorted(nomes) and dados.get("lojas"):
            return dados["lojas"]
    lojas = {}
    for nome in nomes:
        for m in api.marcas(nome):
            if _slug(nome) in _slug(m.get("name")) or _slug(m.get("name")) in _slug(nome):
                lojas[m["id"]] = {"nome": m.get("name"), "slug": _slug(m.get("name")),
                                  "comissao": (m.get("commission") or {}).get("value")}
                break
        else:
            log(f"  ! Lomadee: loja '{nome}' não encontrada")
    db.set_estado("lomadee_lojas", json.dumps({"pedidas": nomes, "lojas": lojas}))
    log(f"Lomadee: lojas {', '.join(v['nome'] for v in lojas.values()) or 'nenhuma'}")
    return lojas


def _num(v):
    try:
        return float(str(v).replace(",", "."))
    except (TypeError, ValueError):
        return None


# A documentação diz centavos, mas a API manda em reais (ex.: 1887.78 = R$ 1.887,78).
# LOMADEE_PRECO_CENTAVOS=1 volta a dividir por 100, caso a Lomadee mude.
DIVISOR = 100 if config.env("LOMADEE_PRECO_CENTAVOS") else 1


def _melhor_opcao(prod):
    """Pega a opção disponível com menor preço."""
    melhor = None
    for op in prod.get("options") or []:
        if op.get("available") is False:
            continue
        for p in op.get("pricing") or []:
            preco, lista = _num(p.get("price")), _num(p.get("listPrice"))
            if preco and preco > 0 and (melhor is None or preco < melhor[0]):
                melhor = (preco, lista or preco, op)
    return melhor


def normalizar(prod, loja, palavra):
    melhor = _melhor_opcao(prod)
    if not melhor:
        return None
    preco, lista, op = melhor
    preco, lista = preco / DIVISOR, lista / DIVISOR
    desconto = round((1 - preco / lista) * 100, 1) if lista > preco else 0
    imagens = prod.get("images") or op.get("images") or []
    return {
        "id": f"lomadee:{prod.get('id')}",
        "loja": loja["slug"],
        "nome": (prod.get("name") or "").strip()[:140],
        "preco": round(preco, 2),
        "preco_antigo": round(lista, 2) if lista > preco else None,
        "desconto_pct": desconto,
        "comissao_pct": loja.get("comissao"),
        "vendas": None,
        "avaliacao": None,
        "imagem_url": _imagem(imagens),
        "link_afiliado": prod.get("url"),  # trocado pelo link de afiliado logo abaixo
        "categoria": palavra,
        "origem": "api",
    }


def _imagem(imagens):
    """Primeira URL que é de fato uma imagem (algumas lojas mandam a página do produto no lugar)."""
    for im in imagens:
        u = (im.get("url") if isinstance(im, dict) else im) or ""
        caminho = u.lower().split("?")[0]
        if caminho.endswith((".jpg", ".jpeg", ".png", ".webp", ".gif")) or "/arquivos/ids/" in caminho \
                or "/images/" in caminho or "img" in caminho.split("/")[2]:
            return u
    return None


_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                     "Chrome/131.0 Safari/537.36", "Accept-Language": "pt-BR,pt;q=0.9"}


def reais_br(v):
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def preco_na_pagina(preco, texto):
    """True se o preço aparece escrito na página da loja (ex.: 'R$ 94,90' ou 'R$\xa04.654,91')."""
    import re
    return re.search(r"R\$(?:\s|&nbsp;|\xa0|&#160;)*" + re.escape(reais_br(preco)) + r"(?!\d)", texto or "") is not None


def dados_do_site(texto):
    """Preços e estoque que a própria loja (PCYES, Magento) põe na página: fonte de verdade.
    Devolve {"preco", "preco_antigo", "pix", "em_estoque"} ou None."""
    import re
    def achar(padrao):
        m = re.search(padrao, texto or "")
        return float(m.group(1)) if m else None
    cheio = achar(r'"regular_price":\{"currency":"BRL","value":([\d.]+)')
    final = achar(r'"final_price":\{"currency":"BRL","value":([\d.]+)')
    especial = achar(r'"special_price":([\d.]+)')
    estoque = re.search(r'"stock_status":"([A-Z_]+)"', texto or "")
    if not cheio:
        return None
    preco = min([p for p in (final, especial, cheio) if p])
    pix = None
    m = re.search(r'PIX</span> com<!-- --> <span[^>]*>(\d+)<!-- -->% de desconto', texto or "")
    if m:
        pix = round(preco * (1 - int(m.group(1)) / 100), 2)
    return {"preco": round(preco, 2), "preco_antigo": round(cheio, 2) if cheio > preco else None,
            "pix": pix, "em_estoque": bool(estoque) and estoque.group(1) == "IN_STOCK"}


def ler_pagina(url):
    """Abre a página do produto na loja: (preço cheio da página, foto, html). Fonte de verdade para conferir a Lomadee."""
    import html as _html
    import re
    try:
        r = requests.get(url, headers=_UA, timeout=30)
        if not r.ok:
                return None, None, ""
        t = r.text
    except requests.RequestException:
        return None, None, ""
    preco = None
    m = re.search(r'product:price:amount"[^>]*content="([\d.,]+)"', t) or \
        re.search(r'content="([\d.,]+)"[^>]*product:price:amount"', t) or \
        re.search(r'"price"\s*:\s*"?([\d]+(?:\.\d+)?)"?', t)
    if m:
        v = m.group(1)
        if "," in v:  # formato brasileiro 4.899,90
            v = v.replace(".", "").replace(",", ".")
        try:
            preco = float(v)
        except ValueError:
            preco = None
    m = re.search(r'<meta[^>]+(?:property|name)="og:image"[^>]+content="([^"]+)"', t) or \
        re.search(r'<meta[^>]+content="([^"]+)"[^>]+(?:property|name)="og:image"', t)
    foto = None
    if m:
        foto = _html.unescape(m.group(1))
        if foto.startswith("//"):
            foto = "https:" + foto
        elif foto.startswith("/"):
            foto = "/".join(url.split("/")[:3]) + foto
        if "placeholder" in foto.lower():
            foto = None
    return preco, foto, t


def cacar(db, api, nichos=None, desconto_minimo=None, log=print):
    escolhidas = lojas_escolhidas()
    todas = escolhidas == ["*"]
    lojas = {} if todas else resolver_lojas(db, api, log)
    if not todas and not lojas:
        log("Caçador Lomadee: nenhuma loja ativa (PCYES pausada até a conferência de preço)")
        return 0
    desconto_minimo = float(desconto_minimo if desconto_minimo is not None
                            else config.env("DESCONTO_MINIMO_TECH", 10))
    ofertas, falhas, vistos, com_desc = {}, 0, 0, 0
    exemplos = []
    lista = nichos or nichos_tech()
    for i, palavra in enumerate(lista):
        if i:
            time.sleep(PAUSA_PRODUTOS)
        try:
            for prod in api.produtos(palavra, None if todas else list(lojas)):
                vistos += 1
                org = prod.get("organizationId")
                if todas:
                    pre = normalizar(prod, {"slug": "lomadee"}, palavra)
                    if not pre or pre["desconto_pct"] < desconto_minimo:
                        continue  # só consulta a loja de quem tem desconto
                    loja = info_loja(db, api, org, log)
                    if not loja["liberada"]:
                        continue
                else:
                    loja = lojas.get(org)
                o = normalizar(prod, loja, palavra) if loja else None
                if o and o["desconto_pct"] > 0:
                    com_desc += 1
                if o and len(exemplos) < 3:
                    exemplos.append(f"{o['nome'][:40]} | R$ {o['preco']} (de {o['preco_antigo']}) {o['desconto_pct']}%")
                if o and o["nome"] and o["link_afiliado"] and o["desconto_pct"] >= desconto_minimo:
                    o["_org"] = prod.get("organizationId")
                    ofertas[o["id"]] = o
        except Exception as e:
            falhas += 1
            log(f"  ! Lomadee, nicho '{palavra}' falhou: {str(e)[:150]}")

    log(f"  Lomadee: {vistos} produtos vistos, {com_desc} com desconto em lojas liberadas. Exemplos: {exemplos}")
    # link de afiliado só para quem tem desconto (o encurtador aceita 60 por minuto); reaproveita links já gerados
    prontas = []
    for o in ofertas.values():
        org = o.pop("_org")
        # confere o preço na página da loja (o catálogo da Lomadee pode estar errado ou velho)
        preco_cheio, foto, pagina = ler_pagina(o["link_afiliado"])
        time.sleep(0.5)
        site = dados_do_site(pagina)
        if site:
            # o preço publicado é SEMPRE o do site da loja (a Lomadee só serve para achar o produto)
            if not site["em_estoque"]:
                log(f"  - esgotado no site, ignorada: {o['nome'][:45]}")
                continue
            o["preco"], o["preco_antigo"] = site["preco"], site["preco_antigo"]
            o["desconto_pct"] = round((1 - site["preco"] / site["preco_antigo"]) * 100, 1) if site["preco_antigo"] else 0
            if o["desconto_pct"] < desconto_minimo:
                log(f"  - no site o desconto é {o['desconto_pct']:.0f}%, ignorada: {o['nome'][:45]}")
                continue
        elif not preco_na_pagina(o["preco"], pagina):
            log(f"  - preço R$ {reais_br(o['preco'])} não aparece na página da loja, ignorada: {o['nome'][:45]}")
            continue
        o["imagem_url"] = o.get("imagem_url") or foto
        if not o["imagem_url"]:
            log(f"  - sem foto, ignorada: {o['nome'][:50]}")
            continue
        existente = db.obter_oferta(o["id"]) if hasattr(db, "obter_oferta") else None
        if existente and str(existente.get("link_afiliado", "")).startswith("https://lmdee.link/"):
            o["link_afiliado"] = existente["link_afiliado"]
        else:
            try:
                o["link_afiliado"] = api.link_afiliado(org, o["link_afiliado"])
                time.sleep(1.1)
            except Exception as e:
                log(f"  ! sem link de afiliado para '{o['nome'][:40]}': {str(e)[:120]}")
                continue
        prontas.append(dict(o, status="nova"))
    novas = db.salvar_ofertas(prontas)
    recentes = db.historicos([o["id"] for o in prontas], dias=1)
    db.registrar_precos([(o["id"], o["preco"]) for o in prontas
                         if not recentes.get(o["id"]) or abs(recentes[o["id"]][-1][1] - o["preco"]) > 0.009])
    log(f"Caçador Lomadee: {len(prontas)} ofertas com desconto e link, {novas} novas, "
        f"{len(lista) - falhas}/{len(lista)} buscas ok")
    return len(prontas)
