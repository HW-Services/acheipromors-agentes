"""Agentes publicadores: canal do Telegram, Instagram (feed + story) e fila do WhatsApp."""
import html
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests

from . import config, designer
from .designer import reais

EMOJI_LOJA = {"shopee": "🧡", "mercadolivre": "💛", "amazon": "📦", "magalu": "💙", "terabyte": "🖥️", "shopinfo": "🖥️", "pcyes": "🖥️"}


def hora_local():
    return datetime.now(ZoneInfo(config.FUSO))


def em_silencio(agora=None):
    h = (agora or hora_local()).hour
    ini, fim = config.HORA_SILENCIO_INICIO, config.HORA_SILENCIO_FIM
    return h >= ini or h < fim if ini > fim else ini <= h < fim


def inicio_do_dia():
    return hora_local().replace(hour=0, minute=0, second=0, microsecond=0)


AVISO_AMAZON = "Como Associado da Amazon, ganhamos com compras qualificadas."
VALIDADE_PRECO_AMAZON_MIN = 60  # a Amazon pede preço recente: oferta da Amazon com preço mais velho que isso não é publicada


def _quando(o):
    try:
        return datetime.fromisoformat(str(o.get("atualizado_em"))).astimezone(ZoneInfo(config.FUSO))
    except (TypeError, ValueError):
        return hora_local()


def _visto(o):
    v = o.get("preco_visto_em") or o.get("atualizado_em")
    if not v:
        return hora_local()  # simulação: oferta recém-criada
    return datetime.fromisoformat(str(v)).astimezone(ZoneInfo(config.FUSO))


def preco_fresco(o):
    """Preço conferido há pouco: Amazon 60 min (regra deles); demais lojas, a janela sem fila (3h)."""
    idade = hora_local() - _visto(o)
    if str(o.get("id", "")).startswith("manual:") and o.get("loja") != "amazon":
        return True
    if o.get("loja") == "amazon":
        return idade <= timedelta(minutes=VALIDADE_PRECO_AMAZON_MIN)
    return idade <= timedelta(hours=config.JANELA_PRECO_HORAS)


def rodape_loja(o):
    if o.get("loja") == "amazon":
        return f"Preço consultado em {_visto(o):%d/%m às %H:%M}. {AVISO_AMAZON}"
    return ""


def _grupo(o):
    """Shopee, Amazon, tecnologia (Lomadee) e manuais se revezam no canal."""
    oid = str(o.get("id", ""))
    if oid.startswith(("lomadee:", "shopinfo:")):
        return o.get("loja") or "tecnologia"
    if oid.startswith("manual:"):
        return "manual"
    return o.get("loja") or "outra"


def intercalar(ofertas):
    """Ordena por score, mas alternando as origens (Shopee, Amazon, tecnologia...) para o canal não ficar só de uma."""
    por_loja = {}
    for o in sorted(ofertas, key=lambda o: o.get("score") or 0, reverse=True):
        por_loja.setdefault(_grupo(o), []).append(o)
    saida, filas = [], list(por_loja.values())
    while any(filas):
        for fila in filas:
            if fila:
                saida.append(fila.pop(0))
    return saida


# ---------- textos ----------
def legenda_telegram(o):
    e = EMOJI_LOJA.get(o.get("loja"), "🔥")
    linhas = [f"{e} <b>{html.escape(o['nome'])}</b>", ""]
    if o.get("preco_antigo"):
        linhas.append(f"❌ <s>{reais(float(o['preco_antigo']))}</s>")
    linhas.append(f"✅ <b>{reais(float(o['preco']))}</b>" + (f"  (-{o['desconto_pct']:.0f}%)" if o.get("desconto_pct") else ""))
    if o.get("desconto_real"):
        linhas.append("📉 Menor preço dos últimos 30 dias")
    linhas += ["", f"🛒 {o['link_afiliado']}", "", "<i>#publi · link de afiliado · preço pode mudar a qualquer momento</i>"]
    if rodape_loja(o):
        linhas.append(f"<i>{html.escape(rodape_loja(o))}</i>")
    return "\n".join(linhas)


