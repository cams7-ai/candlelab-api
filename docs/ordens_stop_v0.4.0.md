# Ordens stop e sete estratégias adicionais — 0.4.0

Registro histórico desta etapa. O [estado atual com análise independente e exportação de séries](saidas_exportacao_v0.4.0.md) substitui as contagens e pendências abaixo.

Data: 24/11/2026. Continuação da expansão, preservando as versões anteriores. O catálogo passa a **58 estratégias/componentes** e **25 cálculos técnicos**. Das 23 fichas, 19 agora têm executores específicos; isso não implica paridade financeira completa com o backtest documental nem conclusão dos 127 indicadores.

## Contrato e execução

`domain/stop_orders.py` declara `STOP_NEXT_BAR@1`. Cada intenção contém gatilho positivo/finito, abertura temporal exata da barra elegível e, quando aplicável, um gatilho oposto usado para resolver ambiguidade. Propriedades desconhecidas, tipos inválidos e níveis não positivos são rejeitados. `OrderIntent` histórico continua rejeitando `stop_price`; o suporte novo não transforma ordens desconhecidas em mercado.

As runs novas usam snapshots `CANDLELAB_ENGINE@3`, `NEXT_BAR_STOP_ALL_IN_KEEP_OPEN@1` e `order_contract=STOP_NEXT_BAR@1`. O coordenador financeiro existente é reaproveitado; os IDs anteriores conservam suas políticas e resultados.

| Caso                     | Regra                                                                                                                                                                                 |
| ------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Ativação                 | O fechamento arma a ordem somente para a próxima abertura temporal prevista. Não há execução na barra que gerou o sinal.                                                              |
| Compra                   | Se H alcançar o gatilho, preço-base `max(abertura, gatilho)`.                                                                                                                         |
| Saída                    | Se L alcançar o gatilho, preço-base `min(abertura, gatilho)`.                                                                                                                         |
| Gap                      | Usa a abertura; não oferece um preço de gatilho melhor que o mercado de abertura.                                                                                                     |
| Toque posterior          | Usa o gatilho. O OHLCV não informa o instante exato do toque.                                                                                                                         |
| Não atingido             | Registra `STOP_NOT_TOUCHED` no fechamento e descarta a intenção. O próximo fechamento pode armar outra.                                                                               |
| Próxima barra ausente    | Registra `STOP_ORDER_EXPIRED`; não transfere a ordem para uma barra posterior à lacuna. Isso não substitui a política de liquidação/reinicialização de lacunas do pacote documental.  |
| Dois gatilhos alcançados | Em caixa, ignora a compra por ambiguidade; comprado, executa apenas a saída. A regra conservadora também se aplica à compra com gap se ambos os níveis estiverem no alcance da barra. |
| Reentrada                | No máximo um preenchimento por barra. Uma saída não autoriza recompra na mesma barra.                                                                                                 |
| Fim do dataset           | A intenção final recebe `NO_FUTURE_BAR`; não há preenchimento fabricado nem liquidação final automática.                                                                              |

`time_resolution=OPEN` identifica preenchimento na abertura. `INTRABAR_UNKNOWN` identifica toque posterior: `occurred_at_ms` usa o fechamento como instante em que o resultado fica confirmado, não como horário real do negócio. Os eventos novos preservam `order_type`, `trigger_price`, `opposing_trigger_price` quando existe e `valid_open_time_ms`. Esses campos opcionais não são acrescentados aos eventos antigos quando ausentes.

O histórico e o PDF compartilham `eventPresentation.ts` para informar gatilho, validade e incerteza intrabar. O gráfico continua ancorando os marcadores no candle, sem fabricar precisão temporal.

## Estratégias acrescentadas

| Ficha | ID                             | Regra                                                                                                                                                              |
| ----- | ------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 02    | `TV_BOLLINGER_STOP@1`          | Recuperação acima da banda inferior arma compra na banda; cruzamento abaixo da superior arma saída nela. Sem alvo na média, ADX ou stop percentual implícito.      |
| 03    | `TV_BOLLINGER_DIRECTED_STOP@1` | Mesma execução da 02, com direção comprada `1`. Outras direções são rejeitadas nesta adaptação Spot.                                                               |
| 04    | `TV_CHANNEL_BREAKOUT@1`        | Máxima/mínima de cinco barras, com acréscimo/subtração de 0,01 por padrão.                                                                                         |
| 10    | `TV_MOMENTUM_STOP@1`           | Momentum absoluto de 12 barras e aceleração concordam no sinal; compra em H+tick e saída em L−tick.                                                                |
| 15    | `TV_PIVOT_REVERSAL@1`          | Pivô alto confirmado arma compra +tick; baixo confirmado arma saída −tick. Níveis persistem, mas as intenções são renovadas por barra, uma ativação por pivô/lado. |
| 16    | `TV_PRICE_CHANNEL@1`           | Máxima/mínima de 20 barras, sem tick adicional por padrão.                                                                                                         |
| 23    | `TV_VOLATILITY_EXPANSION@1`    | Fechamento ± 0,75 × SMA(True Range, 5), sem exigir rompimento pelo fechamento.                                                                                     |

