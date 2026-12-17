"""Acesso ao banco. SupabaseDB fala com o Supabase via REST; MemoriaDB é usado no modo simulação."""
import json
import statistics
import uuid
from datetime import datetime, timedelta, timezone

import requests

from . import config


def agora():
    return datetime.now(timezone.utc)


def iso(dt):
    return dt.astimezone(timezone.utc).isoformat()


class SupabaseDB:
    def __init__(self, url=None, chave=None):
        self.url = (url or config.SUPABASE_URL).rstrip("/")
        chave = chave or config.SUPABASE_SERVICE_KEY
        if not chave:
            raise RuntimeError("Falta SUPABASE_SERVICE_KEY")
        self.h = {
            "apikey": chave,
            "Authorization": f"Bearer {chave}",
            "Content-Type": "application/json",
        }

    # --- helpers ---
    def _get(self, tabela, params):
        r = requests.get(f"{self.url}/rest/v1/{tabela}", headers=self.h, params=params, timeout=30)
        r.raise_for_status()
        return r.json()

    def _post(self, tabela, dados, upsert=False):
        h = dict(self.h)
        h["Prefer"] = "resolution=merge-duplicates,return=minimal" if upsert else "return=minimal"
        r = requests.post(f"{self.url}/rest/v1/{tabela}", headers=h, data=json.dumps(dados, default=str), timeout=30)
        r.raise_for_status()

    def _patch(self, tabela, filtro, dados):
        h = dict(self.h)
        h["Prefer"] = "return=minimal"
        r = requests.patch(f"{self.url}/rest/v1/{tabela}", headers=h, params=filtro,
                           data=json.dumps(dados, default=str), timeout=30)
        r.raise_for_status()

    # --- ofertas ---
    def obter_oferta(self, oferta_id):
        res = self._get("promo_ofertas", {"id": f"eq.{oferta_id}", "limit": 1})
        return res[0] if res else None

    def salvar_oferta(self, oferta):
        """Insere ou atualiza a oferta (a repetição é controlada pelas publicações, não pelo status)."""
        existente = self.obter_oferta(oferta["id"])
        dados = dict(oferta)
        dados["atualizado_em"] = dados["preco_visto_em"] = iso(agora())
        if existente:
            self._patch("promo_ofertas", {"id": f"eq.{oferta['id']}"}, dados)
        else:
            self._post("promo_ofertas", dados)
        return existente is None

    def atualizar_oferta(self, oferta_id, campos):
        campos = dict(campos, atualizado_em=iso(agora()))
        self._patch("promo_ofertas", {"id": f"eq.{oferta_id}"}, campos)

    def ofertas(self, status, limite=50):
        return self._get("promo_ofertas", {
            "status": f"eq.{status}", "order": "score.desc.nullslast", "limit": limite,
        })

    # --- operações em lote (poucas chamadas, para o ciclo rodar em segundos) ---
    @staticmethod
    def _lotes(lista, n=80):
        for i in range(0, len(lista), n):
            yield lista[i:i + n]

    def ids_existentes(self, ids):
        achados = set()
        for lote in self._lotes(list(ids)):
            res = self._get("promo_ofertas", {"id": f"in.({','.join(chr(34) + i + chr(34) for i in lote)})", "select": "id"})
            achados |= {r["id"] for r in res}
        return achados

    def salvar_ofertas(self, ofertas):
        """Insere/atualiza várias ofertas de uma vez. Devolve quantas eram novas."""
        if not ofertas:
            return 0
        existentes = self.ids_existentes([o["id"] for o in ofertas])
        agora_iso = iso(agora())
        linhas = [dict(o, atualizado_em=agora_iso, preco_visto_em=agora_iso) for o in ofertas]
        for lote in self._lotes(linhas, 200):
            self._post("promo_ofertas", lote, upsert=True)
        return sum(1 for o in ofertas if o["id"] not in existentes)

    def ofertas_frescas(self, horas, limite=100, desde=None):
        """Aprovadas cujo preço foi conferido pelo caçador nas últimas `horas` (ou a partir de `desde`)."""
        corte = iso(desde) if desde else iso(agora() - timedelta(hours=horas))
        # ofertas manuais (preço informado por você) não vencem: saem assim que o canal abrir
        return self._get("promo_ofertas", {"status": "eq.aprovada", "or": f"(preco_visto_em.gte.{corte},id.like.manual:*)",
                                           "order": "score.desc.nullslast", "limit": limite})

    def descartar_vencidas(self, horas):
        """Fim da fila: aprovadas com preço conferido há mais de `horas` saem (o caçador traz de volta se ainda valer)."""
        corte = iso(agora() - timedelta(hours=horas))
        r = requests.patch(f"{self.url}/rest/v1/promo_ofertas",
                           params={"status": "eq.aprovada", "preco_visto_em": f"lt.{corte}", "id": "not.like.manual:*"},
                           headers=dict(self.h, Prefer="return=representation"),
                           data=json.dumps({"status": "expirada", "motivo": "não publicada na rodada em que foi descoberta"}),
                           timeout=60)
        r.raise_for_status()
        return len(r.json())

    def historicos(self, ids, dias=30):
        """{oferta_id: [(quando, preço), ...]} para várias ofertas."""
        desde = iso(agora() - timedelta(days=dias))
        saida = {i: [] for i in ids}
        for lote in self._lotes(list(ids)):
            res = self._get("promo_historico_precos", {
                "oferta_id": f"in.({','.join(chr(34) + i + chr(34) for i in lote)})", "visto_em": f"gte.{desde}",
                "select": "oferta_id,preco,visto_em", "order": "visto_em.asc", "limit": 10000,
            })
            for r in res:
                saida.setdefault(r["oferta_id"], []).append((datetime.fromisoformat(r["visto_em"]), float(r["preco"])))
        return saida

    def registrar_precos(self, pares):
        linhas = [{"oferta_id": i, "preco": p} for i, p in pares]
        for lote in self._lotes(linhas, 500):
            self._post("promo_historico_precos", lote)

    def publicadas(self, ids, canal, dias):
        desde = iso(agora() - timedelta(days=dias))
        achados = set()
        for lote in self._lotes(list(ids)):
            res = self._get("promo_publicacoes", {
                "oferta_id": f"in.({','.join(chr(34) + i + chr(34) for i in lote)})", "canal": f"eq.{canal}",
                "publicado_em": f"gte.{desde}", "select": "oferta_id",
            })
            achados |= {r["oferta_id"] for r in res}
        return achados

    def atualizar_ofertas(self, ofertas_completas):
        """Grava várias ofertas já completas (com todas as colunas) de uma vez."""
        agora_iso = iso(agora())
        linhas = [dict(o, atualizado_em=agora_iso) for o in ofertas_completas]
        for lote in self._lotes(linhas, 200):
            self._post("promo_ofertas", lote, upsert=True)

    # --- histórico de preços ---
    def registrar_preco(self, oferta_id, preco):
        self._post("promo_historico_precos", {"oferta_id": oferta_id, "preco": preco})

    def historico(self, oferta_id, dias=30):
        """Lista de (quando, preço), do mais antigo para o mais novo."""
        desde = iso(agora() - timedelta(days=dias))
        res = self._get("promo_historico_precos", {
            "oferta_id": f"eq.{oferta_id}", "visto_em": f"gte.{desde}", "select": "preco,visto_em",
            "order": "visto_em.asc",
        })
        return [(datetime.fromisoformat(x["visto_em"]), float(x["preco"])) for x in res]

    # --- publicações ---
    def registrar_pub(self, oferta_id, canal, externo_id=None):
        self._post("promo_publicacoes", {"oferta_id": oferta_id, "canal": canal, "externo_id": externo_id})

    def ja_publicada(self, oferta_id, canal, dias):
        desde = iso(agora() - timedelta(days=dias))
        res = self._get("promo_publicacoes", {
            "oferta_id": f"eq.{oferta_id}", "canal": f"eq.{canal}", "publicado_em": f"gte.{desde}",
            "select": "id", "limit": 1,
        })
        return bool(res)

    def contar_pubs(self, canal, desde):
        res = self._get("promo_publicacoes", {
            "canal": f"eq.{canal}", "publicado_em": f"gte.{iso(desde)}", "select": "id",
        })
        return len(res)

    # --- estado (offset do bot etc.) ---
    def get_estado(self, chave, padrao=None):
        res = self._get("promo_estado", {"chave": f"eq.{chave}", "limit": 1})
        return res[0]["valor"] if res else padrao

    def set_estado(self, chave, valor):
        self._post("promo_estado", {"chave": chave, "valor": str(valor)}, upsert=True)

    # --- imagens ---
    def enviar_arte(self, nome, conteudo, tipo="image/jpeg"):
        h = {"apikey": self.h["apikey"], "Authorization": self.h["Authorization"],
             "Content-Type": tipo, "x-upsert": "true"}
        r = requests.post(f"{self.url}/storage/v1/object/{config.BUCKET_ARTES}/{nome}",
                          headers=h, data=conteudo, timeout=60)
        r.raise_for_status()
        return f"{self.url}/storage/v1/object/public/{config.BUCKET_ARTES}/{nome}"