def legenda_whatsapp(o):
    e = EMOJI_LOJA.get(o.get("loja"), "🔥")
    linhas = [f"{e} *{o['nome']}*", ""]
    if o.get("preco_antigo"):
        linhas.append(f"❌ ~{reais(float(o['preco_antigo']))}~")
    linhas.append(f"✅ *{reais(float(o['preco']))}*" + (f" (-{o['desconto_pct']:.0f}%)" if o.get("desconto_pct") else ""))
    if o.get("desconto_real"):
        linhas.append("📉 Menor preço dos últimos 30 dias")
    linhas += ["", f"🛒 {o['link_afiliado']}", "", "_#publi · link de afiliado_"]
    if rodape_loja(o):
        linhas.append(f"_{rodape_loja(o)}_")
    return "\n".join(linhas)


def legenda_instagram(o):
    preco = reais(float(o["preco"]))
    antigo = f"De {reais(float(o['preco_antigo']))} " if o.get("preco_antigo") else ""
    convite = f"\n👉 Link no grupo de ofertas: {config.LINK_GRUPO}" if config.LINK_GRUPO else "\n👉 Link na bio (grupo de ofertas)"
    tags = "#achadinhos #promoção #ofertas #desconto #" + (o.get("loja") or "ofertas")
    return (f"🔥 {o['nome']}\n\n{antigo}por {preco}"
            + (f" (-{o['desconto_pct']:.0f}%)" if o.get("desconto_pct") else "")
            + ("\n📉 Menor preço dos últimos 30 dias" if o.get("desconto_real") else "")
            + f"\n{convite}\n\nEntra no grupo pra receber todas as ofertas do dia antes de acabar! 💬\n\n#publi Link de afiliado. "
              f"Preços podem mudar sem aviso.{(' ' + rodape_loja(o)) if rodape_loja(o) else ''}\n\n{tags}")


# ---------- Telegram (canal) ----------
_SHOPEE = None


def conferir_preco(o, log=print):
    """Última checagem, segundos antes do post: o preço ainda é exatamente o mesmo na loja?"""
    global _SHOPEE
    oid = str(o.get("id", ""))
    if oid.startswith("shopee:"):
        try:
            from .cacador_shopee import ShopeeAPI, _num, preco_unico
            _SHOPEE = _SHOPEE or ShopeeAPI()
            n = _SHOPEE.item(oid.split(":")[1])
        except Exception as e:
            log(f"  - não deu para conferir na Shopee ({str(e)[:60]}), não publicada: {o.get('nome', '')[:40]}")
            return False
        if not n or not preco_unico(n) or abs((_num(n.get("priceMin")) or 0) - float(o["preco"])) > 0.01:
            log(f"  - preço mudou/variável na Shopee (agora {n and n.get('priceMin')}), não publicada: {o.get('nome', '')[:40]}")
            return False
        return True
    if oid.startswith("lomadee:"):
        from .cacador_lomadee import dados_do_site, ler_pagina, preco_na_pagina
        pagina = ler_pagina(o["link_afiliado"])[2]  # o link de afiliado leva à página da loja
        site = dados_do_site(pagina)
        ok = (site["em_estoque"] and abs(site["preco"] - float(o["preco"])) < 0.01) if site \
            else preco_na_pagina(float(o["preco"]), pagina)
        if not ok:
            log(f"  - preço/estoque mudou no site da loja, não publicada: {o.get('nome', '')[:40]}")
        return ok
    return True  # Shopinfo (catálogo da própria loja minutos antes) e ofertas manuais (preço informado por você)


def publicar_telegram(db, tg, limite=None, so_ids=None, log=print, desde=None):
    """Sem fila: publica na hora o que acabou de ser descoberto e descarta o que sobrar.
    Nenhuma oferta sai sem foto do produto."""
    if em_silencio():
        descartadas = db.descartar_vencidas(0) if so_ids is None else 0
        log(f"Telegram: horário de silêncio, nada publicado ({descartadas} descartadas)")
        return 0
    teto = limite or (len(so_ids) if so_ids else config.TELEGRAM_POR_CACADA)
    feitos = 0
    # só o que foi descoberto nesta rodada (desde = início do ciclo) + ofertas manuais
    for o in intercalar(db.ofertas_frescas(config.JANELA_PRECO_HORAS, 300, desde=desde)):
        if feitos >= teto:
            break
        if so_ids is not None and o["id"] not in so_ids:
            continue
        if not preco_fresco(o) or db.ja_publicada(o["id"], "telegram", config.FILTRO["dias_sem_repetir"]):
            continue
        if not designer.tem_imagem(o):
            db.atualizar_oferta(o["id"], {"status": "rejeitada", "motivo": "sem imagem do produto"})
            log(f"  - sem imagem, descartada: {o.get('nome', '')[:50]}")
            continue
        if not conferir_preco(o, log):
            db.atualizar_oferta(o["id"], {"status": "rejeitada", "motivo": "preço não confere na loja na hora de publicar"})
            continue
        msg = tg.foto(config.TELEGRAM_CANAL, designer.arte_post(o), legenda_telegram(o))
        db.registrar_pub(o["id"], "telegram", str(msg.get("message_id")))
        db.atualizar_oferta(o["id"], {"status": "publicada"})
        feitos += 1
        time.sleep(3)  # o Telegram limita ~20 mensagens por minuto num canal
    # o que não foi publicado agora não espera: sai da fila (a próxima caçada traz de volta com preço novo)
    descartadas = db.descartar_vencidas(0) if so_ids is None else 0
    log(f"Telegram: {feitos} ofertas publicadas no canal"
        + (f"; {descartadas} descartadas na hora (sem fila)" if descartadas else ""))
    return feitos


