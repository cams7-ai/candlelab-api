# Componentes adicionais de momentum e médias — 0.4.0

Registro histórico desta etapa. Estado atual: [98 cálculos, tendências e sessões UTC](tendencias_sessoes_v0.4.0.md).

Atualizado em 25/11/2026. Acrescentados **dez registros**, elevando o catálogo de **74 para 84 cálculos**. Permanecem 62 estratégias/componentes e executores específicos para as 23 fichas. Isso não conclui os 127 indicadores: registros, versões e fichas não são contagens equivalentes.

Os registros participam da análise independente, parâmetros por schema, seleção de saídas, snapshots, gráficos e exportação CSV/JSON. Não foram inseridos automaticamente em regras de trading. Versão mantida em 0.4.0, sem dependências novas.

## Correspondência com as fichas

| Ficha | Registro | Convenção e defaults |
| --- | --- | --- |
| 053 | `KLINGER@1` | Volume Force por OHLCV; EMAs34/55 e sinal13; H+L+C define tendência, com empates negativos. |
| 059 | `MCGINLEY@1` | Período14; primeiro fechamento como semente; razão de preços elevada à quarta potência, sem fator k adicional. |
| 060 | `MEDIAN_BANDS@1` | Mediana20 de HL2, EMA20 da mediana e bandas ±2 ATR14. |
| 086 | `RCI@1` | Spearman preço/tempo em 14 barras, escala ×100; postos médios em empates. |
| 088 | `RCI_RIBBON@1` | Três RCIs de períodos9/26/52, com aquecimentos independentes. |
| 090 | `RELATIVE_VIGOR@1` | Filtro simétrico1/2/2/1 de C−O e H−L; SMA10; razão; sinal simétrico4. |
| 091 | `RELATIVE_VOLATILITY@1` | Desvio populacional10 do fechamento, separado pela direção C−C anterior e suavizado por Wilder14; escala0–100. |
| 099 | `STOCH_RSI@1` | RSI14 Wilder; faixa estocástica14 do RSI; K SMA3 e D SMA3, escala0–100. |
| 103/104 | `SMI_ERGODIC@1` | Dupla EMA5/20 da variação e de seu módulo; razão, sinal EMA5 e histograma indicador−sinal. |
| 106 | `STOCHASTIC_MOMENTUM@1` | Amplitude10; dupla EMA3 da distância ao centro e da amplitude; razão ×200; sinal EMA3. |

A ficha053 foi comparada ao anexo revisado, que calcula Volume Force de OHLCV reais. Não foi usada a descrição antiga de uma força senoidal hipotética. RCI exige período ≥2; Ribbon exige curta<intermediária<longa; Klinger exige rápida<lenta. Demais janelas são inteiros estritos positivos até 10.000. O multiplicador ATR é string decimal em [0,100], seguindo os limites de 24 dígitos e 12 casas.

## Inicialização, diferenças e casos degenerados

### StochRSI

O RSI interno usa semente Wilder de diferenças válidas; ganho e perda zero produzem 50. Não altera `RSI@1` existente. A faixa estocástica exige todos os valores válidos e amplitude não nula; faixa zero produz ausência, sem inventar 0 ou 50. K e D exigem suas próprias janelas válidas. Com defaults, o primeiro K pode surgir no índice 29 e o primeiro D no 31, se houver amplitude de RSI.

### McGinley

A atualização é `MD anterior + (C−MD anterior)/(período×(C/MD anterior)^4)`. A semente é o primeiro fechamento; não é uma SMA inicial e não há fator0,6 adicional. A fórmula pode produzir valores negativos em movimentos extremos; não se aplica um clamp ao preço.

Estado zero ou módulo fora de 10^-100…10^100 provoca erro explícito da análise, antes de serializar uma série excessiva ou tentar dividir por zero no próximo candle. Não há reinício silencioso da média. Essa proteção numérica é uma convenção da versão nova, distinta de uma propagação de Infinity/NaN em scripts float.

### RCI e Ribbon

O cálculo usa a correlação de Pearson entre os postos médios dos preços e a ordem temporal, multiplicada por100. Não usa a fórmula abreviada sem correção de empates. Preços inteiramente iguais têm variância zero e resultado ausente. Os valores são limitados à faixa teórica−100…100 para eliminar ultrapassagem por arredondamento.

Ribbon reutiliza o mesmo componente em três janelas: defaults publicam a linha curta no índice 8, intermediária no 25 e longa no 51. A disponibilidade de uma linha não antecipa as demais.

### Klinger

`dm=H−L`. O primeiro Trend é −1 e `cm=dm`. Nas barras seguintes, Trend é +1 se H+L+C aumenta e −1 em queda ou empate. `cm` acumula dm se o Trend permanece; na troca, reinicia com dm anterior+atual. VF é `V×2×(dm/cm−1)×Trend×100`; cm zero usa razão1, gerando força zero. As EMAs começam no primeiro valor.

