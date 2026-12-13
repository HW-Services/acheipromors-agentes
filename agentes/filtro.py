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
    if ref and desconto >= r["desconto_minimo_pct"] and queda_real < 2:
        maquiado = True
    else:
        maquiado = False

    if not desconto_real and desconto < r["desconto_minimo_pct"]:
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
    for oferta in db.ofertas("nova", 500):
        ok, score, real, motivo = avaliar(oferta, db.historico(oferta["id"]))
        if ok and db.ja_publicada(oferta["id"], "telegram", config.FILTRO["dias_sem_repetir"]):
            ok, motivo = False, "já publicada nos últimos dias"
        db.atualizar_oferta(oferta["id"], {
            "status": "aprovada" if ok else "rejeitada", "score": score, "desconto_real": real, "motivo": motivo,
        })
        aprovadas += ok
        rejeitadas += not ok
    log(f"Filtro: {aprovadas} aprovadas, {rejeitadas} rejeitadas")
    return aprovadas
