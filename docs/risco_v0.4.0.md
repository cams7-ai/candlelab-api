# Estratégias finais e execução de risco — 0.4.0

Registro da etapa de risco. A [continuação com análise independente e exportação](saidas_exportacao_v0.4.0.md) atualiza a lista de pendências e validações.

Atualização: 24/11/2026. O catálogo contém **62 estratégias/componentes**, dos quais **23 são executores específicos das fichas do relatório**, e **28 registros de cálculo**. Versões de um mesmo cálculo contam separadamente; 28 não significa 28 fichas distintas dos 127 indicadores. A versão permanece 0.4.0.

## Executores acrescentados

| Ficha | ID | Regra e estado implementados | Execução |
| --- | --- | --- | --- |
| 01 | `TV_BAR_UP_DOWN@1` | Compra com C>O e O>C anterior; saída na condição inversa. Limite de perda em relação ao pico patrimonial diário UTC, bloqueio de entradas e saída agendada. | Motor 4 |
| 06 | `TV_GREEDY@1` | Gap acima da máxima anterior inicia compra; candle verde enquanto comprado permite adição; gap abaixo da mínima anterior vende. Orçamento por entrada, pirâmide, limites e TP/SL em ticks. | Motor 4 |
| 17 | `TV_ADX_BREAKOUT@1` | DMI/ADX, contagem de consolidação e caixa persistente. Cruzamento da borda conhecida antes do candle; atualização da caixa só vale na próxima barra. | Motor 1, mercado existente |
| 21 | `TV_TECHNICAL_RATINGS@1` | Grupo de 15 votos de médias; limiares de rating, ATR congelado na entrada, stop fixo e trailing causal. | Motor 4 |

Os outros 19 executores conservam suas regras e políticas anteriores. As novas estratégias usam aquecimento de 240 barras por padrão; o primeiro preenchimento possível ocorre na barra de índice 240, respeitado o aquecimento dos indicadores. ADX Breakout aceita composição de votos. As outras três podem ser cadastradas como estratégia individual, mas não como membros de uma composição: seu estado de carteira não pode ser substituído por votos independentes.

## Organização do código

- `indicators/report_components.py`: DMI/ADX, Ichimoku causal e rating de médias reutilizáveis no grafo.
- `report_final_strategies.py`: parâmetros validados, dependências, sinais e metadados; não contém lançamentos financeiros.
- `portfolio.py`: compras, adições, saída integral, taxas, saldo, custo, resultado, drawdown e ledger conciliado.
- `protected_engine.py`: agenda temporal, limite diário, orçamento e prioridades das proteções.
- `service.py`: snapshot da política efetiva, preservado no processamento e usado pelo worker.

Não foram acrescentadas dependências. Os motores históricos não foram migrados para a nova carteira. O catálogo de demonstração é gerado do registro da API pelo script existente, agora incluindo as quatro fichas.

## Contrato `REPORT_MARKET_RISK@1`

O snapshot identifica `CANDLELAB_ENGINE@4`, contrato e política `REPORT_MARKET_RISK@1`. Defaults de custo: slippage adverso de **5 bps (0,05%)**, compra mínima de **5 USDT**, manutenção da posição final. Taxa e passo de quantidade continuam vindo da sessão/instrumento e ficam no snapshot; o tick configurável da proteção não substitui os filtros reais de uma exchange.

Bar up/down e Ratings alocam **95% do caixa disponível** por entrada. Greedy usa **10% do caixa inicial por adição**, limitado ao caixa atual, até **100 entradas por posição**. O limite diário padrão de **5 preenchimentos** conta compras e vendas; impede compras adicionais, mas não impede uma saída de proteção. Parâmetros monetários são strings decimais normalizadas, com limites e validação estrita; contadores rejeitam booleanos e frações.

Sinais de mercado conhecidos no fechamento só executam na abertura seguinte prevista. Gaps de abertura aplicam slippage sobre o preço de referência. Uma agenda sem a próxima barra esperada expira. Não há venda a descoberto. A opção `end_policy=liquidate` encerra no último fechamento com custo e resolução `CLOSE`; `keep_open` é o padrão. Isso é explícito e não altera silenciosamente processamentos anteriores.

### Prioridade de proteção

1. Stop de posição existente ultrapassado na abertura.
2. Saída de mercado já agendada, inclusive por perda diária.
3. Stop tocado durante a barra.
4. Alvo de lucro, caso o stop não tenha sido alcançado.

Se stop e alvo existentes forem tocados, prevalece o stop. Não se infere o caminho do preço dentro do OHLC. Uma saída de proteção impede reentrada no mesmo candle. Após nova compra/adição, o stop adverso calculado pode preencher nesse candle; um alvo novo só passa a valer na próxima barra. Um alvo anterior que não mudou conserva sua validade. O trailing usa a máxima conhecida no fechamento, sem executar retroativamente nessa mesma barra.

