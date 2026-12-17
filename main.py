"""Central dos agentes do acheipromors.

Uso:
  python main.py ciclo       -> lê ofertas manuais, caça na Shopee, filtra e publica no canal do Telegram
  python main.py instagram   -> publica a melhor oferta do momento no Instagram (post + story)
  python main.py whatsapp    -> manda o lote do WhatsApp para o seu Telegram (você só encaminha)
  python main.py relatorio   -> manda o resumo do dia (publicações + comissões da Shopee)
  python main.py simular     -> testa tudo com dados falsos, sem internet (artes vão para a pasta saida/)
"""
import sys
import traceback

from agentes import config


def _db():
    from agentes.db import SupabaseDB
    return SupabaseDB()


def _shopee():
    from agentes.cacador_shopee import ShopeeAPI
    try:
        return ShopeeAPI()
    except RuntimeError as e:
        print(f"(Shopee desligada: {e})")
        return None


def ciclo():
    from agentes import cacador_shopee, entrada_manual, filtro, publicadores
    from agentes.telegram import Telegram
    db, tg = _db(), Telegram()
    etapas = [("entrada manual", lambda: entrada_manual.processar(db, tg))]
    api = _shopee()
    if api:
        def cacar_se_for_hora():
            # Preço não muda de hora em hora: caça a cada 3h (economiza minutos do GitHub e a API da Shopee)
            import datetime as dt
            ultima = db.get_estado("ultima_caca")
            agora = dt.datetime.now(dt.timezone.utc)
            intervalo = float(config.env("CACA_INTERVALO_HORAS", 3))
            if ultima and agora - dt.datetime.fromisoformat(ultima) < dt.timedelta(hours=intervalo) - dt.timedelta(minutes=10):
                print("Caçador Shopee: próxima caçada mais tarde (roda a cada "
                      f"{intervalo:g}h); publicando da fila")
                return
            # rodízio: cada caçada busca alguns nichos, a próxima continua de onde parou
            todos = config.nichos()
            por_vez = int(config.env("NICHOS_POR_CACADA", 8))
            ini = int(db.get_estado("nicho_cursor", 0) or 0) % len(todos)
            da_vez = (todos + todos)[ini:ini + min(por_vez, len(todos))]
            cacador_shopee.cacar(db, api, nichos=da_vez)
            db.set_estado("nicho_cursor", (ini + len(da_vez)) % len(todos))
            db.set_estado("ultima_caca", agora.isoformat())
        etapas.append(("caçador Shopee", cacar_se_for_hora))
    etapas += [("filtro", lambda: filtro.filtrar(db)),
               ("Telegram", lambda: publicadores.publicar_telegram(db, tg))]
    import time
    # Lomadee (TeraByte e outras): liga sozinha com LOMADEE_TOKEN; caça a cada 3h
    if config.env("LOMADEE_TOKEN"):
        from agentes import cacador_lomadee

        def cacar_lomadee():
            import datetime as dt
            ultima = db.get_estado("ultima_caca_lomadee")
            agora = dt.datetime.now(dt.timezone.utc)
            if ultima and agora - dt.datetime.fromisoformat(ultima) < dt.timedelta(hours=3) - dt.timedelta(minutes=10):
                print("Caçador Lomadee: próxima caçada mais tarde")
                return
            cacador_lomadee.cacar(db, cacador_lomadee.LomadeeAPI())
            db.set_estado("ultima_caca_lomadee", agora.isoformat())
        etapas.insert(2, ("caçador Lomadee", cacar_lomadee))

        def publicar_cupons():
            from agentes import cupons
            cupons.publicar(db, tg, cacador_lomadee.LomadeeAPI(), limite=1)
        etapas.append(("cupons TeraByte/tech", publicar_cupons))

    # Amazon (Creators API): liga sozinha quando houver as chaves; caça toda hora porque o preço precisa ser recente
    if config.env("AMAZON_CLIENT_ID") and config.env("AMAZON_CLIENT_SECRET"):
        from agentes import cacador_amazon

        def cacar_amazon():
            todos = config.nichos()
            ini = int(db.get_estado("nicho_cursor_amazon", 0) or 0) % len(todos)
            da_vez = (todos + todos)[ini:ini + min(int(config.env("NICHOS_POR_CACADA", 8)), len(todos))]
            cacador_amazon.cacar(db, cacador_amazon.AmazonAPI(), nichos=da_vez)
            db.set_estado("nicho_cursor_amazon", (ini + len(da_vez)) % len(todos))
        etapas.insert(2, ("caçador Amazon", cacar_amazon))
    else:
        print("(Amazon automática desligada: falta a Creators API, liberada após 10 vendas em 30 dias)")
    erros = 0
    for nome, fn in etapas:  # uma etapa com erro não impede as outras
        t0 = time.time()
        try:
            fn()
            print(f"   ({nome}: {time.time() - t0:.1f}s)")
        except Exception:
            erros += 1
            print(f"!! Erro na etapa {nome}:")
            traceback.print_exc()
    return erros


