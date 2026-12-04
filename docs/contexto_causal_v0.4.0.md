# Contexto causal: médias, regressão, volume por horário e sessões — 0.4.0

Registro histórico desta etapa. Estado atual: [109 cálculos e confirmações causais](confirmacoes_v0.4.0.md).

Atualizado em 25/11/2026. Acrescentados **seis registros**, elevando o catálogo de **98 para 104 cálculos**. Permanecem **62 estratégias/componentes**, com executores específicos para as **23 fichas de estratégias**. Versões, variantes e fichas não são contagens equivalentes; a implementação dos 127 indicadores permanece incompleta.

Os registros estão disponíveis na análise independente, com schemas, seleção de saídas, snapshots, worker, persistência, paginação, gráficos e exportação CSV/JSON. As regras de trading anteriores permanecem preservadas. Versão mantida em 0.4.0, sem dependências novas.

## Correspondência e limites

| Ficha | Registro | Defaults e saídas | Equivalência e diferenças |
| --- | --- | --- | --- |
| 057 — Linear regression channel | `ROLLING_REGRESSION_CHANNEL@1` | OLS móvel120, multiplicador2; `mean`, `upper`, `lower`. | **Variante causal:** publica só o ponto final de cada janela. O anexo desenha retrospectivamente as últimas 120 barras com um único ajuste; essa geometria completa não foi implementada. |
| 064 — Moving average crossover | `MA_CROSS@1` | SMA9/21; `fast`, `slow`, `crossing`. | Linhas e cruzamentos do anexo, sem executar operações. O cruzamento é uma série de estado, sem novos marcadores gráficos ou eventos financeiros. |
| 065 — Moving average ribbon | `MA_RIBBON@1` | SMAs5/10/20/40; `short`, `medium`, `long`, `longest`. | Quatro linhas independentes no preço. Sem preenchimento colorido da faixa ou seletor de outros tipos de média. |
| 092 — Relative volume at time | `RELATIVE_VOLUME_TIME@1` | Até cinco dias anteriores, modo `regular`; saída `value`. | Compara o volume-base na mesma posição do dia UTC. Inclui modo `cumulative`; sem calendário de bolsa, âncora alternativa ou estimativa de candle aberto. |
| 110 — Trading sessions | `UTC_SESSIONS@1` | UTC07–15 e13–21; `active_a`, `active_b`. | **Parcial:** máscaras numéricas de recortes analíticos, sem fundo colorido, estatísticas OHLC de sessão, calendário oficial ou horário de verão. |
| 125 — Williams fractal | `WILLIAMS_FRACTAL@1` | Duas barras de cada lado; `high`, `low`, `pivot_time_ms`. | Adaptação2/2 do anexo, com empates aceitos e valores na confirmação. Não é uma marca disponível no candle central; não acrescenta marcadores nativos. |

Estar registrado no catálogo não significa equivalência a todos os modos nativos do TradingView. Regras de seleção, desenhos retrospectivos e dados externos exigem contratos próprios; não são inferidos silenciosamente dos candles.

## Fórmulas e convenções

### Médias e cruzamentos

Cada SMA exige sua janela completa. No cruzamento, a primeira barra em que ambas as médias existem estabelece a referência, com `crossing=0`. Antes disso, o estado é ausente. Depois, `+1` ocorre quando a diferença rápida−lenta passa de≤0 para>0; `−1` quando passa de≥0 para<0; os demais casos válidos publicam0. Tocar a igualdade não é cruzamento até a saída para um dos lados. Os anexos de eventos foram comparados na barra de confirmação.

Ribbon exige períodos inteiros estritos positivos e ordenados; cada linha tem aquecimento independente. As quatro médias usam a mesma fonte e não representam quatro evidências independentes. Cross exige rápida<lenta. Ambos reutilizam a primitiva SMA existente.

### Regressão causal

Para a janela de N fechamentos, x=0…N−1, média de x=(N−1)/2. O coeficiente angular é a soma de `(x−média_x)×(C−média_C)` dividida por `N×(N²−1)/12`. Calcula-se cada resíduo contra a reta ajustada; o desvio populacional é a raiz da média dos quadrados dos resíduos. Publicam-se o valor da reta em x=N−1 e bandas±multiplicador×desvio.

N deve ser inteiro≥2. A janela inteira é obrigatória; o multiplicador decimal deve estar em[0,100], respeitando os limites de24 dígitos e12 casas. Não há extrapolação, backfill, repintura de pontos passados ou banda de previsão estatística. O multiplicador zero mantém o aquecimento completo. Série perfeitamente linear ou constante tem desvio residual zero.

A variante é propositalmente identificada como **móvel e causal**. Não reproduz, nas primeiras 119 barras do recorte final, a reta que só seria conhecida após o fechamento da última barra. O ponto final do mesmo recorte de 120 candles é comparado ao anexo retrospectivo; a série móvel inteira é validada com OLS independente da biblioteca padrão Python.

### Fractais

Reutilizam o kernel de pivôs existente, com esquerda=direita=`wing` e default 2. Máxima ou mínima central igual ao extremo da janela confirma o fractal; empates são aceitos, inclusive topo e fundo simultâneos. O resultado aparece após fechar `wing` barras à direita. `pivot_time_ms` preserva a abertura da barra central; o timestamp do ponto da série continua sendo o da confirmação. Não há alteração do `PIVOTS@1` anterior.

A API e os exports preservam o timestamp de origem; o gráfico o omite das linhas numéricas por sua unidade `timestamp_ms`. Preços de fractais são referências, sem regras automáticas de entrada/saída.

