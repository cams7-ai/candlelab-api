# Divergências e pivôs com confirmação causal — 0.4.0

Registro histórico desta etapa. Estado atual: [112 cálculos e volume intrabar1m](intrabarras_v0.4.0.md).

Atualizado em 25/11/2026. Acrescentados **cinco registros**, elevando o catálogo de **104 para 109 cálculos**. Permanecem **62 estratégias/componentes** e executores específicos para as **23 fichas de estratégias**. Registros e versões não equivalem a fichas distintas dos 127; a cobertura ainda não está concluída.

Todos os novos registros estão integrados à análise independente, schemas, seleção de saídas, snapshots, worker, persistência, gráficos e CSV/JSON completos. Reutilizam os kernels existentes de RSI, momentum, MACD, estocástico, pivôs e relógio UTC. Cálculo e apresentação ficam em `confirmation_components.py` e `confirmation_registry.py`. A versão permanece em 0.4.0, sem dependências novas e sem alterar as regras de trading anteriores.

## Correspondência e defaults

| Ficha | Registro | Fórmula e defaults | Limite da equivalência |
| --- | --- | --- | --- |
| 093 — Rob Booker Intraday Pivot Points | `UTC_BLOCK_PIVOT@1` | P=(H+L+C)/3 do bloco UTC anterior completo de 8h; saída `value`. | Adaptação independente do anexo, sem outros níveis ou regras proprietárias Rob Booker. |
| 094 — Rob Booker Knoxville Divergence | `KNOXVILLE_DIVERGENCE@1` | Pivôs de preço5/5, distância5–60, momentum absoluto20, filtro RSI21 extremo30/70 no intervalo entre pivôs. | Detector independente documentado; não anuncia réplica certificada do indicador nativo. |
| 095 — Rob Booker Missed Pivot Points | `MISSED_PIVOT@1` | Pivô do bloco UTC anterior completo de 24h; `missed_pivot` só ao terminar o bloco seguinte inteiro sem toque. | Adaptação do anexo, sem coleção persistente de níveis pendentes ou promessa de retorno ao preço. |
| 096 — Rob Booker Reversal | `ROB_BOOKER_REVERSAL@1` | MACD12/26 cruza zero e K estocástico14 suavizado por SMA3 fica<20 ou>80. | Conjunção independente do anexo; não usa cruzamento MACD/sinal nem cria ordens. |
| 098 — RSI Divergence Indicator | `RSI_DIVERGENCE@1` | RSI14 nos extremos de preço5/5; distância entre pivôs5–60 barras. | Divergência regular definida pelo anexo; não inclui divergências ocultas, conexões geométricas e todos os filtros nativos. |

As fichas 093/094/095/096/098 já se identificam como adaptações no pacote local. O catálogo preserva essa distinção. Comparar seus anexos não comprova equivalência a todos os modos do TradingView ou de scripts proprietários.

## Divergências: estado e momento de disponibilidade

O detector compara **pivôs consecutivos do mesmo lado**, pelas barras centrais. Um novo topo precisa ter preço maior e oscilador menor que o topo anterior; um novo fundo precisa ter preço menor e oscilador maior. Igualdade não satisfaz a divergência. A distância mínima/máxima é inclusiva e medida entre barras centrais, não entre o primeiro candle do dataset e a confirmação. O oscilador é lido nas barras centrais, não no candle posterior de confirmação.

O pivô só existe após fechar a quantidade configurada de barras à direita. Empates de H/L na janela do pivô são aceitos pelo kernel compartilhado, mas a comparação de preços entre os dois pivôs continua estrita. Cada pivô confirmado substitui a referência anterior do mesmo lado, mesmo quando a distância ou o oscilador não permitem uma divergência; não há busca retroativa de um par mais favorável.

RSI usa ganhos/perdas Wilder com janela completa de diferenças válidas; ambos zero resultam em 50. Momentum é a diferença absoluta C−C de20 barras atrás, em unidade de preço, não ROC percentual. Aquecimentos não são preenchidos. Os históricos pertencem ao nó da execução e são limitados pela distância máxima e pelo atraso de confirmação.

Na Knoxville, a comparação de momentum também exige que o RSI de filtro tenha atingido≥70 entre os dois topos, ou≤30 entre os dois fundos. O intervalo inclui as barras centrais de ambos os pivôs e **exclui as barras posteriores usadas somente para confirmação**. Valores indisponíveis não satisfazem o filtro. Um extremo que ocorre apenas durante o atraso não valida retroativamente a divergência.

Saídas `bullish=+1` e `bearish=−1` só aparecem na confirmação da condição; fora dela os campos são0. Esses zeros significam ausência de condição confirmada e não uma avaliação de neutralidade financeira. Condições simultâneas de alta/baixa são preservadas em campos separados. `pivot_time_ms` contém a abertura da barra central somente quando há divergência; o ponto da série continua marcado com a abertura da barra de confirmação. A análise não cria eventos de trading, ordens, ledger, patrimônio ou resumo financeiro.

## Reversão

As EMAs do MACD são semeadas no primeiro fechamento. O estocástico exige a janela completa de H/L e a suavização SMA de K; amplitude zero mantém K ausente. A condição exige, na mesma barra, MACD>0 após valor anterior≤0 e K estritamente abaixo do limite inferior; o ramo de baixa exige MACD<0 após valor anterior≥0 e K estritamente acima do limite superior.

