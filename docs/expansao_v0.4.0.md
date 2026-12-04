# Estado atual

Estado atual: [fechamento das pendências 0.4.0](fechamento_pendencias_v0.4.0.md).

Veja a [entrega consolidada](entrega_consolidada_v0.4.0.md). As contagens e pendências abaixo são históricas.

# Expansão 0.4.0 — indicadores e estratégias do relatório

Registro histórico desta etapa. O [estado atual com análise independente e exportação de séries](saidas_exportacao_v0.4.0.md) substitui as contagens e pendências abaixo.

Registro histórico da primeira etapa (51 itens/24 cálculos). A [continuação com ordens stop](ordens_stop_v0.4.0.md) atualiza o catálogo para 58 itens/25 cálculos e a lista de pendências.

Data: 24/11/2026. Primeira etapa da expansão solicitada após a 0.4.0. Esta entrega acrescenta cálculos e estratégias executáveis, mas **não conclui os 127 indicadores nem as 23 estratégias completas**.

## Entregue

- Catálogo técnico: **24 cálculos**, com 14 registros novos; não se deve interpretar essa contagem como 24 fichas distintas do relatório de 127.
- Catálogo de estratégias/componentes: **51 itens**, preservando os 39 anteriores e acrescentando 12 IDs `TV_*@1`.
- As opções novas funcionam na API/worker, em configurações salvas e nas combinações livres compatíveis. A interface lê parâmetros e metadados do catálogo; o demo recebeu snapshots dos contratos.
- Aplicação e OpenAPI passam a 0.4.0; prefixo HTTP `/api/v1` e contrato do catálogo `INDICATORS@1` permanecem iguais. Nenhuma dependência foi adicionada.

## Novos cálculos

| ID                | Semântica                                                                                                                                          |
| ----------------- | -------------------------------------------------------------------------------------------------------------------------------------------------- |
| `EMA@2`           | Inicializa no primeiro fechamento, sem alterar `EMA@1` com semente SMA.                                                                            |
| `ATR@2`           | Wilder inclui o primeiro True Range como H−L. O ATR anterior continua disponível em `VOLATILITY@1`.                                                |
| `MACD@2`          | EMAs inicializadas na primeira observação, parâmetros rápido/lento/sinal e histograma explícito.                                                   |
| `WMA@1`           | Pesos lineares, maior peso para a observação mais recente.                                                                                         |
| `HMA@1`           | Hull com metade inteira do período e raiz quadrada inteira.                                                                                        |
| `VWMA@1`          | Fechamento ponderado pelo volume da janela; volume total zero produz `null`.                                                                       |
| `CCI@1`           | Preço típico, média e desvio absoluto médio; desvio zero produz `null`.                                                                            |
| `DONCHIAN@2`      | Inclui o candle atual; `DONCHIAN@1` continua usando somente os anteriores.                                                                         |
| `STOCHASTIC@1`    | %K bruto, SMA de K e SMA de D; amplitude zero produz `null`.                                                                                       |
| `KELTNER@1`       | EMA com primeira observação e ATR Wilder; períodos e multiplicador configuráveis.                                                                  |
| `SUPERTREND@1`    | Continuidade recursiva das bandas e estado inicial baixista quando o ATR fica disponível.                                                          |
| `PARABOLIC_SAR@1` | Semente inicial comprada, aceleração configurável e limite pelos dois extremos anteriores.                                                         |
| `PIVOTS@1`        | Pivôs confirmados após as barras da direita, com empate permitido. Retorna o horário do extremo, mas publica o resultado no candle de confirmação. |
| `MOMENTUM@1`      | Diferença absoluta para o fechamento anterior à janela e aceleração dessa diferença.                                                               |

`extended.py` contém somente estado causal e cálculos Decimal. Os consumidores continuam usando o grafo por execução para compartilhar nós compatíveis. Uma configuração diferente ou política de inicialização diferente não reaproveita o mesmo estado.

Os relatórios têm configurações diferentes para alguns cálculos. Keltner das 23 estratégias usa EMA20/ATR10 × 1,5; a ficha 052 dos 127 indicadores usa EMA20/ATR14 × 2. Ambos são atendidos por parâmetros explícitos, sem tratar os dois padrões como iguais. Momentum da ficha 061 usa período 10; a estratégia documental 10 usa 12 e ainda requer ordens stop.

## Novas estratégias executáveis

| Ficha | ID                         | Regra central                                                                                                      |
| ----- | -------------------------- | ------------------------------------------------------------------------------------------------------------------ |
| 05    | `TV_CONSECUTIVE_UP_DOWN@1` | Sequência de altas/baixas do fechamento; igualdade reinicia contagem.                                              |
| 07    | `TV_INSIDE_BAR@1`          | Inside estrito, direção pela cor do corpo.                                                                         |
| 08    | `TV_KELTNER@1`             | Cruzamento para fora das bandas superior/inferior.                                                                 |
| 09    | `TV_MACD@1`                | Cruzamento do histograma por zero, sem a saída extra por desaceleração do tutorial.                                |
| 11    | `TV_MA_CONFIRMATION@1`     | Três fechamentos do mesmo lado da SMA9 por padrão.                                                                 |
| 12    | `TV_OUTSIDE_BAR@1`         | Outside estrito, direção pela cor do corpo.                                                                        |
| 13    | `TV_PARABOLIC_SAR@1`       | Mudança de lado do fechamento contra SAR; adaptação de mercado do relatório.                                       |
| 14    | `TV_PIVOT_EXTENSION@1`     | Fundo/topo confirmado gera compra/venda; nunca retroage a decisão. Confirmações simultâneas seguem a posição real. |
| 18    | `TV_RSI@1`                 | RSI Wilder cruza acima de 30/abaixo de 70 por padrão.                                                              |
| 19    | `TV_STOCHASTIC_SLOW@1`     | K cruza D em sobrevenda/sobrecompra, com limites estritos.                                                         |
| 20    | `TV_SUPERTREND@1`          | Mudança de estado confirmada no fechamento.                                                                        |
| 22    | `TV_TWO_MA_CROSS@1`        | Cruzamento SMA9/18 por padrão.                                                                                     |

