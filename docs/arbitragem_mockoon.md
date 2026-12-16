# Fonte de Arbitragem — Binance + OKX e Mockoon

Em **Novo processamento → ARBITRAGE@1 → Fonte de BTCUSDT → Carregar fonte → Consultar fonte**, escolha:

- **Binance + OKX oficiais · Spot**: mercado A na Binance e mercado B na OKX, ambos reais, sem chave de API. A coleta usa BTCUSDT/BTC-USDT para BTC/USDT. Não aplica deslocamentos artificiais de preço.
- **Demonstração — Mockoon Arbitragem 08**: mercados A e B sintéticos, com as 66 observações de `arbitragem-data-03.json`. Preserva as datas e os preços do exemplo 08.

A aba **Enviar JSON** e a biblioteca de fontes salvas continuam disponíveis. Carregar uma fonte seleciona o snapshot; **Iniciar processamento** é uma ação posterior.

## Reproduzir o exemplo 08

Na raiz de `candlelab-docs`, inicie o Mockoon CLI 9 ou superior:

```bash
mockoon-cli start \
  --data docs/mockoon/arbitragem.json \
  --disable-log-to-file \
  --disable-admin-api
```

O ambiente usa `127.0.0.1:3004`, separado do Scalping na porta 3003. Configure o processo da API e reinicie-o:

```dotenv
CANDLELAB_ARBITRAGE_MOCK_REST_URL=http://127.0.0.1:3004
CANDLELAB_ARBITRAGE_MOCK_WS_URL=ws://127.0.0.1:3004
```

Em contêineres, use o host do Mockoon acessível pela API. Importe `tutorial_estrategias_cripto_candles/data/arbitragem-binance-klines.json` como BTCUSDT/1h. Use capital inicial de **1000 USDT**, taxa de **0.001** por perna, passo de quantidade **0.000001**, `min_edge_bps="1"` e `transfer_rate="0"`.

No modal, escolha a demonstração e clique em **Iniciar coleta (3 minutos)**. O replay é acelerado: calcula as 66 aberturas com relógio simulado, sem aguardar três minutos nem deslocar timestamps. Após a cobertura chegar a **66 de 66**, clique em **Carregar observações coletadas** e inicie o processamento.

O resultado de referência é **uma operação completa**, com compra a **94914.25 USDT** e venda a **95244.25 USDT** em **13/01/2026 02:00 UTC**, quantidade de **0.01 BTC**, taxas totais de **1.901585 USDT** e lucro de **1.398415 USDT**. O retorno sobre o valor aplicado, incluindo a taxa de compra, é aproximadamente **0.1472%**, arredondado para **+0.15%** na ilustração. O retorno sobre os 1000 USDT da carteira é **0.1398415%**, porque parte do caixa permanece sem aplicação.

O arquivo `arbitragem-data-03.json` delimita a oportunidade que reproduz a operação ilustrada. Os arquivos `01` e `02` mantêm spread positivo durante toda a série e não são a referência desse replay. As ofertas que originam o sinal e as ofertas da abertura seguinte permitem a revalidação exigida pelo motor.

## Contrato HTTP e WebSocket do mock

`GET /v1/mock-info` anuncia `synthetic=true`, `ARBITRAGE_REPLAY@1`, `ARBITRAGE_08`, as 66 aberturas e o SHA-256 do snapshot de referência. Cada mercado possui:

| Mercado | HTTP | WebSocket |
| --- | --- | --- |
| A | `/a/api/v3/depth`, `/a/api/v3/ticker/bookTicker` | `/a/ws/btcusdt@depth`, `/a/ws/btcusdt@bookTicker` |
| B | `/b/api/v3/depth`, `/b/api/v3/ticker/bookTicker` | `/b/ws/btcusdt@depth`, `/b/ws/btcusdt@bookTicker` |

