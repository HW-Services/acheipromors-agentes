"""Modo simulação: roda o fluxo inteiro com uma Shopee, um Telegram e um Instagram falsos.
Nada sai do seu computador. As artes e as mensagens ficam na pasta saida/."""
import random
from datetime import timedelta

from PIL import Image, ImageDraw

from . import cacador_shopee, config, entrada_manual, filtro, publicadores
from .db import MemoriaDB, agora

SAIDA = config.RAIZ / "saida"

PRODUTOS = [
    # id, nome, preço hoje, desconto anunciado %, preço "normal" no histórico, vendas, nota, comissão
    (1001, "Fone de Ouvido Bluetooth TWS com Cancelamento de Ruído e Case Carregador", 79.90, 47, 129.90, 5400, 4.8, 0.09),
    (1002, "Air Fryer 4L Digital 1500W Antiaderente com Timer", 249.90, 38, 329.00, 2100, 4.9, 0.07),
    (1003, "Smartwatch Esportivo Tela AMOLED com Monitor Cardíaco", 119.00, 60, 119.00, 800, 4.6, 0.10),  # maquiado
    (1004, "Garrafa Térmica Inox 1L Mantém 24h", 39.90, 10, 42.00, 12000, 4.9, 0.08),                      # desconto pequeno
    (1005, "Caixa de Som Bluetooth à Prova d'Água 20W", 89.90, 41, 139.90, 30, 4.7, 0.06),                 # poucas vendas
    (1006, "Kit Organizador de Gaveta 12 Peças", 34.90, 35, 49.90, 9800, 4.8, 0.12),
    (1007, "Carregador Turbo 33W USB-C com Cabo", 29.90, 50, 59.90, 15000, 4.4, 0.08),                     # nota baixa
]

CORES = [(66, 133, 244), (234, 67, 53), (52, 168, 83), (251, 188, 5), (156, 39, 176), (0, 150, 136), (255, 112, 67)]


class ShopeeFalsa:
    def __init__(self, imagens):
        self.imagens = imagens

    def buscar(self, palavra, pagina=1, limite=20, ordem=2):
        return [{
            "itemId": pid, "productName": nome, "priceMin": str(preco), "price": str(preco),
            "priceDiscountRate": desc, "commissionRate": str(com), "sales": vendas, "ratingStar": str(nota),
            "imageUrl": self.imagens[pid], "offerLink": f"https://s.shopee.com.br/sim{pid}",
        } for pid, nome, preco, desc, _, vendas, nota, com in PRODUTOS]


class TelegramFalso:
    def __init__(self, arquivo):
        self.arquivo = arquivo
        self.n = 0
        self.mensagens_entrada = []

    def _log(self, chat, texto, img=None):
        self.n += 1
        if img:
            (SAIDA / f"telegram_{self.n:02d}.jpg").write_bytes(img)
        with open(self.arquivo, "a", encoding="utf-8") as f:
            f.write(f"\n===== [{chat}] mensagem {self.n}{' (com foto)' if img else ''} =====\n{texto}\n")
        return {"message_id": self.n}

    def texto(self, chat, texto, html=True, preview=False):
        return self._log(chat, texto)

    def foto(self, chat, imagem_bytes, legenda, html=True):
        return self._log(chat, legenda, imagem_bytes)

    def atualizacoes(self, offset=None):
        lista, self.mensagens_entrada = self.mensagens_entrada, []
        return lista

    def baixar_foto(self, file_id):
        return b""


class InstagramFalso:
    def __init__(self):
        self.n = 0

    def publicar(self, url_imagem, legenda=None, story=False):
        self.n += 1
        print(f"   [Instagram simulado] {'STORY' if story else 'POST'} -> {url_imagem}")
        if legenda:
            (SAIDA / "instagram_legenda.txt").write_text(legenda, encoding="utf-8")
        return f"ig{self.n}"


def _imagem_produto(i, pid):
    img = Image.new("RGB", (800, 800), (250, 250, 250))
    d = ImageDraw.Draw(img)
    cor = CORES[i % len(CORES)]
    d.rounded_rectangle((180, 160, 620, 640), radius=60, fill=cor)
    d.ellipse((300, 280, 500, 480), fill=(255, 255, 255))
    caminho = SAIDA / f"produto_{pid}.png"
    img.save(caminho)
    return f"file://{caminho}"


def rodar():
    SAIDA.mkdir(exist_ok=True)
    for f in SAIDA.glob("*"):
        f.unlink()
    random.seed(7)
    config.TELEGRAM_CANAL = config.TELEGRAM_CANAL or "@canal_simulado"
    config.TELEGRAM_ADMIN_CHAT = config.TELEGRAM_ADMIN_CHAT or "123456"
    publicadores.em_silencio = lambda agora=None: False  # na simulação, ignora o horário

    db = MemoriaDB(SAIDA)
    tg = TelegramFalso(SAIDA / "mensagens.txt")
    imagens = {p[0]: _imagem_produto(i, p[0]) for i, p in enumerate(PRODUTOS)}

    # histórico falso: 20 dias atrás os produtos custavam o "preço normal"
    for pid, _, _, _, normal, *_ in PRODUTOS:
        for dias in (25, 20, 15, 10, 5):
            db.registrar_preco(f"shopee:{pid}", normal * random.uniform(0.98, 1.03), agora() - timedelta(days=dias))

    # uma oferta manual do Mercado Livre chegando pelo bot
    tg.mensagens_entrada = [{"update_id": 1, "message": {"chat": {"id": config.TELEGRAM_ADMIN_CHAT},
                             "text": "Cafeteira Expresso Oster 15 Bar\n699,90 > 449,90\nhttps://mercadolivre.com/sec/1AbCdEf"}}]

    print("1) Entrada manual")
    entrada_manual.processar(db, tg)
    print("2) Caçador Shopee")
    cacador_shopee.cacar(db, ShopeeFalsa(imagens), nichos=["simulação"])
    print("3) Filtro")
    filtro.filtrar(db)
    for o in sorted(db.ofertas_.values(), key=lambda o: -(o.get("score") or 0)):
        print(f"   {o['status']:9} score {o.get('score') or 0:6.1f}  {o['nome'][:45]:45}  -> {o.get('motivo')}")
    print("4) Publicador Telegram")
    publicadores.publicar_telegram(db, tg)
    print("5) Fila do WhatsApp")
    publicadores.montar_fila_whatsapp(db, tg)
    print("6) Instagram")
    publicadores.publicar_instagram(db, InstagramFalso())
    print("7) Relatório")
    publicadores.relatorio(db, tg)
    print(f"\nPronto! Veja as artes e as mensagens em: {SAIDA}")
