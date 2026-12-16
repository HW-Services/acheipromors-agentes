"""Agentes publicadores: canal do Telegram, Instagram (feed + story) e fila do WhatsApp."""
import html
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests

from . import config, designer
from .designer import reais

EMOJI_LOJA = {"shopee": "🧡", "mercadolivre": "💛", "amazon": "📦", "magalu": "💙"}


def hora_local():
    return datetime.now(ZoneInfo(config.FUSO))


def em_silencio(agora=None):
    h = (agora or hora_local()).hour
    ini, fim = config.HORA_SILENCIO_INICIO, config.HORA_SILENCIO_FIM
    return h >= ini or h < fim if ini > fim else ini <= h < fim


def inicio_do_dia():
    return hora_local().replace(hour=0, minute=0, second=0, microsecond=0)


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
              f"Preços podem mudar sem aviso.\n\n{tags}")


# ---------- Telegram (canal) ----------
def publicar_telegram(db, tg, limite=None, so_ids=None, log=print):
    if em_silencio():
        log("Telegram: horário de silêncio, nada publicado")
        return 0
    feitos = 0
    for o in db.ofertas("aprovada", 50):
        if feitos >= (limite or config.TELEGRAM_POR_CICLO):
            break
        if so_ids is not None and o["id"] not in so_ids:
            continue
        if db.ja_publicada(o["id"], "telegram", config.FILTRO["dias_sem_repetir"]):
            continue
        msg = tg.foto(config.TELEGRAM_CANAL, designer.arte_post(o), legenda_telegram(o))
        db.registrar_pub(o["id"], "telegram", str(msg.get("message_id")))
        db.atualizar_oferta(o["id"], {"status": "publicada"})
        feitos += 1
    log(f"Telegram: {feitos} ofertas publicadas no canal")
    return feitos


# ---------- Fila do WhatsApp (chega no seu Telegram, você só encaminha) ----------
def montar_fila_whatsapp(db, tg, log=print):
    escolhidas = []
    candidatas = db.ofertas("publicada", 60) + db.ofertas("aprovada", 60)
    candidatas.sort(key=lambda o: o.get("score") or 0, reverse=True)
    for o in candidatas:
        if len(escolhidas) >= config.WHATSAPP_POR_LOTE:
            break
        if not db.ja_publicada(o["id"], "whatsapp_fila", config.FILTRO["dias_sem_repetir"]):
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
    candidatas = db.ofertas("publicada", 60) + db.ofertas("aprovada", 60)
    candidatas.sort(key=lambda o: o.get("score") or 0, reverse=True)
    for o in candidatas:
        if (o.get("score") or 0) < config.FILTRO["score_minimo_instagram"]:
            break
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