`report_strategies.py` separa parâmetros, dependências declarativas e funções de sinal. O coordenador comum aquece todos os indicadores e o estado desde o primeiro candle. `warmup_bars` padrão é 240; pode ser alterado explicitamente e não elimina o aquecimento próprio de cada fórmula.

Os IDs novos são separados dos históricos: `TV_MACD@1` não muda `MACD_SIGNAL@1`; `TV_RSI@1` não troca a configuração de runs antigas. A ausência de stop percentual implícito nos novos sinais é intencional. Regras de stop que não existam no motor não são simuladas como ordens a mercado.

## Política de execução e limites

As novas estratégias usam o motor atual de mercado, `CANDLELAB_ENGINE@1` / `NEXT_OPEN_ALL_IN_KEEP_OPEN@1`, registrado explicitamente no snapshot da run. Uma decisão confirmada no fechamento pode preencher na abertura seguinte; a carteira é long-only, com alocação do caixa conforme o motor existente, taxa da sessão e passo do instrumento. Combinações livres continuam com sua própria política `SAME_CLOSE_VOTES_NEXT_OPEN@1`.

Não se anuncia igualdade financeira com o pacote documental: ele usa, entre outras hipóteses, alocação de 95%, slippage de 0,05%, tick/passo específicos, encerramento no fim da sessão, tratamento de lacunas e busca trimestral. Esses recursos não foram adicionados nesta etapa. Os cálculos e sinais novos não autorizam negociação real.

O frontend compartilha o painel de K e D entre 0 e 100 e mostra os limiares uma única vez por painel. MACD inclui histograma no painel das linhas. Nenhuma dessas apresentações depende de adivinhar o nome da série.

## Validação

- **621 testes da API passaram**, três integrações desmarcadas na suíte usual e executadas separadamente.
- **Três integrações reais passaram** com MongoDB e Redis, incluindo worker e persistência.
- **198 testes do frontend passaram**; dois live da 0.4.0 permanecem opt-in e ignorados por padrão.
- Doze cálculos foram comparados, barra a barra em 300 candles, com snapshots independentes dos anexos do relatório de 127. Nulls/aquecimento são comparados exatamente; valores de referência float usam tolerância relativa `1e-9` e absoluta `1e-8` contra Decimal.
- A fixture `report_indicator_reference.json` registra arquivo e SHA-256 de cada anexo de origem; ela não é gerada pelos novos calculadores. Não foram regenerados os 110 hashes históricos para aceitar diferenças.
- Novos testes cobrem padrões estritos, sequência com igualdade, confirmação causal de pivôs, pivôs simultâneos, parâmetros máximos, divisão por zero, versões de inicialização, composição, metadados e snapshot HTTP/worker.
- Chrome real: fluxos `TV_STOCHASTIC_SLOW@1` e `TV_MACD@1` executados com 865 candles via interface, API/worker reais, recarga, política persistida, 865 pontos por run, zoom, troca pelo teclado e viewports de 1440 e 390 px.
- Ruff, TypeScript, Prettier, `uv lock --check --offline` e builds conectado/demo aprovados.

Os ensaios HTTP/browser usaram banco temporário exclusivo e anexo local; não autenticaram a procedência desse anexo na exchange. Os processos de teste foram encerrados e somente esse banco foi removido; não houve alteração do banco principal ou flush de Redis.

## Ainda falta na expansão

As fichas **01, 02, 03, 04, 06, 10, 15, 16, 17, 21 e 23** ainda não têm executor específico completo nesta entrega:

- Bar up/down com limite patrimonial diário UTC.
- Bollinger e Bollinger Directed com ordens stop nas bandas e saída específica.
- Channel Breakout, Momentum, Pivot Reversal, Price Channel e Volatility Expansion com ordens stop e suas regras de validade/reativação.
- Greedy com pirâmide, orçamento por adição, limites diários e TP/SL em ticks.
- ADX Breakout com DMI/ADX e caixa causal da adaptação documental.
- Technical Ratings com todos os 15 componentes e sua proteção ATR/trailing.

Também faltam os demais indicadores, análise independente com seleção de indicadores, fontes multiativos/intrabarras/derivativos, agregações e visualizações geométricas/deslocadas. Itens como consenso de analistas ou open interest exigem fonte apropriada; não serão substituídos por números fabricados a partir do OHLCV Spot.

Prioridade técnica seguinte: contrato versionado de ordens stop e de proteção, com testes de gaps, toque intrabar, expiração e prioridade; depois os executores que dependem desse contrato. As versões históricas devem continuar reproduzíveis.

## Manutenção dos snapshots demo

A fonte de verdade é o catálogo da API. Para atualizar a cópia do frontend:

```bash
.venv/bin/python scripts/export_report_demo_catalog.py \
  --output ../candlelab-web/src/mocks/reportCatalog.ts
```

Depois formatar o arquivo com o Prettier do frontend. O modo demo permanece ilustrativo e não calcula os indicadores novos nem um motor financeiro no navegador.
