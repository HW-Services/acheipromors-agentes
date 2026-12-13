# Agentes do acheipromors

Sistema de agentes que caça ofertas, separa as promoções de verdade e publica no Telegram, no Instagram e numa fila pronta para o WhatsApp. Roda de graça no GitHub Actions, sem o seu PC ligado.

## Os agentes

| Agente | Arquivo | O que faz | Quando roda (Brasília) |
|---|---|---|---|
| Entrada manual | `agentes/entrada_manual.py` | Lê as ofertas que você manda para o bot (Mercado Livre, Amazon, qualquer loja) | De hora em hora, 7h–22h |
| Caçador Shopee | `agentes/cacador_shopee.py` | Busca ofertas pela Open API de Afiliados, já com o seu link | De hora em hora, 7h–22h |
| Filtro | `agentes/filtro.py` | Compara com o histórico de 30 dias, rejeita desconto maquiado, nota baixa e pouca venda, e dá um score | De hora em hora |
| Designer | `agentes/designer.py` | Gera a arte do post (1080×1350) e do story (1080×1920) | Quando publica |
| Publicador Telegram | `agentes/publicadores.py` | Posta até 4 ofertas por hora no canal | De hora em hora |
| Publicador Instagram | `agentes/publicadores.py` | Posta a melhor oferta (post + story), até 5 por dia | 9h, 12h, 15h, 18h, 21h |
| Fila do WhatsApp | `agentes/publicadores.py` | Manda as 6 melhores no seu chat do bot para você encaminhar ao grupo | 7h, 12h, 19h |
| Relatório | `agentes/publicadores.py` | Resumo do dia + comissões da Shopee | 22h37 |

Nada é publicado entre 23h e 7h.

## Testar sem configurar nada

```bash
pip install -r requirements.txt
python main.py simular
```

As artes e as mensagens simuladas aparecem na pasta `saida/`.

## Colocar no ar

1. Crie um repositório **privado** no GitHub e suba esta pasta.
2. Em *Settings › Secrets and variables › Actions*, cadastre cada variável do `.env.exemplo` como Secret.
3. Em *Actions*, ative os workflows e rode `agentes-acheipromors` manualmente uma vez (modo `ciclo`).

As tabelas `promo_*` e o bucket `promo-artes` já foram criados no seu Supabase.

## Ajustes

- Nichos que o caçador procura: `nichos.json`.
- Rigor do filtro e ritmo das publicações: variáveis opcionais no `.env.exemplo`.
- Cores e layout das artes: topo de `agentes/designer.py`.

Os nomes dos campos da Shopee seguem a documentação da Open API (`productOfferV2`). Se a Shopee mudar algum campo, o ajuste é em `QUERY_OFERTAS` e `normalizar()` no caçador.
