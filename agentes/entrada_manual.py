"""Entrada manual: você manda para o bot no Telegram uma oferta do Mercado Livre, Amazon ou qualquer loja,
e os agentes fazem o resto (arte, posts, fila do WhatsApp).

Formato da mensagem (pode mandar com ou sem foto; com foto, use a legenda):

    Fone JBL Tune 520BT
    199,90 > 129,90
    https://mercadolivre.com/sec/xxxx

Comandos: /status  /ajuda
"""
import hashlib
import html
import re

from . import afiliados, config, leitor_pagina

RE_URL = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
RE_PRECO = re.compile(r"(?:R\$\s*)?(\d{1,3}(?:\.\d{3})*,\d{2}|\d+(?:[.,]\d{2})?)")

LOJAS = {
    "mercadolivre": "mercadolivre", "mercadolibre": "mercadolivre", "meli.la": "mercadolivre",
    "amazon": "amazon", "amzn": "amazon", "amzlinks": "amazon", "a.co/": "amazon", "shopee": "shopee", "shp.ee": "shopee",
    "magazineluiza": "magalu", "magalu": "magalu", "aliexpress": "aliexpress", "americanas": "americanas",
    "terabyteshop": "terabyte", "terabyte": "terabyte", "kabum": "kabum", "pichau": "pichau",
    "lmdee.link": "outra", "lomadee": "outra",
}

AJUDA = (
    "<b>Como cadastrar uma oferta</b>\n"
    "O jeito mais rápido: mande <b>só o link de afiliado</b>. Eu abro a página e pego foto, nome e preço.\n\n"
    "Para mostrar o desconto (preço antigo riscado), mande assim:\n"
    "<code>199,90 > 129,90\nhttps://seu-link-de-afiliado</code>\n\n"
    "Se quiser outro nome, escreva na primeira linha. Se a loja bloquear a leitura (às vezes a Amazon), "
    "eu te aviso e você manda o preço ou uma foto.\n"
    "Comandos: /status"
)


def _preco(txt):
    txt = txt.strip()
    if "," in txt:
        txt = txt.replace(".", "").replace(",", ".")
    return float(txt)


def detectar_loja(url):
    u = url.lower()
    for chave, loja in LOJAS.items():
        if chave in u:
            return loja
    return "outra"


def interpretar(texto):
    """Extrai nome, preços e link de uma mensagem livre. Devolve None se não houver link."""
    if not texto:
        return None
    urls = RE_URL.findall(texto)
    if not urls:
        return None
    link = urls[0].rstrip(").,")
    link = re.sub(r"^https?://", lambda m: m.group(0).lower(), link, flags=re.IGNORECASE)
    if link.lower().startswith("www."):
        link = "https://" + link
    sem_url = RE_URL.sub("", texto)
    linhas = [l.strip() for l in sem_url.splitlines() if l.strip()]

    precos, nome = [], None
    for linha in linhas:
        achados = RE_PRECO.findall(linha)
        resto = RE_PRECO.sub("", linha.lower())
        resto = re.sub(r"r\$|\bde\b|\bpor\b|[>→\-/|:\s]", "", resto)
        if achados and not resto:  # linha só com preços
            precos += [_preco(p) for p in achados]
        elif nome is None:
            nome = linha
    if not precos:  # tudo numa linha só: "Echo Dot 5 por 279,00 https://..."
        estritos = re.findall(r"R\$\s*\d[\d.]*(?:,\d{2})?|\d[\d.]*,\d{2}", sem_url)
        precos = [_preco(p.replace("R$", "")) for p in estritos]
        if precos:
            antes = re.split(r"R\$\s*\d|\d[\d.]*,\d{2}", sem_url.strip(), maxsplit=1)[0]
            nome = re.sub(r"\s+(só|por|de|apenas|a partir de)\s*$", "", antes.strip(), flags=re.I) or nome
    preco = min(precos) if precos else None  # sem preço: o leitor de página tenta achar
    antigo = max(precos) if len(precos) > 1 and max(precos) > preco else None
    desconto = round((1 - preco / antigo) * 100, 1) if antigo else 0
    oid = "manual:" + hashlib.sha1(link.encode()).hexdigest()[:12]
    return {
        "id": oid, "loja": detectar_loja(link), "nome": nome[:140] if nome else None, "preco": preco,
        "preco_antigo": antigo, "desconto_pct": desconto, "comissao_pct": None, "vendas": None,
        "avaliacao": None, "imagem_url": None, "link_afiliado": link, "categoria": "manual", "origem": "manual",
    }