def lomadee():
    """Teste: roda só o caçador da Lomadee e o filtro (não publica nada)."""
    from agentes import cacador_lomadee, filtro
    import json as _j
    db = _db()
    api = cacador_lomadee.LomadeeAPI()
    if config.env("LOMADEE_DIAG"):
        for d in api.produtos("kit upgrade ryzen", None, limite=2) + api.produtos("placa de video asrock", None, limite=1):
            print("  diag produto:", (d.get("name") or "")[:50], "| url:", (d.get("url") or "")[:80])
            for op in (d.get("options") or [])[:2]:
                print("     pricing:", _j.dumps(op.get("pricing"), ensure_ascii=False)[:700])
        return
    cacador_lomadee.cacar(db, api)
    filtro.filtrar(db)


def terabyte():
    """Teste: mostra os cupons/campanhas que seriam publicados (não publica nada)."""
    from agentes import cacador_lomadee, cupons
    db = _db()
    itens = cupons.buscar(cacador_lomadee.LomadeeAPI(), cupons.lojas(db))
    itens.sort(key=lambda i: not (i["cupom"] and i.get("codigo")))
    for i in itens[:6]:
        print("-----\n" + cupons.mensagem(i) + ("\n[com banner]" if i.get("banner") else ""))


def imagens():
    """Confere a foto de todas as ofertas aprovadas e descarta as que não têm foto utilizável."""
    from agentes import designer
    db = _db()
    ok, ruins = 0, []
    for o in db.ofertas("aprovada", 400):
        if designer.tem_imagem(o):
            ok += 1
        else:
            ruins.append(o)
            db.atualizar_oferta(o["id"], {"status": "rejeitada", "motivo": "sem imagem do produto"})
    print(f"Imagens: {ok} ok, {len(ruins)} sem foto descartadas")
    for o in ruins[:8]:
        print("   ", o["loja"], "|", (o.get("nome") or "")[:40], "|", (o.get("imagem_url") or "")[:90])
    import requests, io
    from PIL import Image, ImageStat