### Volume relativo por horário

O relógio compartilhado exige candles contíguos, uniformes e alinhados à grade UTC, cuja duração divide 24h. A chave temporal é o deslocamento exato da abertura dentro do dia. Assim, em 5m, 10:05 compara com 10:05 dos dias anteriores; não mistura as doze barras da hora. Em 1h, o default coincide com a ficha 092: usa até cinco observações anteriores do mesmo horário, começando com a primeira disponível, sem exigir cinco dias de aquecimento.

No modo `regular`, compara volume-base da barra com a média das observações anteriores daquele deslocamento. Uma barra do primeiro dia parcial pode ser referência válida para o mesmo deslocamento no dia seguinte.

No modo `cumulative`, usa a soma de volume-base observado desde00:00 até o fechamento da barra atual e compara com as somas no mesmo deslocamento dos dias anteriores. O primeiro dia parcial não oferece prefixo comparável e não é usado como referência acumulada; a soma reinicia à meia-noite. O modo acumulado é uma extensão local testada separadamente, pois o anexo publica o modo regular.

O estado atual é calculado antes de adicionar a observação ao histórico. O próprio dia nunca entra no denominador. Históricos guardam no máximo `days` observações por deslocamento. Sem histórico, prefixo comparável ou média não nula, o valor é ausente. Volume atual zero com média histórica positiva resulta em zero. Não há divisão por volume financeiro, anualização ou estimativa de candle ainda aberto.

### Recortes UTC

A classificação usa o horário de abertura, início inclusivo e fim exclusivo. Há dois recortes independentes e ambos podem ficar ativos na sobreposição. `start>end` representa sessão que atravessa meia-noite;0–24 representa o dia inteiro. Início=fim é inválido. Inícios são inteiros estritos0…23 e fins0…24.

Cada saída vale1 durante o recorte e0 fora dele. Os defaults 07–15 e 13–21 são recortes analíticos da ficha 110. Não são horários oficiais de Londres/Nova York, não seguem feriados e não ajustam horário de verão. O contrato não cria ordens, estatísticas de sessão ou calendário de bolsa.

## Arquitetura e apresentação

`context_components.py` concentra modelos e cálculos; `context_registry.py`, registro e apresentação. O grafo e o dispatcher existentes recebem a nova família. SMA, pivôs, relógio UTC, validação e contexto Decimal50 são reutilizados. Históricos e janelas pertencem a cada execução; não há estado global compartilhado. A API segue como fonte única dos cálculos e schemas; o catálogo demonstrativo é regenerado automaticamente.

Médias, canal e preços de fractais ficam no preço. Cruzamentos têm histograma−1…1; recortes, histogramas0…1; volume relativo, painel de razão. Timestamps de origem continuam exportáveis sem distorcer o eixo do gráfico. PDF mantém parâmetros/candles; os painéis completos não foram incluídos.

## Validação e reprodução

`tests/fixtures/report_context_reference.json` contém seis casos independentes em 300 candles horários, com SHA-256 do dataset e de cada anexo. Médias e volume regular vêm das séries dos anexos; cruzamentos e origem de fractais vêm de eventos. Recortes são derivados da configuração horária do anexo. OLS móvel usa `statistics.linear_regression` e `pstdev`, sem importar kernels da aplicação; o caso também congela as últimas 120 barras e o ponto final das três linhas do anexo retrospectivo. A distinção está registrada em `reference_type`.

```sh
python scripts/export_context_reference.py --report-root ../candlelab-docs/relatorio_127_indicadores_tradingview --output tests/fixtures/report_context_reference.json
```

A extração foi repetida e conferida byte a byte. Ausências são exatas; números float usam tolerâncias relativa 1e-9/absoluta 1e-8 contra Decimal. Testes cobrem causalidade, isolamento, precisão ambiente, cruzamentos após igualdade, sementes, regressão manual, desvio populacional, empates, atraso/origem dos fractais, volume por posição em 1m/5m/1h, modos regular/acumulado, dia parcial, histórico limitado, denominadores nulos, sobreposição, sessão noturna, limite exclusivo, gaps, parâmetros, metadados e HTTP/worker.

**1.295 testes da API**, **cinco integrações reais** e **223 testes do frontend** aprovados. Dois testes HTTP antigos opt-in continuam ignorados na suíte comum. Ruff, TypeScript, Prettier e builds normal/demo aprovados.

A quinta integração real processa 610 candles 5m e reabre do MongoDB os seis componentes com seleção restrita de saídas. Verifica volume acumulado após a primeira meia-noite, limites de sessão, aquecimento OLS e ausência de séries financeiras.

Chrome 158 verificou 865 pontos, seleção de saídas, aquecimento, recarga, zoom, desktop/celular e downloads CSV/JSON/PDF. Os cruzamentos, médias, ponto final OLS, volume acumulado e sessões foram recalculados independentemente no roteiro. Os processos próprios e o banco temporário foram removidos.

[Interface, ensaio de navegador e evidências](../../candlelab-web/docs/).

## Pendências

Demais fichas dos 127 e conclusão de equivalências parciais; desenhos retrospectivos e marcadores especializados; sessões com calendários/estatísticas; pipeline intrabar; fontes externas/multiativos/derivativos; composição de ordens/proteções; políticas financeiras uniformes e sessões trimestrais; painéis completos no PDF; grupo completo de Ratings e revisões versionadas das divergências anteriores. Nenhuma das novas referências foi automaticamente incorporada ao motor de trading.
