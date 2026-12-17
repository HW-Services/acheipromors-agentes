"""Agente filtro: separa promoção de verdade de "desconto maquiado" e dá uma nota (score) para cada oferta."""
import math

from datetime import timedelta

from . import config
from .db import agora, mediana


def avaliar(oferta, historico, regras=None):
    """Devolve (aprovada, score, desconto_real, motivo)."""
    r = regras or config.FILTRO
    preco = float(oferta["preco"])
    desconto = float(oferta.get("desconto_pct") or 0)
    avaliacao = oferta.get("avaliacao")
    vendas = oferta.get("vendas")

    if preco > r["preco_maximo"]:
        return False, 0, False, "preço acima do limite"
    # travas de sanidade: dado de loja errado não vai para o canal
    antigo = float(oferta.get("preco_antigo") or 0)
    tech = str(oferta.get("id", "")).startswith(("lomadee:", "shopinfo:"))
    if preco < float(config.env("PRECO_MINIMO", 5)):
        return False, 0, False, f"preço suspeito (R$ {preco:.2f})"
    if antigo and antigo / preco > 5:
        return False, 0, False, f"preço 'de' absurdo (R$ {antigo:.2f} → R$ {preco:.2f})"
    if desconto > (70 if tech else 85):
        return False, 0, False, f"desconto improvável ({desconto:.0f}%)"
    if avaliacao is not None and avaliacao and avaliacao < r["avaliacao_minima"]:
        return False, 0, False, f"avaliação baixa ({avaliacao})"
    if vendas is not None and vendas < r["vendas_minimas"]:
        return False, 0, False, f"poucas vendas ({vendas})"

    # Desconto real: o preço de hoje está abaixo da mediana do que vimos nos últimos 30 dias
    # (ignorando as últimas 48h, para a própria promoção não contaminar a referência)?
    limite = agora() - timedelta(hours=48)
    anteriores = [p for quando, p in historico if quando < limite]
    ref = mediana(anteriores) if len(anteriores) >= 3 else None
    queda_real = (1 - preco / ref) * 100 if ref else 0
    desconto_real = queda_real >= r["queda_real_minima_pct"]

    # "Desconto maquiado": loja diz 50% OFF, mas o preço não caiu em relação ao histórico
    if ref and desconto >= 25 and queda_real < 2:
        maquiado = True
    else:
        maquiado = False

    # tecnologia (Lomadee/TeraByte) tem descontos menores e ticket alto: régua própria
    minimo = float(config.env("DESCONTO_MINIMO_TECH", 10)) if str(oferta.get("id", "")).startswith(("lomadee:", "shopinfo:")) \
        else r["desconto_minimo_pct"]
    if not desconto_real and desconto < minimo:
        return False, 0, False, f"desconto pequeno ({desconto:.0f}%)"
    if maquiado and not desconto_real:
        return False, 0, False, "desconto maquiado (preço igual ao histórico)"

    comissao = float(oferta.get("comissao_pct") or 0)
    score = (
        min(desconto, 80) * 0.6
        + min(queda_real, 50) * 0.8
        + min(comissao, 20) * 1.5
        + math.log10((vendas or 0) + 1) * 5
        + ((avaliacao or 4.5) - 4.5) * 20
        + (15 if desconto_real else 0)
    )
    motivo = f"desconto {desconto:.0f}%" + (f", caiu {queda_real:.0f}% vs. histórico" if desconto_real else "")
    return True, round(score, 2), desconto_real, motivo


def filtrar(db, log=print):
    aprovadas = rejeitadas = 0
    novas = db.ofertas("nova", 2000)
    if not novas:
        log("Filtro: nada novo para avaliar")
        return 0
    ids = [o["id"] for o in novas]
    historicos = db.historicos(ids)
    ja_foram = db.publicadas(ids, "telegram", config.FILTRO["dias_sem_repetir"])
    resultado = []
    for oferta in novas:
        ok, score, real, motivo = avaliar(oferta, historicos.get(oferta["id"], []))
        if ok and oferta["id"] in ja_foram:
            ok, motivo = False, "já publicada nos últimos dias"
        resultado.append(dict(oferta, status="aprovada" if ok else "rejeitada", score=score,
                              desconto_real=real, motivo=motivo))
        aprovadas += ok
        rejeitadas += not ok
    db.atualizar_ofertas(resultado)
    log(f"Filtro: {aprovadas} aprovadas, {rejeitadas} rejeitadas")
    return aprovadas
