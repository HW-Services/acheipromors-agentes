"""Agente caçador: busca ofertas na Shopee pela Open API de Afiliados (já devolve o link com a sua comissão)."""
import hashlib
import json
import time

import requests

from . import config

QUERY_OFERTAS = """
query Ofertas($keyword: String, $sortType: Int, $page: Int, $limit: Int) {
  productOfferV2(keyword: $keyword, sortType: $sortType, page: $page, limit: $limit) {
    nodes {
      itemId
      productName
      price
      priceMin
      priceMax
      priceDiscountRate
      commissionRate
      sales
      ratingStar
      imageUrl
      offerLink
      productLink
      shopName
    }
    pageInfo { page limit hasNextPage }
  }
}
"""

# Os números vão direto na consulta: a Shopee recusa ("wrong type") quando eles vêm como variáveis
QUERY_CONVERSOES = """
{
  conversionReport(purchaseTimeStart: %d, purchaseTimeEnd: %d, limit: 500%s) {
    nodes { conversionId purchaseTime totalCommission }
    pageInfo { hasNextPage scrollId }
  }
}
"""

# sortType da Shopee: 1 relevância, 2 mais vendidos, 3 maior preço, 4 menor preço, 5 maior comissão
MAIS_VENDIDOS = 2


class ShopeeAPI:
    def __init__(self, app_id=None, secret=None, endpoint=None):
        self.app_id = app_id or config.SHOPEE_APP_ID
        self.secret = secret or config.SHOPEE_SECRET
        self.endpoint = endpoint or config.SHOPEE_ENDPOINT
        if not (self.app_id and self.secret):
            raise RuntimeError("Faltam SHOPEE_APP_ID / SHOPEE_SECRET (Painel de Afiliados > Open API)")

    def _assinar(self, payload):
        ts = int(time.time())
        assinatura = hashlib.sha256(f"{self.app_id}{ts}{payload}{self.secret}".encode()).hexdigest()
        return {
            "Content-Type": "application/json",
            "Authorization": f"SHA256 Credential={self.app_id}, Timestamp={ts}, Signature={assinatura}",
        }

    def consultar(self, query, variaveis):
        payload = json.dumps({"query": query, "variables": variaveis}, separators=(",", ":"))
        r = requests.post(self.endpoint, data=payload, headers=self._assinar(payload), timeout=30)
        r.raise_for_status()
        dados = r.json()
        if dados.get("errors"):
            raise RuntimeError(f"Shopee API: {dados['errors']}")
        return dados["data"]

    def buscar(self, palavra, pagina=1, limite=20, ordem=MAIS_VENDIDOS):
        dados = self.consultar(QUERY_OFERTAS, {"keyword": palavra, "sortType": ordem, "page": pagina, "limit": limite})
        return dados["productOfferV2"]["nodes"] or []

    def item(self, item_id):
        """Consulta um produto pelo ID (preço atual, faixa de preço e desconto). None se não existir mais."""
        q = ("{ productOfferV2(itemId: %d, limit: 1) { nodes { itemId productName price priceMin priceMax "
             "priceDiscountRate imageUrl offerLink productLink } } }") % int(item_id)
        nodes = self.consultar(q, {})["productOfferV2"]["nodes"] or []
        return nodes[0] if nodes else None

    def comissoes(self, inicio_ts, fim_ts):
        """Soma a comissão estimada das compras entre dois horários (timestamps Unix)."""
        total, pedidos, scroll = 0.0, 0, None
        for _ in range(20):
            extra = f', scrollId: "{scroll}"' if scroll else ""
            dados = self.consultar(QUERY_CONVERSOES % (int(inicio_ts), int(fim_ts), extra), {})
            rel = dados["conversionReport"]
            for n in rel["nodes"] or []:
                total += float(n.get("totalCommission") or 0)
                pedidos += 1
            if not rel["pageInfo"].get("hasNextPage"):
                break
            scroll = rel["pageInfo"].get("scrollId")
        return total, pedidos


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def preco_unico(no):
    """True se o produto tem um preço só (sem variações com valores diferentes).
    Produto com faixa de preço (ex.: R$ 10 a R$ 39,80) mostra outro valor a quem abre o link: não publicamos."""
    pmin, pmax = _num(no.get("priceMin")), _num(no.get("priceMax"))
    return bool(pmin) and (not pmax or abs(pmax - pmin) < 0.01)


def normalizar(no, palavra=None):
    """Converte um item da Shopee no formato padrão de oferta."""
    preco = _num(no.get("priceMin")) or _num(no.get("price"))
    desconto = _num(no.get("priceDiscountRate")) or 0
    preco_antigo = round(preco / (1 - desconto / 100), 2) if preco and 0 < desconto < 95 else None
    comissao = _num(no.get("commissionRate"))
    if comissao is not None and comissao < 1:  # a API devolve fração (0.08 = 8%)
        comissao *= 100
    return {
        "id": f"shopee:{no['itemId']}",
        "loja": "shopee",
        "nome": (no.get("productName") or "").strip(),
        "preco": preco,
        "preco_antigo": preco_antigo,
        "desconto_pct": desconto,
        "comissao_pct": comissao,
        "vendas": int(_num(no.get("sales")) or 0),
        "avaliacao": _num(no.get("ratingStar")),
        "imagem_url": no.get("imageUrl"),
        "link_afiliado": no.get("offerLink") or no.get("productLink"),
        "categoria": palavra,
        "origem": "api",
    }


def _buscar_com_paciencia(api, palavra, por_nicho, tentativas=3):
    """A Shopee devolve "System Error" quando as buscas vêm rápido demais: espera e tenta de novo."""
    for n in range(tentativas):
        try:
            return api.buscar(palavra, limite=por_nicho)
        except Exception:
            if n == tentativas - 1:
                raise
            time.sleep(4 * (n + 1))


def cacar(db, api, nichos=None, por_nicho=20, pausa=1.5, log=print):
    """Roda a busca em todos os nichos e salva tudo de uma vez (ofertas + histórico de preços)."""
    ofertas, erros, variacoes = {}, [], 0
    lista = nichos or config.nichos()
    for i, palavra in enumerate(lista):
        if i:
            time.sleep(pausa)
        try:
            itens = _buscar_com_paciencia(api, palavra, por_nicho)
        except Exception as e:  # um nicho com erro não derruba o resto
            erros.append(palavra)
            log(f"  ! nicho '{palavra}' falhou: {str(e)[:120]}")
            continue
        for no in itens:
            if not preco_unico(no):
                variacoes += 1
                continue
            oferta = normalizar(no, palavra)
            if oferta["preco"] and oferta["link_afiliado"]:
                ofertas[oferta["id"]] = dict(oferta, status="nova")
    lista_ofertas = list(ofertas.values())
    novas = db.salvar_ofertas(lista_ofertas)
    # guarda no máximo 1 preço por dia (ou quando o preço muda), para o histórico não inchar
    recentes = db.historicos(list(ofertas), dias=1)
    db.registrar_precos([(o["id"], o["preco"]) for o in lista_ofertas
                         if not recentes.get(o["id"]) or abs(recentes[o["id"]][-1][1] - o["preco"]) > 0.009])
    log(f"  Shopee: {variacoes} produtos com preço variável ignorados (o link mostraria outro valor)")
    log(f"Caçador Shopee: {len(lista_ofertas)} ofertas lidas, {novas} novas, "
        f"{len(lista) - len(erros)}/{len(lista)} nichos ok")
    return len(lista_ofertas)
