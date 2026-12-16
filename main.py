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
    import time
    from agentes import cacador_lomadee, filtro
    db = _db()
    api = cacador_lomadee.LomadeeAPI()
    lojas = cacador_lomadee.resolver_lojas(db, api)
    # diagnóstico: catálogo da loja sem busca, e busca sem filtro de loja
    for rotulo, params in [("só a loja", {"organizationIds": ",".join(lojas), "limit": 5, "page": 1}),
                           ("busca 'ssd' em todas", {"search": "ssd", "limit": 5, "page": 1})]:
        try:
            dados = api._get("/affiliate/products", params).get("data") or []
            print(f"  diag {rotulo}: {len(dados)} produtos -> "
                  + str([(d.get('organizationId', '')[:8], (d.get('name') or '')[:30]) for d in dados]))
        except Exception as e:
            print(f"  diag {rotulo}: erro {e}")
        time.sleep(7)
    # diagnóstico 2: campanhas da TeraByte e nomes das lojas que têm catálogo de tecnologia
    try:
        camp = api._get("/affiliate/campaigns", {"organizationIds": ",".join(lojas), "limit": 20, "status": "onTime"})
        itens = camp.get("data") or []
        print(f"  diag campanhas TeraByte: {len(itens)} -> " + str([(c.get('type'), (c.get('name') or '')[:40], c.get('code'),
              bool([u for ch in (c.get('channels') or []) for u in (ch.get('shortUrls') or [])])) for c in itens[:8]]))
    except Exception as e:
        print(f"  diag campanhas: erro {e}")
    orgs = set()
    for termo in ["ssd", "placa de video", "monitor"]:
        time.sleep(7)
        try:
            for d in api._get("/affiliate/products", {"search": termo, "limit": 50, "page": 1}).get("data") or []:
                orgs.add(d.get("organizationId"))
        except Exception as e:
            print("  diag busca erro", e)
    nomes = {}
    for org in list(orgs)[:15]:
        try:
            b = api._get(f"/affiliate/brands/{org}", {})
            b = b.get("data", b) if isinstance(b, dict) else b
            canais = b.get("channels") or []
            msg = "; ".join({c.get("message") for c in canais if c.get("message")}) or "ok"
            nomes[org[:8]] = f"{b.get('name')} ({(b.get('commission') or {}).get('value')}%) [{msg}]"
        except Exception as e:
            nomes[org[:8]] = f"erro {str(e)[:60]}"
        time.sleep(1.1)
    print("  diag lojas com catálogo de tecnologia:", nomes)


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
    acoes = {"ciclo": ciclo, "instagram": instagram, "whatsapp": whatsapp, "relatorio": relatorio, "simular": simular, "entrada": entrada, "lomadee": lomadee,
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