A saída `condition` é+1/−1 quando a conjunção se confirma e0 nos demais casos válidos. Antes de K estar disponível é ausente. Apenas tocar zero ou os limites20/80 não confirma a condição. O sinal EMA do MACD não participa. As saídas `macd` e `stoch_k` permitem inspecionar os componentes. Não há regras implícitas de execução, stop ou rentabilidade.

## Pivôs por blocos UTC

O relógio compartilhado exige candles contíguos, de duração uniforme e alinhados à grade UTC. `hours` deve ser um inteiro estrito que divide 24: 1/2/3/4/6/8/12/24. A duração do candle deve dividir o bloco. O agrupamento é ancorado na grade UTC, sem calendário de bolsa, horário de verão ou reinício na primeira barra do dataset.

Um bloco só é referência quando foram observados todos os seus candles, do início até o fechamento final. O primeiro bloco parcial é descartado. O pivô anterior passa a estar disponível na primeira barra do bloco seguinte, mesmo quando esse novo bloco ainda está parcial. Esta é uma diferença explícita em relação ao script do anexo093, que omite a linha quando o bloco atual inteiro não está presente no arquivo: a disponibilidade causal do pivô anterior não exige dados futuros do bloco atual.

Em `MISSED_PIVOT@1`, `pivot` mostra a referência do bloco anterior. Qualquer candle do bloco atual com `L<=P<=H` registra toque, inclusive igualdade e o último candle. O indicador não infere negócios no intervalo entre dois candles que saltaram sobre o nível. `missed_pivot` publica o preço somente no fechamento do bloco atual completo, quando o pivô anterior existe e nenhum toque ocorreu; nas demais barras é ausente. A referência muda a cada bloco; não há coleção de níveis históricos ativos ou linhas de extensão.

## Parâmetros e apresentação

Janelas, lados dos pivôs e distâncias usam inteiros estritos positivos; mínima≤máxima e EMA rápida<lenta. Limiares são strings decimais, com0≤inferior<superior≤100, até24 dígitos e12 casas. Parâmetros desconhecidos, booleanos e durações inválidas são rejeitados.

Pivôs e níveis não tocados ficam no preço. RSI e K têm painéis0–100; momentum/MACD têm painéis próprios em preço; condições usam histogramas−1…1. RSI de filtro da Knoxville fica separado do momentum. Timestamps de origem são preservados na API e no CSV/JSON e omitidos das linhas numéricas do gráfico. Não foram acrescentadas linhas ligando pivôs, marcadores nativos ou painéis completos no PDF. O PDF mantém seleção, parâmetros e candles.

## Validação

`tests/fixtures/report_confirmation_reference.json` congela cinco casos independentes em 1.200 candles horários reais e contínuos. Registra origem, tipo de referência, contagem de eventos e SHA-256 dos anexos/dataset. Séries e condições vêm dos anexos; para o nível diário de `MISSED_PIVOT`, que não é uma série publicada no anexo, a extração calcula independentemente H/L/C do bloco anterior. Ela não importa kernels da aplicação.

```sh
python scripts/export_confirmation_reference.py --report-root ../candlelab-docs/relatorio_127_indicadores_tradingview --output tests/fixtures/report_confirmation_reference.json
```

A extração foi repetida e conferida byte a byte. Ausências são comparadas exatamente; float dos anexos usa tolerâncias relativa 1e-9/absoluta 1e-8 contra Decimal. No recorte, foram reproduzidas 24 divergências RSI, três Knoxville e 14 confirmações de pivôs não tocados. O anexo de reversão não contém condições em seus 4.000 candles; testes manuais, inclusive com os kernels reais e parâmetros explícitos, cobrem alta e baixa, limites estritos e cruzamento de zero.

Testes também cobrem causalidade, precisão ambiente, isolamento, pivôs consecutivos, distâncias inclusivas, simultaneidade, timestamp de origem, filtro apenas entre os pivôs, última barra de toque, primeiro bloco parcial, bloco atual parcial, duração em 1m/5m/1h, gaps, schemas e HTTP/worker. A sexta integração real grava e reabre os cinco registros em 1.200 candles, confrontando as condições persistidas com os anexos e conferindo ausência de séries financeiras.

**1.345 testes da API**, **seis integrações reais** e **224 testes do frontend** aprovados. Dois testes HTTP antigos opt-in continuam ignorados na suíte comum. Ruff, TypeScript, Prettier e builds normal/demo aprovados.

Chrome 158 verificou 1.200 pontos, confirmações e níveis dos anexos, seleção de saídas, atraso de pivôs, recarga, zoom e desktop/celular. CSV/JSON percorreram seis páginas reais por formato; PDF de parâmetros também baixado. Capturas finais foram inspecionadas e os processos próprios/banco temporário removidos.

[Interface, reprodução e evidências](../../candlelab-web/docs/).

## Pendências

Demais fichas dos 127, equivalências parciais e métodos nativos adicionais; desenhos/marcadores especializados e coleção de níveis não tocados; calendários/estatísticas de sessão; pipeline intrabar; fontes externas/multiativos/derivativos; composição de ordens/proteções; políticas financeiras uniformes e sessões trimestrais; painéis completos no PDF; grupo completo de Ratings e revisões versionadas das divergências anteriores. Os novos detectores continuam componentes de análise independente, sem novas estratégias executoras.
