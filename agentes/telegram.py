"""Cliente mínimo da API de bots do Telegram."""
import requests

from . import config

API = "https://api.telegram.org"


class Telegram:
    def __init__(self, token=None):
        self.token = token or config.TELEGRAM_BOT_TOKEN
        if not self.token:
            raise RuntimeError("Falta TELEGRAM_BOT_TOKEN (crie o bot no @BotFather)")

    def _chamar(self, metodo, dados=None, arquivos=None):
        r = requests.post(f"{API}/bot{self.token}/{metodo}", data=dados, files=arquivos, timeout=60)
        resp = r.json()
        if not resp.get("ok"):
            raise RuntimeError(f"Telegram {metodo}: {resp.get('description')}")
        return resp["result"]

    def texto(self, chat, texto, html=True, preview=False):
        return self._chamar("sendMessage", {
            "chat_id": chat, "text": texto, "parse_mode": "HTML" if html else "",
            "disable_web_page_preview": not preview,
        })

    def foto(self, chat, imagem_bytes, legenda, html=True):
        return self._chamar("sendPhoto", {
            "chat_id": chat, "caption": legenda[:1024], "parse_mode": "HTML" if html else "",
        }, arquivos={"photo": ("oferta.jpg", imagem_bytes, "image/jpeg")})

    def atualizacoes(self, offset=None):
        dados = {"timeout": 0, "allowed_updates": '["message"]'}
        if offset:
            dados["offset"] = offset
        return self._chamar("getUpdates", dados)

    def baixar_foto(self, file_id):
        info = self._chamar("getFile", {"file_id": file_id})
        r = requests.get(f"{API}/file/bot{self.token}/{info['file_path']}", timeout=60)
        r.raise_for_status()
        return r.content
