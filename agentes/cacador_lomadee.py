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

    def produtos(self, busca, org_ids, limite=50):
        return self._get("/affiliate/products", {
            "search": busca, "organizationIds": ",".join(org_ids), "isAvailable": "true",
            "limit": limite, "page": 1,
        }).get("data") or []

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
    """Lojas da Lomadee que o caçador usa (secret/variável LOMADEE_LOJAS, separadas por vírgula)."""
    return [x.strip() for x in config.env("LOMADEE_LOJAS", "TeraByte").split(",") if x.strip()]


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


def _melhor_opcao(prod):
    """Pega a opção disponível com menor preço (os preços vêm em centavos)."""
    melhor = None
    for op in prod.get("options") or []:
        if op.get("available") is False:
            continue
        for p in op.get("pricing") or []:
            preco, lista = p.get("price"), p.get("listPrice")
            if preco and (melhor is None or preco < melhor[0]):
                melhor = (preco, lista or preco, op)
    return melhor


def normalizar(prod, loja, palavra):
    melhor = _melhor_opcao(prod)
    if not melhor:
        return None
    preco, lista, op = melhor
    preco, lista = preco / 100, lista / 100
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
        "imagem_url": imagens[0].get("url") if imagens else None,
        "link_afiliado": prod.get("url"),  # trocado pelo link de afiliado logo abaixo
        "categoria": palavra,
        "origem": "api",
    }


def cacar(db, api, nichos=None, desconto_minimo=None, log=print):
    lojas = resolver_lojas(db, api, log)
    if not lojas:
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
            for prod in api.produtos(palavra, list(lojas)):
                vistos += 1
                loja = lojas.get(prod.get("organizationId"))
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

    log(f"  Lomadee: {vistos} produtos vistos, {com_desc} com algum desconto. Exemplos: {exemplos}")
    # link de afiliado só para quem tem desconto (o encurtador aceita 60 por minuto); reaproveita links já gerados
    prontas = []
    for o in ofertas.values():
        org = o.pop("_org")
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
