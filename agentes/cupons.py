"""Agente de cupons e campanhas (Lomadee) das lojas de tecnologia: TeraByte, Shopinfo e PCYES.

A Lomadee entrega cada campanha já com o link de afiliado (lmdee.link) e, nos cupons, o código.
O agente guarda a lista por 3 horas e publica no canal no máximo 1 novidade por ciclo,
cupons primeiro. Nunca repete uma campanha já publicada.
"""
import datetime as dt
import html
import json
import re
import time

import requests

from . import config

TERABYTE = "7ca3d59d-fd91-4759-82f4-cc4f4ce65d42"
HORAS_CACHE = 3


def lojas(db):
    """{org_id: nome}: TeraByte + as lojas de tecnologia do caçador Lomadee."""
    saida = {TERABYTE: "TeraByte"}
    salvo = json.loads(db.get_estado("lomadee_lojas") or "{}")
    for org, info in (salvo.get("lojas") or {}).items():
        saida[org] = info.get("nome") or "Loja"
    return saida


def _link(campanha):
    for canal in campanha.get("channels") or []:
        if canal.get("shortUrls"):
            return canal["shortUrls"][0]
    return None


def buscar(api, orgs, log=print):
    itens = []
    for org, nome in orgs.items():
        for pagina in range(1, 4):
            try:
                c = api._get("/affiliate/campaigns", {"organizationIds": org, "status": "onTime",
                                                      "limit": 20, "page": pagina})
            except Exception as e:
                log(f"  ! campanhas {nome}: {str(e)[:80]}")
                break
            dados = c.get("data") or []
            for x in dados:
                link = _link(x)
                if not link or x.get("status") != "onTime":
                    continue
                # produto avulso sem preço não chama atenção: só cupons e campanhas com desconto declarado
                if x.get("type") == "Offer" and not re.search(r"\d+\s*%|off|desconto|cupom|frete gr|black|liquida|promo",
                                                              x.get("name") or "", re.I):
                    continue
                itens.append({"id": x["id"], "loja": nome, "nome": (x.get("name") or "").strip(),
                              "codigo": x.get("code"), "cupom": x.get("type") != "Offer",
                              "fim": (x.get("period") or {}).get("endAt"), "link": link,
                              "banner": ((x.get("mediaKit") or {}).get("banners") or [None])[0],
                              "criado": x.get("createdAt") or ""})
            if len(dados) < 20:
                break
            time.sleep(1)
    log(f"Cupons/campanhas: {len(itens)} ativos ({sum(i['cupom'] for i in itens)} cupons)")
    return itens


def _data_fim(iso):
    try:
        fim = dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(dt.timezone(dt.timedelta(hours=-3)))
        return fim.strftime("%d/%m às %Hh") if fim.year < 2100 else None
    except Exception:
        return None


def mensagem(item):
    nome, loja = html.escape(item["nome"]), html.escape(item["loja"].upper())
    fim = _data_fim(item.get("fim") or "")
    linhas = []
    if item["cupom"] and item.get("codigo"):
        linhas += [f"🎟️ <b>CUPOM {loja}</b>", nome, "", f"Código: <code>{html.escape(item['codigo'])}</code> (toque para copiar)"]
    else:
        linhas += [f"🔥 <b>{loja}</b>: {nome}"]
    if fim:
        linhas.append(f"⏰ Válido até {fim}")
    linhas += ["", f"👉 {item['link']}"]
    return "\n".join(linhas)


def publicar(db, tg, api, limite=1, log=print):
    """Publica até `limite` cupons/campanhas novos no canal."""
    cache = json.loads(db.get_estado("lomadee_campanhas") or "{}")
    if not cache or time.time() - cache.get("t", 0) > HORAS_CACHE * 3600:
        cache = {"t": time.time(), "itens": buscar(api, lojas(db), log)}
        db.set_estado("lomadee_campanhas", json.dumps(cache))
    feitos = json.loads(db.get_estado("campanhas_publicadas") or "[]")
    novos = [i for i in cache["itens"] if i["id"] not in feitos]
    novos.sort(key=lambda i: i["criado"], reverse=True)  # mais recentes primeiro...
    novos.sort(key=lambda i: not (i["cupom"] and i.get("codigo")))  # ...e cupons na frente
    enviados = 0
    for item in novos[:limite]:
        texto = mensagem(item)
        try:
            foto = None
            if item.get("banner"):
                r = requests.get(item["banner"], timeout=30)
                if r.ok and r.headers.get("content-type", "").startswith("image"):
                    foto = r.content
            if foto:
                tg.foto(config.TELEGRAM_CANAL, foto, texto)
            else:
                tg.texto(config.TELEGRAM_CANAL, texto, preview=True)
            enviados += 1
        except Exception as e:
            log(f"  ! cupom {item['loja']}: {str(e)[:100]}")
        feitos.append(item["id"])
    db.set_estado("campanhas_publicadas", json.dumps(feitos[-500:]))
    log(f"Cupons/campanhas: {enviados} publicados, {max(len(novos) - limite, 0)} na fila")
    return enviados
