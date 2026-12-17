"""Configurações dos agentes. Tudo vem de variáveis de ambiente (GitHub Secrets ou arquivo .env)."""
import json
import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def _carregar_env():
    """Lê um arquivo .env local, se existir (para rodar no seu PC)."""
    env = RAIZ / ".env"
    if not env.exists():
        return
    for linha in env.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, valor = linha.split("=", 1)
        os.environ.setdefault(chave.strip(), valor.strip().strip('"').strip("'"))


_carregar_env()


def env(nome, padrao=None):
    valor = os.environ.get(nome, padrao)
    return valor if valor not in ("", None) else padrao


# --- Supabase (banco + imagens) ---
SUPABASE_URL = env("SUPABASE_URL", "https://pduikjjgjifncsujlflc.supabase.co")
SUPABASE_SERVICE_KEY = env("SUPABASE_SERVICE_KEY")
BUCKET_ARTES = env("BUCKET_ARTES", "promo-artes")

# --- Shopee Afiliados (Open API) ---
SHOPEE_APP_ID = env("SHOPEE_APP_ID")
SHOPEE_SECRET = env("SHOPEE_SECRET")
SHOPEE_ENDPOINT = env("SHOPEE_ENDPOINT", "https://open-api.affiliate.shopee.com.br/graphql")

# --- Telegram ---
TELEGRAM_BOT_TOKEN = env("TELEGRAM_BOT_TOKEN")
TELEGRAM_CANAL = env("TELEGRAM_CANAL")          # ex: @acheipromors  (canal público de ofertas)
TELEGRAM_ADMIN_CHAT = env("TELEGRAM_ADMIN_CHAT")  # seu chat privado com o bot (recebe fila do WhatsApp e relatórios)

# --- Instagram (Graph API) ---
IG_USER_ID = env("IG_USER_ID", "17841465891085438")  # conta @acheipromors (ID público, não é segredo)
IG_ACCESS_TOKEN = env("IG_ACCESS_TOKEN")
IG_API_VERSION = env("IG_API_VERSION", "v23.0")
# Token do "login do Instagram" (começa com IGAA) usa graph.instagram.com; token de Página do Facebook (EAA) usa graph.facebook.com
IG_API_HOST = env("IG_API_HOST") or (
    "graph.facebook.com" if (IG_ACCESS_TOKEN or "").startswith("EAA") else "graph.instagram.com")

# --- Amazon Associados: o seu código entra em todo link da Amazon ---
AMAZON_TAG = env("AMAZON_TAG", "acheipromors-20")

# --- Marca ---
MARCA = env("MARCA", "acheipromors")
ARROBA = env("ARROBA", "@acheipromors")
LINK_GRUPO = env("LINK_GRUPO", "")  # link de convite do grupo/canal, vai nas legendas do Instagram

# --- Regras do filtro ---
FILTRO = {
    "desconto_minimo_pct": float(env("DESCONTO_MINIMO_PCT", 25)),      # desconto anunciado mínimo
    "queda_real_minima_pct": float(env("QUEDA_REAL_MINIMA_PCT", 10)),  # queda vs. mediana do histórico
    "avaliacao_minima": float(env("AVALIACAO_MINIMA", 4.5)),
    "vendas_minimas": int(env("VENDAS_MINIMAS", 50)),
    "preco_maximo": float(env("PRECO_MAXIMO", 2000)),
    "dias_sem_repetir": int(env("DIAS_SEM_REPETIR", 7)),
    "score_minimo_instagram": float(env("SCORE_MINIMO_INSTAGRAM", 60)),
}

# --- Ritmo de publicação ---
TELEGRAM_POR_CICLO = int(env("TELEGRAM_POR_CICLO", 4))
# Sem fila: oferta só é publicada até X horas depois de o caçador conferir o preço; depois disso é descartada
JANELA_PRECO_HORAS = float(env("JANELA_PRECO_HORAS", 1))
# Sem fila: tudo que a caçada aprova é publicado na mesma rodada (as melhores, até este limite) e o resto é descartado na hora
TELEGRAM_POR_CACADA = int(env("TELEGRAM_POR_CACADA", 15))
INSTAGRAM_MAX_DIA = int(env("INSTAGRAM_MAX_DIA", 5))
WHATSAPP_POR_LOTE = int(env("WHATSAPP_POR_LOTE", 6))
HORA_SILENCIO_INICIO = int(env("HORA_SILENCIO_INICIO", 23))  # horário de Brasília
HORA_SILENCIO_FIM = int(env("HORA_SILENCIO_FIM", 7))

FUSO = "America/Sao_Paulo"


def nichos():
    """Palavras-chave que o caçador procura na Shopee (edite nichos.json)."""
    arq = RAIZ / "nichos.json"
    if arq.exists():
        return json.loads(arq.read_text(encoding="utf-8"))
    return ["fone bluetooth", "air fryer", "smartwatch"]
