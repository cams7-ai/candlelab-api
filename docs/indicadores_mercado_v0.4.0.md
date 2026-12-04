# Expansão de indicadores de mercado — 0.4.0

Registro da etapa de indicadores de mercado. A [continuação com osciladores e médias adaptativas](osciladores_risco_v0.4.0.md) atualiza o catálogo para 74 registros e as validações/pendências.

Atualizado em 25/11/2026. Acrescentados **31 registros de cálculo**, elevando o catálogo de **28 para 59 registros**. Permanecem **62 estratégias/componentes** e executores específicos para as **23 fichas**. Versões e resultados anteriores foram preservados. Isso não equivale à conclusão dos 127 indicadores: versões de um cálculo e saídas compartilhadas não são fichas distintas.

Os novos cálculos já podem ser selecionados na análise independente, com parâmetros, seleção de saídas, metadados persistidos, gráficos, histórico e exportação CSV/JSON. Nenhuma estratégia de trading passou a operar com eles automaticamente.

## Correspondência com as fichas do relatório

| Ficha | Registro novo | Convenção implementada |
| --- | --- | --- |
| 001 | `VOLUME_24H@1` | Soma móvel do volume financeiro em moeda de cotação, campo 7 dos klines; janela completa de 24h. |
| 002 | `ADL@1` | Volume ponderado por (2C−H−L)/(H−L), acumulado desde a primeira barra. |
| 008 | `ALMA@1` | Pesos gaussianos, período 20, offset 0,85 e sigma 6 por padrão. |
| 009/010 | `AROON@1` | Up/Down e oscilador; 25 intervalos em 26 barras; empates favorecem o extremo mais recente. |
| 017 | `AWESOME_OSCILLATOR@1` | SMA5−SMA34 de HL2; histograma. |
| 018 | `BALANCE_OF_POWER@1` | (C−O)/(H−L), suavizado por SMA5. |
| 020/055 | `BOLLINGER_METRICS@1` | %B e largura percentual das bandas SMA20/2 desvios populacionais; escalas separadas. |
| 024 | `CMF@1` | Soma do volume ponderado / soma de volume, janela 20. |
| 025 | `CHAIKIN_OSCILLATOR@1` | EMA3−EMA10 da ADL, com EMAs iniciadas no primeiro valor. |
| 027 | `CMO@1` | Saldo de ganhos/perdas, janela 14, primeira variação zero. |
| 034 | `CVD@1` | **Adaptação:** acumulação do delta por agressor, ancorada no primeiro candle do dataset. Não reproduz a classificação intrabar/dia UTC do relatório. |
| 036 | `DPO@1` | Fechamento de floor(período/2)+1 barras atrás − SMA atual; sem centralização retrospectiva. |
| 038 | `DEMA@1` | 2 EMA20−EMA20(EMA20). |
| 040 | `ELDER_FORCE@1` | EMA13 da variação de fechamento × volume; primeira variação zero. |
| 041 | `ENVELOPE@1` | SMA20 e bandas de ±2%; percentual configurável. |
| 045 | `BULL_BEAR_POWER@1` | H−EMA13 e L−EMA13. |
| 050 | `WILLIAMS_R@1` | Maior H/menor L de 14 barras; escala −100 a 0. |
| 062 | `MFI@1` | Fluxo de preço típico × volume por direção do preço típico, janela 14. |
| 069 | `TRIX@1` | Variação percentual da terceira EMA15; sinal EMA9. |
| 070 | `NVI@1` | Base 1.000; atualiza pelo retorno apenas quando o volume diminui. |
| 071 | `NET_VOLUME@1` | Volume com sinal de C−C anterior; empate/primeira barra zero. |
| 073 | `OBV@1` | Acúmulo de Net Volume, iniciado em zero. |
| 075 | `PVO@1` | Diferença percentual das EMAs12/26 do volume, sinal EMA9. |
| 076 | `PERFORMANCE@1` | Retorno simples desde o primeiro fechamento; não é rentabilidade de uma estratégia. |
| 079 | `PVI@1` | Base 1.000; atualiza pelo retorno apenas quando o volume aumenta. |
| 082 | `PPO@1` | Diferença percentual das EMAs12/26 de preço, sinal EMA9. |
| 084 | `PVT@1` | Volume × retorno fracionário, acumulado desde zero. |
| 105 | `SMMA@1` | Semente SMA20 e atualização Wilder. |
| 112 | `TEMA@1` | 3 EMA1−3 EMA2+EMA3, todas com período 20. |
| 116/120 | `TAKER_VOLUME@1` | **Adaptação:** comprador agressor, vendedor negativo e delta do candle agregado. Não reconstrói polaridade ou OHLC intrabar. |
| 119 | `VOLUME@1` | Volume-base atual e SMA20 incluindo o candle atual. A versão antiga de média de volume conserva sua janela própria. |

Os defaults aparecem no catálogo; períodos, pares rápido/lento, sinal e fatores podem ser configurados quando aplicáveis. `fast < slow` é obrigatório. ALMA usa offset em [0,1] e sigma em (0,100]; envelope usa percentual em [0,100]; métricas Bollinger usam desvios de 0,1 a 10. Decimais são strings validadas, sem expoente, com até 24 dígitos e 12 casas.

## Dados, tempo e diferenças explícitas

