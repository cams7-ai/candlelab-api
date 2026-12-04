# Correlação de retornos entre ativos — 0.4.0

Atualizado em 26/11/2026.

## Entrega e contagem

A ficha **033 — Correlation coefficient** passa a ter o cálculo versionado **`RETURN_CORRELATION@1`**, disponível na análise independente da web e da API. Calcula Pearson dos retornos percentuais de dois ativos sincronizados. Defaults: janela de **30 retornos**, defasagem **1 candle**, comparação declarada **ETHUSDT**. São os parâmetros do exemplo BTC/ETH do anexo 033.

O catálogo passa de **123 para 124 registros de cálculo**. As 123 entradas anteriores permanecem idênticas, assim como as **62 estratégias/componentes** e os executores das **23 fichas de estratégias**. Por ficha de indicador: **121 com alguma implementação, inclusive parcial**, e **seis sem implementação específica**: 003 Advance-decline line; 004 Advance-decline ratio; 035 Cumulative volume index; 063 Moon phases; 074 Open interest; 083 Price target. Isso não representa equivalência integral com todas as opções nativas do TradingView. Versão mantida em **0.4.0**, sem dependências novas ou migração.

## Uso e formato da comparação

Em **Novo processamento → Análise de indicadores**, adicione **Correlação de retornos — Pearson entre ativos**. Defina `period`, `returns_lag`, o símbolo declarado e importe ou cole os fechamentos de comparação. Exemplo do formato JSON:

```json
[
  {"open_time_ms": 1795478400000, "close_time_ms": 1795481999999, "close": "2900.12345678"},
  {"open_time_ms": 1795482000000, "close_time_ms": 1795485599999, "close": "2901.00000000"}
]
```

Forneça **exatamente uma observação por candle do dataset**, com os mesmos horários de abertura e fechamento e em ordem crescente. `close` é string decimal positiva, sem expoente, até 12 casas e módulo até 10¹². Não são aceitos números JSON no lugar da string de preço, timestamps booleanos, duplicatas, linhas extras ou campos desconhecidos. O formato é um snapshot de fechamentos; não é diretamente o array Binance de 12 campos. Para converter esse array, use as posições 0 (`open_time_ms`), 6 (`close_time_ms`) e 4 (`close`), preservando as strings decimais.

O símbolo aceita de 2 a 30 letras maiúsculas/dígitos. É uma identificação declarada pelo usuário, sem autenticação da origem dos valores. Não há download automático, busca em outro dataset, forward fill ou alinhamento aproximado. O backend rejeita lacunas, timestamps extras e fechamentos temporais divergentes **antes de criar a tarefa**. O cálculo exige candles contíguos, uniformes e alinhados à grade UTC; o contrato atual atende aos intervalos 1m/5m/1h configurados nos instrumentos.

A importação de arquivo aceita até **8 MiB**. Cada snapshot aceita até 100.000 observações, sujeito também ao limite de **8 MiB para a análise serializada com os snapshots combinados**. Esse limite é verificado antes da persistência. Enquanto lê um arquivo, a interface bloqueia a submissão; trocar de modo descarta a resposta pendente. JSON inválido mantém o valor anterior e apresenta o erro. O modo demonstração publica o catálogo, mas continua exigindo API e worker para calcular análises.

## Matemática, disponibilidade e arquitetura

Para cada ativo, `r[t] = 100 × (close[t] / close[t − returns_lag] − 1)`. A correlação usa a janela completa dos últimos `period` pares de retornos. A primeira saída pode aparecer no índice `period + returns_lag − 1`, contando a partir de zero: com os defaults, há **30 valores iniciais nulos** e o primeiro valor exige 31 candles. Aquecimento insuficiente ou variância zero em qualquer série produzem `null`; uma análise sem valor válido mantém o diagnóstico `NO_VALID_VALUES`.

Médias, somas de desvios centrados, covariância e raiz são calculadas em **Decimal50, metade para par**, segundo a política numérica existente. O resultado é limitado a [-1,1] somente contra erro de arredondamento. O algoritmo usa duas passagens centradas, evitando o cancelamento de `E[x²] − E[x]²`. Custo de cálculo O(N × period); histórico numérico O(period + returns_lag), além do índice do snapshot. Não é correlação de preços brutos nem fornece opção de correlacionar preços nesta versão.

