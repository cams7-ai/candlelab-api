# Sazonalidade mensal UTC — CandleLab 0.4.0

Registro da primeira etapa. A [tabela dos 12 meses](calendario_sazonal_v0.4.0.md) foi implementada na continuação; as limitações abaixo refletem o registro mensal original.


Atualizado em 25/11/2026.

## Implementação e equivalência

A ficha **101 — Sazonalidade** passa a ter o registro `SEASONALITY_MONTH@1` na análise independente. O catálogo sobe de **118 para 119 registros de cálculo**; permanecem 62 estratégias/componentes e os executores das 23 fichas de estratégias. Registros e versões não equivalem a fichas distintas; a cobertura integral dos 127 permanece pendente.

O parâmetro `month` escolhe o mês UTC, inteiro de 1 a 12 (padrão janeiro). O retorno de cada ocorrência completa é `(fechamento final / abertura inicial - 1) × 100`. São publicados:

| Saída | Significado | Unidade/painel |
|---|---|---|
| `mean_return_pct` | Média expansiva dos retornos daquele mês | Percentual |
| `stddev_sample_pct` | Desvio amostral com divisor n−1 | Percentual, painel separado |
| `sample_count` | Número de ocorrências completas usadas | Contagem, painel separado |
| `last_return_pct` | Retorno da ocorrência mais recente | Percentual, junto à média |
| `last_month_time_ms` | Abertura UTC da ocorrência mais recente | Timestamp; fora das linhas de preço |

Média e último retorno são nulos até a primeira ocorrência completa; o desvio permanece nulo até a segunda. Contagem zero é um valor válido. Não há janela móvel nem limite por anos: todo o histórico disponível do dataset é usado. Um novo processamento ou parâmetros diferentes têm estado próprio.

## Disponibilidade e calendário

Um mês só entra na amostra no fechamento do seu último candle, se o primeiro iniciou exatamente à meia-noite UTC do dia 1 e toda a sequência foi contínua, uniforme e alinhada. Fevereiro segue o calendário gregoriano, inclusive anos bissextos. O primeiro/último mês parcial não entra. Não se espera o candle seguinte para confirmar um mês já encerrado, nem se reescrevem os pontos anteriores.

O cálculo mantém apenas o estado do mês em curso e acumuladores de Welford para o mês selecionado: memória constante e contexto Decimal50. Médias, contagem, desvio e origem permanecem iguais até a próxima ocorrência completa do mês escolhido. Lacunas internas invalidam a ocorrência, sem impedir a recuperação no próximo mês completo; a importação pública continua rejeitando datasets com lacunas, sem relaxamento de seu contrato. Na API, os intervalos públicos continuam 1m, 5m e 1h.

## Arquitetura e uso

`calendar_components.py` concentra o cálculo; `calendar_registry.py` concentra schema, registro e apresentação. São reutilizados o grafo por execução, factory/contexto Decimal50, constante de dia UTC, contrato de metadados e pipeline de análise/worker/persistência. A interface recebe o schema pela API; o catálogo demo foi regenerado pelo exportador existente. Não há cálculo financeiro no frontend, dependência nova ou migração. As 118 entradas anteriores do catálogo foram comparadas integralmente e permanecem idênticas.

Na interface: crie uma análise independente, selecione **Sazonalidade — estatísticas de um mês UTC**, configure o mês e as saídas desejadas. É possível adicionar o mesmo indicador com outros meses, respeitando o limite geral de oito seleções. Parâmetros, versões, saídas e metadados são preservados no snapshot. CSV/JSON exportam todas as observações persistidas, com valores originais.

## Limites e diferenças do relatório

O anexo 101 apresenta uma tabela/figura retrospectiva de 12 meses usando o histórico completo 2017–2026. A implementação publica uma série causal para **um mês escolhido**, a partir do histórico carregado na sessão. Um dataset curto pode ter zero ou uma ocorrência e não reproduzir aquela estatística completa. As mesmas fórmulas são usadas para amostras equivalentes; não se aplica a estatística final retrospectiva a candles anteriores.

Ainda não há tabela sazonal nativa dos 12 meses, comparação simultânea de 12 seleções, anos selecionáveis, previsão, comparação multiativo ou regra automática de negociação. O gráfico genérico e os exports exibem as séries; a apresentação visual nativa completa da ficha permanece parcial. A extensão não modifica as regras de trading nem os cálculos dos registros anteriores.

## Validação

- **1.448 testes da API** aprovados; **nove integrações reais** MongoDB/Redis aprovadas.
- **246 testes do frontend** aprovados e dois testes HTTP opt-in ignorados; TypeScript, Ruff, Prettier e builds conectado/demo aprovados.
- Referência independente congelada de **10.176 candles horários reais**, 01/01/2025–28/02/2026, com duas ocorrências de janeiro e duas de fevereiro extraídas do anexo 101. Retornos, médias e desvios conferidos com tolerância absoluta 1e−8/relativa 1e−9. Hashes das fontes preservados; extração repetida byte a byte.
- Testes manuais para média 0 de retornos +10%/−10%, desvio amostral √200, instante de publicação, causalidade, meses parciais, gap, ano bissexto, parâmetros inválidos, precisão ambiente, isolamento, restrição de saídas e snapshots HTTP/worker.
- A nona integração real persiste e reabre todos os pontos de janeiro, confronta as estatísticas do anexo e confirma ausência de ordens, patrimônio e ledger.
- Chrome 158 com API/worker reais: seleção de janeiro e fevereiro pela interface, recarga, zoom, desktop/celular, dez colunas selecionadas, estatísticas finais e exportações CSV/JSON completas. **42 páginas reais** de indicadores (21 por formato, limite 500). Capturas finais inspecionadas. Banco temporário e processos próprios removidos, sem limpar Redis ou bancos usuais.

## Referências

- Ficha e anexos: `../../candlelab-docs/relatorio_127_indicadores_tradingview/relatorio_127_indicadores_tradingview.md#indicador-101`.
- Fixture: `candlelab-api/tests/fixtures/report_calendar_reference.json.gz`.
- Reprodução da fixture: `python scripts/export_calendar_reference.py --report-root ../candlelab-docs/relatorio_127_indicadores_tradingview --output tests/fixtures/report_calendar_reference.json.gz`.