As requisições HTTP incluem `symbol=BTCUSDT`, `openTime` e `sha256`. As conexões WebSocket incluem `symbol=BTCUSDT`, `replay=ARBITRAGE_08` e `sha256` na query, além do cabeçalho `Content-Type: application/json`. Os streams operam no modo conversacional do Mockoon: o coletor envia `{"open_time_ms":1768176000000}` e recebe o evento correspondente. É um protocolo explícito de replay, não um stream de mercado ao vivo.

O coletor reconstrói os dois livros, verifica preços, quantidades, timestamps e identificadores entre HTTP e WebSocket e calcula `capacity_base` como a menor quantidade disponível nos melhores bids/asks de ambos os mercados. Compara o hash das 66 observações calculadas com o manifesto antes de publicar cobertura. Manifestos inválidos ou divergências de transporte não disponibilizam uma série parcialmente validada. Os campos enviados ao motor são `open_time_ms`, `bid`, `ask`, `bid_b`, `ask_b` e `capacity_base`.

O ambiente é autocontido. Para regenerá-lo a partir do arquivo de referência:

```bash
python scripts/build-arbitrage-mockoon.py
```

## Coleta oficial e cobertura

A Binance fornece o bootstrap HTTP em `/api/v3/depth` e `/api/v3/ticker/bookTicker`, seguido dos streams `depth` e `bookTicker`. A OKX fornece `/api/v5/market/books?instId=BTC-USDT&sz=5` e o canal público WebSocket `books5`, com snapshots completos. Referências: [API Binance Spot](https://developers.binance.com/docs/binance-spot-api-docs/rest-api/market-data-endpoints), [streams Binance](https://developers.binance.com/docs/binance-spot-api-docs/web-socket-streams) e [API OKX](https://www.okx.com/docs-v5/en/#order-book-trading-market-data-ws-order-book-channel).

A coleta oficial registra as próximas aberturas de minuto por até três minutos e pode servir datasets de 1m, 5m ou 1h cujas aberturas já estejam cobertas. Exige quotes disponíveis na abertura, com idade máxima de dois segundos e diferença de até um segundo entre mercados. Não preenche lacunas nem recupera livros históricos. Não há garantia de oportunidade ou de lucro nos mercados reais, e o processamento continua sendo uma simulação sem envio de ordens.

As observações de Arbitragem e Scalping ficam em coleções separadas; as fontes oficiais e simuladas têm identidades distintas. Uma coleta mock não cobre uma sessão na opção oficial. A proveniência registra mercados, método, dataset, hash e replay, quando aplicável.

## Rotas da API

| Rota | Uso |
| --- | --- |
| `GET /api/v1/external-sources/arbitrage/collection?symbol=BTCUSDT&mode=official` | Estado da coleta |
| `POST /api/v1/external-sources/arbitrage/collection` | Iniciar com `symbol`, `mode` e `duration_seconds` (120–3600, padrão 180) |
| `POST /api/v1/external-sources/arbitrage/collection/stop` | Interromper com `symbol` e `mode` |
| `GET /api/v1/external-sources/arbitrage/coverage?dataset_id=ID&mode=mock` | Cobertura exata da sessão |
| `POST /api/v1/external-sources/arbitrage/spot` | Publicar a fonte com `dataset_id` e `mode`, após cobertura completa |

`mode` aceita `official` ou `mock`. Falta de cobertura retorna 422. O snapshot da biblioteca é enviado em `parameters.auxiliary_json`.

## Validação integrada

Com as dependências da API instaladas e o Mockoon CLI disponível, execute na raiz de `candlelab-docs`:

```bash
../candlelab-api/.venv/bin/python -m pytest scripts/test_arbitrage_mockoon.py -q
```

O teste inicia um Mockoon real em porta temporária e usa MongoDB em memória. Verifica as 66 observações, o resultado do motor, repetição sem duplicatas, isolamento da fonte oficial, manifesto inválido e divergência no último evento WebSocket sem publicação parcial.