O stop e o alvo de Greedy usam o preço médio efetivo, sem incluir taxas no preço médio de referência; o custo contábil inclui taxas. O ATR de Ratings é o conhecido no sinal anterior à entrada, permanece congelado enquanto a posição existe e determina stop, ativação e distância do trailing. A perda diária é observada nos fechamentos, em relação ao pico diário; ao atingir o limite de 1% padrão, bloqueia compras e agenda venda na próxima abertura. O dia UTC reinicia os contadores, mas preserva uma saída que já estava agendada.

As ordens de proteção possuem sinais próprios, nível e início de validade. Substituições e cancelamentos deixam eventos auditáveis. Um sinal recebe exatamente um preenchimento ou descarte. `PROTECTIVE_STOP@1` e `TAKE_PROFIT@1` distinguem as proteções no histórico. Preenchimentos intrabar usam `INTRABAR_UNKNOWN`: o horário de fechamento indica a disponibilidade da confirmação, não um instante de execução conhecido.

## Cálculos e divergências explícitas

- `DMI@1`: TR da primeira barra incluído, DM inicial zero e suavização Wilder com semente completa. Denominadores nulos produzem valores ausentes; as janelas válidas podem reiniciar. Esse tratamento de séries degeneradas não promete reproduzir propagação indefinida de NaN dos anexos.
- `ICHIMOKU@1`: conversão 9, base 26 e span 52 por padrão, sem deslocamento gráfico. Implementa valores causais, sem nuvem projetada ou Chikou visual.
- `TECHNICAL_RATINGS_MA@1`: 12 votos SMA/EMA nos períodos 10, 20, 30, 50, 100 e 200; HMA9, VWMA20 e voto Ichimoku. Aguarda os 15 valores disponíveis e divide por 15.
- A regra Ichimoku foi preservada como escrita no anexo local: span A é a média da conversão e base, mas a condição pede simultaneamente conversão>base>span A (ou inversa). Essas condições são incompatíveis; assim, esse voto fica neutro após aquecimento. Uma correção metodológica exige nova versão e nova referência, sem reescrever `@1`.
- O rating implementado é o grupo MAs da edição local, **não** o Technical Ratings completo com todos os osciladores nativos do TradingView.
- ADX Breakout conserva a política existente do motor 1: alocação integral e sem slippage. Os outros 19 executores também conservam seus próprios defaults. Não existe paridade financeira uniforme das 23 fichas.
- Não há reinício de carteira por trimestre nem liquidação automática por calendário. A liquidação opcional ocorre apenas no fim do dataset. O parser continua exigindo candles contínuos válidos; não foi criada política de preenchimento de lacunas.
- Drawdown e limites diários usam marcação nos fechamentos, não trajetória patrimonial intrabar desconhecida. As estratégias permanecem simulações Spot long-only.

## Validação

A fixture `tests/fixtures/report_final_reference.json` foi extraída dos anexos independentes, conserva arquivos e SHA-256 de origem e usa 491 candles contínuos válidos do início do histórico. Não corrige timestamps do arquivo-fonte. Compara todos os valores de DMI/Ichimoku/votos/rating e a caixa ADX: tolerância relativa 1e-9 e absoluta 1e-8 para referências float, ausência de valor exata.

As quatro fichas reproduzem **51 preenchimentos** em índice e lado (30 Bar up/down, 10 Greedy, 2 ADX, 9 Ratings). Para as três do motor 4, também se comparam preço efetivo e quantidade, esta com tolerância de um passo do ensaio (0,00001). ADX não é anunciado como financeiramente equivalente. O ledger é conciliado exatamente por frações; as expectativas não foram geradas pelo novo motor.

Cenários próprios cobrem adições, falta de nocional, limite diário, meia-noite UTC, stop/alvo concorrentes, stop no candle de entrada, alvo adiado, saída agendada, ATR congelado, trailing disponível na próxima barra, liquidação final, causalidade por prefixos, validação de parâmetros e contrato HTTP/worker. Resultados consolidados e capturas estão na [documentação do frontend](../../candlelab-web/docs/).

## Trabalho que permanece

As 23 fichas agora têm executores específicos. Ainda permanecem: demais indicadores do catálogo de 127; análise independente com seleção de indicadores; composição de estratégias com ordens/proteções; grupo completo de Ratings e eventual revisão versionada do voto Ichimoku; política financeira documental uniforme e sessões trimestrais; fontes multiativos, derivativos e intrabarras; visualizações deslocadas e geométricas. Não se deve substituir dados externos ausentes por números fabricados de OHLCV Spot.