`comparison_components.py` concentra validação dos fechamentos, cobertura e cálculo; `comparison_registry.py` registra o contrato e metadados. A série tem unidade `correlation`, painel separado e limites [-1,1]. `IndicatorGraph.prepare()` resolve os parâmetros e o snapshot uma vez por seleção, mantendo o compartilhamento por chave canônica e o cache por candle. A análise usa leitores preparados; não relê o JSON a cada barra. `read()` continua disponível para os consumidores existentes. Requisições preparadas não acompanham mutações posteriores do dicionário recebido.

A saída de cada candle usa apenas o par de fechamentos correspondente e o histórico anterior. É publicada no fechamento, sem reescrever o passado e sem executar ordens. O snapshot completo fica nos parâmetros imutáveis da tarefa; propriedades JSON e whitespace são canonizados para idempotência. A política de dados dessa análise é `OHLCV_AND_EXPLICIT_COMPARISON_CLOSE@1`; análises anteriores conservam `OHLCV_CLOSE@1`. A validação HTTP exige cobertura exata; o grafo também pode ser usado sobre um prefixo do dataset para auditoria causal, lendo somente as observações visitadas.

O detalhe e o PDF resumem a quantidade de observações de comparação, sem despejar o JSON completo na tabela. O JSON exportado conserva o snapshot integral; CSV conserva as séries decimais persistidas e seus nulos. O gráfico converte para Number somente para apresentação, conforme os demais indicadores. Não foi criado novo executor de estratégia ou regra de compra/venda baseada em correlação.

## Verificação

- **1.534 testes na suíte geral da API**, mais o teste adicional do limite combinado de snapshots; **12 integrações MongoDB/Redis aprovadas**. Após registrar a política de dados, **295 testes de análise/comparação foram repetidos e aprovados**, incluindo o limite combinado.
- **290 testes do frontend aprovados**, dois HTTP opt-in ignorados. TypeScript, Ruff, Prettier e builds conectado/demo aprovados.
- Referência independente com **1.230 pares reais de candles**: 30 barras de aquecimento reiniciado e **1.200 correlações válidas confrontadas com o anexo**, tolerância absoluta de 10⁻¹⁰. A extração também confere o anexo com `statistics.correlation`, sem importar a aplicação. Fontes BTC/ETH/anexo têm hashes registrados; reextração compactada byte a byte idêntica.
- Último valor do anexo: **0.9558907866694142**; resultado Decimal: **0.95589078666941280252299679073042138774665580943801**. A diferença é compatível com a precisão float da referência.
- Testes cobrem correlação perfeita positiva/negativa, defasagem, aquecimento, variância zero, prefixos causais, precisão independente do contexto externo, snapshot inválido, sincronização, rejeição antes da fila, idempotência, worker, metadados e ausência de operações financeiras.
- Comparação com a base anterior: **123 contratos de indicador idênticos, 62 contratos de estratégia idênticos e 30.750 pontos de cálculo históricos estritamente idênticos**, incluindo séries, diagnósticos e política numérica.
- Chrome com API/worker reais: importação pela interface, os 1.200 valores do anexo, SMA2 de controle sem alteração, painel de correlação e convivência com média visível, caixas UTC e pavios largos; capturas 1440px/390px inspecionadas e sem overflow.
- CSV/JSON percorreram **14 páginas reais** de 200 pontos (sete por formato), sem perda de precisão ou snapshot. Snapshot da tarefa permaneceu idêntico. Sem erros HTTP/JavaScript; processos próprios e banco exclusivo do ensaio removidos.

Extração: `candlelab-api/scripts/export_correlation_reference.py`; fixture: `tests/fixtures/report_correlation_reference.json.gz`. Ensaio: `candlelab-web/scripts/validate-correlation.cjs`, com `CANDLELAB_VISUAL_TEST=1`, frontend 15175 e API/worker 18004 em banco exclusivo. Evidências em `candlelab-web/docs/`.

## Divergências e trabalho restante

O exemplo numérico de retornos do anexo está atendido. Continuam fora desta versão: seleção automática de um segundo dataset/ativo na interface, aquisição e atualização da comparação pelo provedor, opção de correlação sobre preços, fontes de outras bolsas e uso em regras de estratégia. A fórmula nativa pode depender de outras fontes e configurações; o default aqui é explicitamente o exemplo de retornos do relatório. Correlação não demonstra causalidade ou rentabilidade.