Volume 24h usa a duração real dos candles: 24 barras em 1h, 288 em 5m ou 1.440 em 1m. Só publica após completar a janela. Não é um dia fixo UTC nem uma soma de 24 barras para qualquer intervalo. Utiliza o volume financeiro informado no kline, conforme o anexo revisado; não estima preço típico × volume-base. Exige duração uniforme e contiguidade, condições já exigidas do dataset.

As fichas revisadas 034, 116 e 120 usam classificação de intrabarras de 1m. `TAKER_VOLUME@1` utiliza o campo de agressor comprador do kline: vendedor = volume-base−comprador, apresentado negativo; delta = 2×comprador−volume-base. `CVD@1` acumula esse delta no dataset, sem reinício diário. São cálculos úteis sobre os dados atuais, com **equivalência parcial**, e não conclusão do pipeline intrabar do relatório. Não produzem delta OHLC, trajetória intrabar, perfil de volume ou estimativas de negócios inexistentes.

Se o campo comprador agressor estiver fora de [0,volume-base], esses dois cálculos rejeitam o dado durante a execução e o worker publica o erro. Outros indicadores não passam a depender desse campo. A ADL de um único par não substitui uma linha de amplitude de múltiplos ativos.

Todos os valores são conhecidos no fechamento. DPO não usa backfill; osciladores de amplitude incluem o candle atual; ALMA não usa dados futuros. NVI/PVI/OBV/PVT/CVD e Performance dependem da âncora inicial do dataset.

## Inicialização e casos degenerados

As EMAs novas usam o primeiro valor como semente; DEMA/TEMA não substituem versões históricas de EMA. TRIX começa com variação ausente e seu sinal é iniciado no primeiro valor válido. Wilder usa semente de janela completa. As fábricas novas e as atualizações usam contexto Decimal50, independentemente da precisão ambiente.

- H=L contribui zero para ADL/CMF, evitando contaminar toda a acumulação. BOP/Williams %R ficam ausentes quando o denominador é zero; a SMA de BOP exige janela válida completa para recuperar.
- CMF fica ausente com soma de volume zero; MFI com fluxo total zero; CMO com movimento total zero; PVO com denominador zero. O sinal exponencial não é atualizado em entradas ausentes.
- Bollinger %B fica ausente com largura zero; a largura percentual de preço constante é zero. %B pode sair de [0,1] e não é artificialmente limitado no gráfico.
- Empates de volume não atualizam NVI/PVI; empates de preço não acrescentam OBV/PVT/Net Volume.
- NVI/PVI rejeitam valores fora de 10^-100 a 10^100 com erro de magnitude, evitando séries cuja serialização cresça sem limite em sequências extremas.

Essas políticas são explícitas em versões novas. Séries degeneradas podem diferir da propagação de NaN dos scripts de referência; não se anuncia paridade integral com todos os indicadores nativos do TradingView.

## Reutilização e legibilidade

`market_components.py` contém modelos de parâmetros e nós de cálculo; `market_registry.py` contém registro e apresentação. A expansão reutiliza `FirstEMA`, janelas, canais, bandas e Wilder. A primitiva de janela recebeu a operação aditiva de soma, conservando os caminhos existentes. O grafo continua compartilhando configurações idênticas e isolando cada execução.

A camada de análise captura unidade, painel, limites e estilo. Médias/envelope usam preço; volume e força usam suas unidades próprias; MFI usa 0–100, Williams −100–0, CMO −100–100, e Aroon Oscillator possui escala separada de Up/Down. A UI é alimentada pelo catálogo e não contém uma segunda implementação das fórmulas.

## Validação

`report_market_reference.json` congela **31 casos de anexos independentes para 29 registros novos**, em 300 candles horários contínuos. Registra os arquivos e SHA-256 do dataset/anexos. Os valores e aquecimentos vêm dos anexos existentes, não dos novos nós. Ausência de valor é comparada exatamente; referências float usam tolerância relativa 1e-9 e absoluta 1e-8 contra Decimal.

Os dois registros por agressor usam testes manuais com deltas conhecidos, precisamente porque os anexos intrabar representam outra metodologia. Há cobertura de causalidade por prefixos, isolamento, precisão ambiente, janelas em minutos, extremos repetidos, zeros, parâmetros inválidos, metadados e HTTP/worker para os 31 registros.

Regressão: **985 testes da API**, **quatro integrações reais** e **219 testes do frontend** aprovados. Os cenários de mercado e integrações foram também executados em uma rodada direcionada de 114 testes.

A extração pode ser reproduzida sem importar os cálculos do CandleLab:

```sh
python scripts/export_market_reference.py --report-root ../candlelab-docs/relatorio_127_indicadores_tradingview --output tests/fixtures/report_market_reference.json
```

Resultados consolidados, reprodução e evidências ficam na [documentação do frontend](../../candlelab-web/docs/). Versão mantida em 0.4.0, sem dependências novas.

## Implementações restantes

Demais fichas dos 127; pipeline intrabar completo para as equivalências parciais; fontes multiativos/derivativos/analistas; composição de ordens/proteções; política financeira uniforme e sessões trimestrais; visualizações geométricas/deslocadas e painéis completos no PDF; grupo completo de Ratings e revisão versionada das divergências já registradas. Seleção de saídas e exportação CSV/JSON continuam disponíveis.