`report_stop_strategies.py` separa parâmetros, dependências, planos de gatilho e estado. Indicadores e pivôs são aquecidos desde o primeiro candle, mesmo antes de autorizar ordens. Com `warmup_bars=240`, a primeira ordem pode ser armada no fechamento da barra de índice 239 e preencher na barra 240; não há fill antes desse ponto. As estratégias de mercado já publicadas não tiveram seu aquecimento alterado.

Pivôs são usados somente após confirmação. Uma intenção expirada não consome o pivô de compra. Um novo pivô, inclusive com preço igual, pode renovar a ativação. A regra documental que consome um nível de venda tocado mesmo em caixa é observada depois da barra, sem modificar decisões anteriores.

`TRUE_RANGE_MEAN@1` é o cálculo novo: SMA do True Range, incluindo H−L da primeira barra. Não substitui ATR Wilder ou os cálculos históricos. As janelas são contadas em barras do intervalo selecionado.

## Configurações e combinações

As sete opções aparecem no catálogo da API e do demo, podem ser executadas diretamente e salvas como configuração individual. **Não entram em combinações livres por votos**: esse executor ainda não resolve ordens stop conflitantes. API e demo publicam `combinable=false` e rejeitam sua inclusão em grupos, em vez de descartar o gatilho ou convertê-lo em mercado.

## Validação

- **681 testes da API passaram**, incluindo os 110 hashes históricos inalterados.
- **Três integrações reais passaram** com MongoDB e Redis, worker, persistência, concorrência e cache.
- **201 testes do frontend passaram**; dois live da etapa anterior continuam opt-in e ignorados por padrão.
- Os sete executores reproduzem **137 preenchimentos** dos anexos independentes do relatório: índice da barra, lado e preço-base antes do slippage documental. Não foram comparados como equivalentes os tamanhos/retornos, que usam outra política financeira.
- A fixture conserva 491 candles contínuos e válidos do início do histórico. O prefixo termina antes da primeira barra cujo fechamento no arquivo histórico difere do esperado em 1 ms e antes de lacunas; nenhum timestamp foi corrigido artificialmente. Cada caso registra arquivo e SHA-256 do anexo de ordens de origem.
- Testes próprios verificam gap, toque, dois níveis na mesma barra, expiração temporal, falta de barra futura, quantidade zero, conciliação do ledger, primeira execução após aquecimento, retenção dos pivôs, validação estrita e transporte dos campos opcionais por HTTP/worker.
- Chrome real: Channel Breakout e Bollinger executados via interface com 865 candles, API/worker reais, recarga, snapshots da política, gráficos em desktop/celular, histórico e download de PDF. O cenário Channel contém toque intrabar; Bollinger contém preenchimento na abertura. A verificação não supõe que toda ordem stop preencha no mesmo tipo de instante.
- Ruff, TypeScript, Prettier e builds conectado/demo aprovados. Não foram acrescentadas dependências ou alterada a versão 0.4.0.

As evidências e o roteiro de navegador ficam na [documentação do frontend](../../candlelab-web/docs/). Os ensaios usaram banco temporário exclusivo, posteriormente removido após encerrar os processos de teste. O banco principal e os serviços Docker existentes foram preservados; não houve flush do Redis ou envio de ordens a exchanges.

## Implementações ainda pendentes

Restam os executores específicos das fichas **01 — Bar up/down com limite diário**, **06 — Greedy**, **17 — ADX Breakout** e **21 — Technical Ratings**.

Ainda faltam pirâmide, TP/SL e prioridades de proteção intrabar, orçamento por adição, limites diários, DMI/ADX e caixa da adaptação 17, todos os componentes e a proteção ATR/trailing da ficha 21, composição de ordens stop, demais indicadores, análise independente e fontes/visualizações adicionais.

A execução atual mantém alocação, taxas, passo de quantidade e posição final do motor da aplicação. Não implementa as hipóteses de 95% de alocação, slippage de 0,05%, mínimo nocional, encerramentos forçados e sessões trimestrais do pacote documental. Não se anuncia igualdade integral com TradingView ou rentabilidade.
