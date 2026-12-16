"""Agente caçador da Amazon, pelo caminho oficial: a Creators API (Associados Amazon).

Regras da Amazon seguidas aqui:
- só busca pela API oficial (nada de robô lendo o site);
- usa o link que a API devolve (detailPageURL) sem mexer nos parâmetros;
- guarda preço por pouco tempo e as legendas mostram a hora em que o preço foi consultado;
- toda publicação traz o aviso de Associado da Amazon (ver publicadores.py).

A API só é liberada para quem teve pelo menos 10 vendas qualificadas nos últimos 30 dias.
Quando liberar: Associados › Ferramentas › Creators API › criar credenciais, e cadastre no GitHub
os secrets AMAZON_CLIENT_ID e AMAZON_CLIENT_SECRET. O caçador liga sozinho.
"""
import time

import requests

from . import config

TOKEN_URL = "https://api.amazon.com/auth/o2/token"  # região NA (EUA, CA, MX e Brasil)
API_URL = "https://creatorsapi.amazon/catalog/v1"
MARKETPLACE = "www.amazon.com.br"
RECURSOS = ["itemInfo.title", "images.primary.large", "offersV2.listings.price"]


class AmazonAPI:
    def __init__(self, client_id=None, secret=None, tag=None):
        self.client_id = client_id or config.env("AMAZON_CLIENT_ID")
        self.secret = secret or config.env("AMAZON_CLIENT_SECRET")
        self.tag = tag or config.AMAZON_TAG
        if not (self.client_id and self.secret):
            raise RuntimeError("Faltam AMAZON_CLIENT_ID / AMAZON_CLIENT_SECRET (liberados após 10 vendas em 30 dias)")
        self._token, self._expira = None, 0

    def _token_valido(self):
        if self._token and time.time() < self._expira - 60:
            return self._token
        r = requests.post(TOKEN_URL, json={
            "grant_type": "client_credentials", "client_id": self.client_id,
            "client_secret": self.secret, "scope": "creatorsapi::default"}, timeout=30)
        r.raise_for_status()
        dados = r.json()
        self._token, self._expira = dados["access_token"], time.time() + int(dados.get("expires_in", 3600))
        return self._token

    def buscar(self, palavra, desconto_minimo=20, quantidade=10):
        r = requests.post(f"{API_URL}/searchItems", headers={
            "Authorization": f"Bearer {self._token_valido()}", "Content-Type": "application/json",
            "x-marketplace": MARKETPLACE,
        }, json={
            "keywords": palavra, "marketplace": MARKETPLACE, "partnerTag": self.tag,
            "itemCount": quantidade, "minSavingPercent": desconto_minimo, "condition": "New",
            "availability": "Available", "resources": RECURSOS,
        }, timeout=30)
        if r.status_code >= 400:
            raise RuntimeError(f"Amazon API {r.status_code}: {r.text[:200]}")
        return ((r.json().get("searchResult") or {}).get("items")) or []


def _caminho(d, *chaves):
    for c in chaves:
        if isinstance(d, list):
            d = d[0] if d else None
        if not isinstance(d, dict):
            return None
        d = d.get(c)
    return d


def normalizar(item, palavra=None):
    preco_obj = _caminho(item, "offersV2", "listings", "price") or {}
    preco = _caminho(preco_obj, "money", "amount")
    antigo = _caminho(preco_obj, "savingBasis", "money", "amount")
    desconto = _caminho(preco_obj, "savings", "percentage")
    return {
        "id": f"amazon:{item.get('asin')}",
        "loja": "amazon",
        "nome": (_caminho(item, "itemInfo", "title", "displayValue") or "").strip(),
        "preco": float(preco) if preco else None,
        "preco_antigo": float(antigo) if antigo else None,
        "desconto_pct": float(desconto) if desconto else 0,
        "comissao_pct": None,
        "vendas": None,
        "avaliacao": None,
        "imagem_url": _caminho(item, "images", "primary", "large", "url"),
        "link_afiliado": item.get("detailPageURL"),  # link oficial com o seu tag; não editar
        "categoria": palavra,
        "origem": "api",
    }


def cacar(db, api, nichos=None, pausa=1.2, log=print):
    ofertas, falhas = {}, 0
    lista = nichos or config.nichos()
    for i, palavra in enumerate(lista):
        if i:
            time.sleep(pausa)  # a API aceita cerca de 1 consulta por segundo
        try:
            for item in api.buscar(palavra):
                o = normalizar(item, palavra)
                if o["preco"] and o["link_afiliado"] and o["nome"]:
                    ofertas[o["id"]] = dict(o, status="nova")
        except Exception as e:
            falhas += 1
            log(f"  ! Amazon, nicho '{palavra}' falhou: {str(e)[:120]}")
    lista_ofertas = list(ofertas.values())
    novas = db.salvar_ofertas(lista_ofertas)
    recentes = db.historicos(list(ofertas), dias=1)
    db.registrar_precos([(o["id"], o["preco"]) for o in lista_ofertas
                         if not recentes.get(o["id"]) or abs(recentes[o["id"]][-1][1] - o["preco"]) > 0.009])
    log(f"Caçador Amazon: {len(lista_ofertas)} ofertas lidas, {novas} novas, {len(lista) - falhas}/{len(lista)} nichos ok")
    return len(lista_ofertas)