def diag_shopinfo():
    """Teste: busca pública da Shopify (Shopinfo) + link de afiliado novo na Lomadee."""
    import requests, json as _j
    from agentes import cacador_lomadee
    ua = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"}
    r = requests.get("https://shopinfo.com.br/search/suggest.json",
                     params={"q": "Headset Gamer Neologic Ngx Dark", "resources[type]": "product", "resources[limit]": 3},
                     headers=ua, timeout=40)
    print("DIAG suggest", r.status_code)
    prods = (r.json().get("resources") or {}).get("results", {}).get("products", []) if r.ok else []
    for p in prods[:3]:
        print("DIAG prod", _j.dumps({k: p.get(k) for k in ("title", "price", "compare_at_price_max", "available", "url", "image", "handle")}, ensure_ascii=False)[:500])
    if prods:
        h = prods[0]["handle"]
        j = requests.get(f"https://shopinfo.com.br/products/{h}.js", headers=ua, timeout=40)
        if j.ok:
            d = j.json()
            print("DIAG .js", d.get("title"), d.get("price"), d.get("compare_at_price"), d.get("available"), (d.get("featured_image") or "")[:100])
        api = cacador_lomadee.LomadeeAPI()
        org = next((m["id"] for m in api.marcas("shopinfo") if "shopinfo" in (m.get("name") or "").lower()), None)
        b = api.marca(org) if org else {}
        print("DIAG marca", org, b.get("name"), b.get("status"), (b.get("commission") or {}), [c.get("message") for c in b.get("channels") or []])
        try:
            link = api.link_afiliado(org, "https://shopinfo.com.br" + prods[0]["url"].split("?")[0])
            print("DIAG link novo", link)
            rr = requests.get(link, headers=ua, timeout=40, allow_redirects=False)
            print("DIAG link novo ->", rr.status_code, rr.headers.get("location", "")[:200])
        except Exception as e:
            print("DIAG encurtador", str(e)[:200])


def entrada():
    """Rodada rápida (a cada 15 min): lê o que você mandou ao bot e já publica essas ofertas no canal."""
    from agentes import entrada_manual, publicadores
    from agentes.telegram import Telegram
    db, tg = _db(), Telegram()
    ids = entrada_manual.processar(db, tg)
    if ids:
        publicadores.publicar_telegram(db, tg, limite=len(ids), so_ids=set(ids))


def instagram():
    from agentes import publicadores
    db = _db()
    publicadores.publicar_instagram(db, publicadores.Instagram(db))


def whatsapp():
    from agentes import publicadores
    from agentes.telegram import Telegram
    publicadores.montar_fila_whatsapp(_db(), Telegram())


def relatorio():
    from agentes import publicadores
    from agentes.telegram import Telegram
    publicadores.relatorio(_db(), Telegram(), _shopee())


def anuncio():
    """Publica no feed do Instagram o anúncio que estiver em anuncios/ (imagem + legenda)."""
    import time
    from agentes import publicadores
    db = _db()
    pasta = config.RAIZ / "anuncios"
    imagem = (pasta / "telegram_post.jpg").read_bytes()
    legenda = (pasta / "telegram_legenda.txt").read_text(encoding="utf-8")
    url = db.enviar_arte(f"anuncios/telegram_post_{int(time.time())}.jpg", imagem)
    pid = publicadores.Instagram(db).publicar(url, legenda)
    print(f"Anúncio publicado no Instagram (id {pid})")


def simular():
    from agentes.simulador import rodar
    rodar()


if __name__ == "__main__":
    modo = sys.argv[1] if len(sys.argv) > 1 else "ajuda"
    acoes = {"ciclo": ciclo, "instagram": instagram, "whatsapp": whatsapp, "relatorio": relatorio, "simular": simular, "entrada": entrada, "lomadee": lomadee, "terabyte": terabyte, "imagens": imagens, "diag": diag_shopinfo,
             "anuncio": anuncio}
    if modo not in acoes:
        print(__doc__)
        sys.exit(0)
    if modo != "simular":
        faltando = [n for n, v in [("SUPABASE_SERVICE_KEY", config.SUPABASE_SERVICE_KEY),
                                   ("TELEGRAM_BOT_TOKEN", config.TELEGRAM_BOT_TOKEN)] if not v]
        if modo in ("instagram", "anuncio") and not config.IG_ACCESS_TOKEN:
            faltando.append("IG_ACCESS_TOKEN")
        if faltando:
            print(f"Agentes em espera: faltam os secrets {', '.join(faltando)}. Nada foi feito.")
            sys.exit(0)
    resultado = acoes[modo]()
    sys.exit(1 if isinstance(resultado, int) and resultado > 0 and modo == "ciclo" else 0)