# ---------- Fila do WhatsApp (chega no seu Telegram, você só encaminha) ----------
def montar_fila_whatsapp(db, tg, log=print):
    escolhidas = []
    candidatas = intercalar(db.ofertas("publicada", 60) + db.ofertas("aprovada", 60))
    for o in candidatas:
        if not preco_fresco(o):
            continue
        if len(escolhidas) >= config.WHATSAPP_POR_LOTE:
            break
        if not db.ja_publicada(o["id"], "whatsapp_fila", config.FILTRO["dias_sem_repetir"]) and designer.tem_imagem(o):
            escolhidas.append(o)
    if not escolhidas:
        log("WhatsApp: nenhuma oferta nova para a fila")
        return 0
    tg.texto(config.TELEGRAM_ADMIN_CHAT,
             f"📲 <b>Lote do WhatsApp — {hora_local():%d/%m %H:%M}</b>\n"
             f"{len(escolhidas)} ofertas. Segure cada mensagem abaixo › Encaminhar › WhatsApp › seu grupo.")
    for o in escolhidas:
        tg.foto(config.TELEGRAM_ADMIN_CHAT, designer.arte_post(o), legenda_whatsapp(o), html=False)
        db.registrar_pub(o["id"], "whatsapp_fila")
    log(f"WhatsApp: {len(escolhidas)} ofertas enviadas para a sua fila")
    return len(escolhidas)


# ---------- Instagram ----------
class Instagram:
    def __init__(self, db=None):
        if not config.IG_ACCESS_TOKEN:
            raise RuntimeError("Falta IG_ACCESS_TOKEN")
        self.raiz = f"https://{config.IG_API_HOST}/{config.IG_API_VERSION}"
        self.token = config.IG_ACCESS_TOKEN
        conta = config.IG_USER_ID
        if conta == "me" and config.IG_API_HOST == "graph.facebook.com":
            conta = self._descobrir_conta()
        self.base = f"{self.raiz}/{conta}"
        if db and config.IG_API_HOST == "graph.instagram.com":
            self._renovar_token(db)

    def _descobrir_conta(self):
        """Token do Facebook (login unificado): acha sozinho o ID da conta comercial do Instagram."""
        r = requests.get(f"{self.raiz}/me/accounts", params={
            "fields": "instagram_business_account{id,username}", "access_token": self.token}, timeout=30).json()
        for pagina in r.get("data", []):
            conta = pagina.get("instagram_business_account")
            if conta:
                print(f"Instagram: usando a conta @{conta.get('username')} ({conta['id']})")
                return conta["id"]
        raise RuntimeError("Não achei a conta do Instagram pelo token. Cadastre o secret IG_USER_ID "
                           f"com o ID da conta (resposta da Meta: {r.get('error', {}).get('message', 'sem contas')})")

    def _renovar_token(self, db):
        """O token do Instagram vale 60 dias. Renova sozinho uma vez por semana e guarda o novo no banco."""
        import datetime as dt
        salvo, quando = db.get_estado("ig_token"), db.get_estado("ig_token_renovado_em")
        if salvo:
            self.token = salvo
        try:
            if quando and dt.datetime.fromisoformat(quando) > dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=7):
                return
            r = requests.get(f"https://{config.IG_API_HOST}/refresh_access_token",
                             params={"grant_type": "ig_refresh_token", "access_token": self.token}, timeout=30).json()
            if r.get("access_token"):
                self.token = r["access_token"]
                db.set_estado("ig_token", self.token)
                db.set_estado("ig_token_renovado_em", dt.datetime.now(dt.timezone.utc).isoformat())
                print("Instagram: token renovado por mais 60 dias")
        except Exception as e:
            print(f"Instagram: não consegui renovar o token agora ({e})")

    def _post(self, caminho, dados):
        r = requests.post(f"{self.base}/{caminho}", data=dict(dados, access_token=self.token), timeout=60)
        resp = r.json()
        if "error" in resp:
            raise RuntimeError(f"Instagram {caminho}: {resp['error'].get('message')}")
        return resp

    def _aguardar(self, container_id):
        url = f"{self.raiz}/{container_id}"
        for _ in range(20):
            st = requests.get(url, params={"fields": "status_code", "access_token": self.token}, timeout=30).json()
            if st.get("status_code") == "FINISHED":
                return
            if st.get("status_code") == "ERROR":
                raise RuntimeError(f"Instagram: erro ao processar mídia {st}")
            time.sleep(3)

    def publicar(self, url_imagem, legenda=None, story=False):
        dados = {"image_url": url_imagem}
        if story:
            dados["media_type"] = "STORIES"
        else:
            dados["caption"] = legenda or ""
        container = self._post("media", dados)["id"]
        self._aguardar(container)
        return self._post("media_publish", {"creation_id": container})["id"]