def nome_valido(nome):
    """Recusa nomes que na verdade são preço/unidade (ex.: 'R$11,17/lot') ou curtos demais."""
    nome = (nome or "").strip()
    if len(nome) < 6 or re.match(r"^(R\$|US\$|\$)?\s*[\d.,]+", nome) or re.search(r"/\s*(lot|piece|pc|unid)", nome, re.I):
        return False
    return sum(c.isalpha() for c in nome) >= 4


def processar(db, tg, log=print):
    """Lê as mensagens novas do seu chat com o bot e cadastra as ofertas. Devolve os IDs cadastrados."""
    admin = str(config.TELEGRAM_ADMIN_CHAT or "")
    offset = db.get_estado("telegram_offset")
    atualizacoes = tg.atualizacoes(int(offset) if offset else None)
    cadastradas = []
    for upd in atualizacoes:
        db.set_estado("telegram_offset", upd["update_id"] + 1)
        msg = upd.get("message") or {}
        chat = str((msg.get("chat") or {}).get("id", ""))
        if not admin:
            log(f"  Mensagem recebida do chat {chat}. Coloque esse número em TELEGRAM_ADMIN_CHAT.")
            continue
        if chat != admin:
            continue  # ignora estranhos
        texto = msg.get("text") or msg.get("caption") or ""
        if texto.startswith("/start") or texto.startswith("/ajuda"):
            tg.texto(admin, AJUDA)
            continue
        if texto.startswith("/status"):
            aprovadas = len(db.ofertas("aprovada", 200))
            tg.texto(admin, f"🤖 Agentes ativos. Ofertas aprovadas na fila: <b>{aprovadas}</b>")
            continue
        oferta = interpretar(texto)
        if not oferta:
            tg.texto(admin, "Não entendi essa oferta. Mande /ajuda para ver o formato.")
            continue
        # converte o link para link de afiliado (Amazon: acrescenta o seu código)
        oferta["link_afiliado"] = afiliados.afiliar(oferta["link_afiliado"], oferta["loja"])
        if msg.get("photo"):
            foto = tg.baixar_foto(msg["photo"][-1]["file_id"])
            oferta["imagem_url"] = db.enviar_arte(f"produtos/{oferta['id'].replace(':', '_')}.jpg", foto)
        if not (oferta["imagem_url"] and oferta["nome"] and oferta["preco"]):
            pagina = leitor_pagina.ler(oferta["link_afiliado"])
            oferta["imagem_url"] = oferta["imagem_url"] or pagina["imagem_url"]
            oferta["nome"] = oferta["nome"] or pagina["nome"]
            if not oferta["preco"] and pagina["preco"]:
                oferta["preco"] = pagina["preco"]
            if oferta["loja"] == "outra":
                oferta["loja"] = detectar_loja(pagina["url_final"] or "")
        if not oferta["preco"]:
            tg.texto(admin, "Não consegui ler o preço nessa página. Mande de novo com o preço, assim:\n"
                            "<code>129,90\n" + html.escape(oferta["link_afiliado"]) + "</code>")
            continue
        if not nome_valido(oferta["nome"]):
            tg.texto(admin, "Não consegui ler o nome do produto nessa página. Mande de novo com o nome na primeira linha, assim:\n"
                            "<code>Fone Bluetooth XYZ\n" + f"{oferta['preco']:.2f}".replace(".", ",") + "\n"
                            + html.escape(oferta["link_afiliado"]) + "</code>")
            continue
        # manual = você já escolheu: entra aprovada e com prioridade alta
        oferta.update(status="aprovada", score=90 + (oferta["desconto_pct"] or 0) / 10, desconto_real=False,
                      motivo="cadastrada manualmente")
        db.salvar_oferta(oferta)
        db.registrar_preco(oferta["id"], oferta["preco"])
        cadastradas.append(oferta["id"])
        foto = "com foto" if oferta["imagem_url"] else "⚠️ SEM FOTO: não vai para o canal até você mandar a foto junto com o link"
        tg.texto(admin, f"✅ Cadastrada: <b>{html.escape(oferta['nome'])}</b> por R$ {oferta['preco']:.2f} "
                        f"({oferta['loja']}, {foto}). Vai para o canal agora.")
    log(f"Entrada manual: {len(cadastradas)} ofertas cadastradas")
    return cadastradas