Essas regras de empate e inicialização são explícitas; não se anuncia equivalência a toda variante de Klinger ou ao código proprietário de um indicador nativo. A saída é força de volume, não saldo de dinheiro ou preço.

### Variantes de SMI

`STOCHASTIC_MOMENTUM@1` usa a posição do fechamento na amplitude H/L atual. A dupla EMA e o sinal começam no primeiro valor disponível; com default 10, podem publicar no índice 9. Amplitude suavizada zero produz ausência.

`SMI_ERGODIC@1` usa variação de fechamento e variação absoluta, com primeira variação zero; denominador zero deixa a razão ausente. A escala é uma razão −1…1, **não** a escala −100…100 de `TRUE_STRENGTH@1` nem a amplitude do Stochastic Momentum. O histograma tem painel separado com faixa −2…2; o sinal começa no primeiro valor válido. O cálculo reutiliza a dupla suavização existente com escala interna configurável, preservando o default 100 dos registros anteriores.

### Os dois “RVI”

Relative Vigor é uma razão de corpo/amplitude, com filtro simétrico de quatro barras e SMA. Com defaults, o primeiro valor pode surgir no índice 12 e o sinal no 15; denominador zero produz ausência.

Relative Volatility usa desvio do fechamento e direção em relação ao fechamento anterior. Empates são classificados no ramo de alta. Antes do desvio estar disponível, o ramo oposto recebe zero; cada canal Wilder exige sua janela válida. Com defaults, a disponibilidade pode começar no índice 22. Variância/fluxo total zero produz ausência, sem forçar 50.

O Wilder desta versão reinicia a semente após entrada ausente e pode recuperar com uma janela válida completa. Em configurações em que uma ausência ocorre depois da semente, isso difere da propagação indefinida de NaN do script documental. A variante é de fechamento, sem acrescentar versões H/L ou volatilidade anualizada.

### Mediana e bandas

A fonte é HL2, não o fechamento. Janela par usa a média dos dois valores centrais; janela ímpar usa o valor central. EMA começa na primeira mediana disponível. ATR utiliza a semente Wilder e o primeiro TR=H−L já publicados. Bandas só são publicadas quando mediana e ATR estão disponíveis; multiplicador zero não remove esse aquecimento. Com defaults, as quatro linhas começam no índice 19.

## Reutilização e apresentação

`advanced_components.py` concentra modelos e cálculos; `advanced_registry.py`, registro e apresentação. RCI Ribbon compartilha a implementação de postos de RCI; SMI Ergodic reutiliza a dupla suavização de força; mediana reutiliza EMA/ATR; StochRSI reutiliza o RSI de séries. `statistics.py` concentra o desvio populacional, também adotado pela volatilidade histórica sem mudar sua fórmula. Os construtores usam o contexto Decimal50 existente.

McGinley e mediana ficam no preço. StochRSI e Relative Volatility usam 0–100; RCI/Ribbon e SMI de amplitude usam −100–100; SMI Ergodic e Vigor usam razão −1–1. Histograma Ergodic fica separado em −2–2. Os nomes distinguem os SMIs e os dois RVIs. O frontend continua recebendo fórmulas prontas e metadados, sem implementar uma segunda versão dos cálculos.

Níveis horizontais fixos, cores/regras visuais nativas e painéis completos no PDF não foram acrescentados. O PDF conserva seleção, parâmetros e candles; CSV/JSON exportam as séries completas.

## Validação

`report_advanced_reference.json` congela **11 casos independentes para dez registros**, em 300 candles horários contínuos. São dois casos para o SMI Ergodic, cobrindo as fichas103/104. Origem e SHA-256 dos anexos/dataset ficam registrados. Valores e aquecimentos vêm dos anexos existentes, não dos novos nós. Nulls são comparados exatamente; referências float usam tolerância relativa 1e-9 e absoluta 1e-8 contra Decimal.

```sh
python scripts/export_advanced_reference.py --report-root ../candlelab-docs/relatorio_127_indicadores_tradingview --output tests/fixtures/report_advanced_reference.json
```

A extração foi reproduzida e conferida byte a byte. Há cobertura de causalidade, isolamento, precisão ambiente, empates, rank, recuperação de ausências, mediana par/ímpar, limites McGinley, zeros, parâmetros inválidos, metadados e HTTP/worker para os dez registros. As referências e os testes dos cálculos anteriores continuam aprovados.

Regressão: **1.144 testes da API**, **quatro integrações reais** e **221 testes do frontend** aprovados. Resultados, reprodução e ensaio de navegador estão na [documentação do frontend](../../candlelab-web/docs/).

## Pendências

Demais fichas dos 127; pipeline intrabar completo; fontes externas/multiativos/derivativos; composição de ordens/proteções; políticas financeiras uniformes e sessões trimestrais; visualizações geométricas/deslocadas e painéis completos no PDF; grupo completo de Ratings e revisões versionadas das divergências anteriores. StochRSI, McGinley, RCI, Klinger e Stochastic Momentum agora têm registros próprios implementados.