def publicar_instagram(db, ig, log=print):
    if em_silencio():
        log("Instagram: horário de silêncio")
        return 0
    if db.contar_pubs("instagram_feed", inicio_do_dia()) >= config.INSTAGRAM_MAX_DIA:
        log("Instagram: limite diário atingido")
        return 0
    candidatas = intercalar(db.ofertas("publicada", 60) + db.ofertas("aprovada", 60))
    for o in candidatas:
        if (o.get("score") or 0) < config.FILTRO["score_minimo_instagram"] or not preco_fresco(o) or not designer.tem_imagem(o):
            continue
        if db.ja_publicada(o["id"], "instagram_feed", 30):
            continue
        base = o["id"].replace(":", "_") + f"_{int(time.time())}"
        url_post = db.enviar_arte(f"posts/{base}.jpg", designer.arte_post(o, "LINK NO GRUPO • VEJA A BIO"))
        url_story = db.enviar_arte(f"stories/{base}.jpg", designer.arte_story(o))
        pid = ig.publicar(url_post, legenda_instagram(o))
        db.registrar_pub(o["id"], "instagram_feed", pid)
        sid = ig.publicar(url_story, story=True)
        db.registrar_pub(o["id"], "instagram_story", sid)
        log(f"Instagram: publicado post + story de '{o['nome'][:40]}' (score {o['score']})")
        return 1
    log("Instagram: nenhuma oferta boa o bastante agora (score mínimo "
        f"{config.FILTRO['score_minimo_instagram']})")
    return 0


# ---------- Relatório ----------
def relatorio(db, tg, shopee=None, log=print):
    ini = inicio_do_dia()
    linhas = [f"📊 <b>Resumo do dia — {hora_local():%d/%m}</b>", ""]
    for canal, nome in [("telegram", "Telegram"), ("instagram_feed", "Instagram (posts)"),
                        ("instagram_story", "Instagram (stories)"), ("whatsapp_fila", "Fila do WhatsApp")]:
        linhas.append(f"• {nome}: {db.contar_pubs(canal, ini)}")
    linhas.append(f"• Ofertas aprovadas esperando: {len(db.ofertas('aprovada', 500))}")
    if shopee:
        try:
            fim = int(time.time())
            total, pedidos = shopee.comissoes(int((ini - timedelta(days=0)).timestamp()), fim)
            linhas += ["", f"💰 Shopee hoje: <b>{reais(total)}</b> em {pedidos} pedidos (estimado)"]
            t7, p7 = shopee.comissoes(int((ini - timedelta(days=6)).timestamp()), fim)
            linhas.append(f"💰 Últimos 7 dias: <b>{reais(t7)}</b> em {p7} pedidos")
        except Exception as e:
            linhas += ["", f"(Não consegui ler as comissões da Shopee: {e})"]
    linhas += ["", "Mercado Livre e Amazon: confira no painel de cada um."]
    tg.texto(config.TELEGRAM_ADMIN_CHAT, "\n".join(linhas))
    log("Relatório enviado")