class MemoriaDB:
    """Banco falso em memória, para testar tudo sem internet."""

    def __init__(self, pasta_saida):
        self.ofertas_ = {}
        self.hist = {}
        self.pubs = []
        self.estado = {}
        self.saida = pasta_saida

    def obter_oferta(self, oferta_id):
        return self.ofertas_.get(oferta_id)

    def salvar_oferta(self, oferta):
        existente = self.ofertas_.get(oferta["id"])
        dados = dict(existente or {}, **oferta)
        dados.setdefault("status", "nova")
        self.ofertas_[oferta["id"]] = dados
        return existente is None

    def atualizar_oferta(self, oferta_id, campos):
        self.ofertas_[oferta_id].update(campos)

    def ofertas_frescas(self, horas, limite=100, desde=None):
        return self.ofertas("aprovada", limite)

    def descartar_vencidas(self, horas):
        return 0

    def ofertas(self, status, limite=50):
        lista = [o for o in self.ofertas_.values() if o.get("status") == status]
        lista.sort(key=lambda o: o.get("score") or 0, reverse=True)
        return lista[:limite]

    def salvar_ofertas(self, ofertas):
        return sum(1 for o in ofertas if self.salvar_oferta(o))

    def historicos(self, ids, dias=30):
        return {i: self.historico(i, dias) for i in ids}

    def registrar_precos(self, pares):
        for i, p in pares:
            self.registrar_preco(i, p)

    def publicadas(self, ids, canal, dias):
        return {i for i in ids if self.ja_publicada(i, canal, dias)}

    def atualizar_ofertas(self, ofertas_completas):
        for o in ofertas_completas:
            self.ofertas_[o["id"]].update(o)

    def registrar_preco(self, oferta_id, preco, quando=None):
        self.hist.setdefault(oferta_id, []).append((quando or agora(), float(preco)))

    def historico(self, oferta_id, dias=30):
        desde = agora() - timedelta(days=dias)
        return [(q, p) for q, p in self.hist.get(oferta_id, []) if q >= desde]

    def registrar_pub(self, oferta_id, canal, externo_id=None):
        self.pubs.append({"oferta_id": oferta_id, "canal": canal, "externo_id": externo_id, "quando": agora()})

    def ja_publicada(self, oferta_id, canal, dias):
        desde = agora() - timedelta(days=dias)
        return any(p["oferta_id"] == oferta_id and p["canal"] == canal and p["quando"] >= desde for p in self.pubs)

    def contar_pubs(self, canal, desde):
        return sum(1 for p in self.pubs if p["canal"] == canal and p["quando"] >= desde)

    def get_estado(self, chave, padrao=None):
        return self.estado.get(chave, padrao)

    def set_estado(self, chave, valor):
        self.estado[chave] = str(valor)

    def enviar_arte(self, nome, conteudo, tipo="image/jpeg"):
        caminho = self.saida / nome.replace("/", "_")
        caminho.write_bytes(conteudo)
        return f"file://{caminho}"


def mediana(valores):
    return statistics.median(valores) if valores else None


def novo_id():
    return uuid.uuid4().hex[:10]
