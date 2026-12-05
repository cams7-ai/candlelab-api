> Atualização em 05/12/2026: os três intrabar também aceitam fontes auxiliares de 1m em sessões de 5m/1h, com agregação coincidente. Consulte [fontes auxiliares](fontes_auxiliares_indicadores.md). As restrições originais descritas abaixo registram a etapa anterior.

# Volume por intrabarras de 1 minuto — 0.4.0

Registro histórico desta etapa. Estado atual: [118 cálculos e referências geométricas causais](geometria_causal_v0.4.0.md).

Atualizado em 25/11/2026. Implementados **três registros novos**, elevando o catálogo de **109 para 112 cálculos**. Permanecem **62 estratégias/componentes**, com executores específicos para as **23 fichas de estratégias**. Registros e versões não equivalem a fichas distintas dos 127; a cobertura permanece incompleta.

Os novos registros processam um dataset de **candles 1m** diretamente, agregando causalmente barras completas de 5m ou 60m na análise independente. Dispõem de schemas, seleção de saídas, snapshots, worker, persistência, gráficos e exportação completa CSV/JSON. Não há nova fonte vinculada, migração de dados ou alteração das regras de trading anteriores. Versão mantida em 0.4.0, sem dependências novas.

## Correspondência

| Ficha | Registro | Saídas | Convenção |
| --- | --- | --- | --- |
| 116 — Up/down volume | `UP_DOWN_INTRABAR@1` | `up`, `down`, `bar_open_time_ms` | Soma do volume-base dos candles 1m por direção; baixa publicada negativa. Doji usa fechamento anterior; empate é alta. |
| 120 — Volume delta | `VOLUME_DELTA_INTRABAR@1` | `open`, `high`, `low`, `close`, `bar_open_time_ms` | Caminho cumulativo dos deltas 1m na barra agregada; abertura zero. Doji usa fechamento anterior e mantém polaridade em empate. |
| 034 — Cumulative volume delta | `CVD_INTRABAR@1` | `open`, `high`, `low`, `close`, `bar_open_time_ms` | OHLC cumulativo dos deltas, reinício à meia-noite UTC; exige observar o início do dia. |

Essas são **estimativas por direção de candles**, seguindo os anexos revisados, e não contagens de agressores ou caminhos de negócios dentro do minuto. Os registros anteriores por campos taker, incluindo `CVD@1` e `TAKER_VOLUME@1`, permanecem com sua semântica original. Não foram transformados silenciosamente em cálculos intrabar.

As fichas034/116/120 agora têm variantes com dados 1m para os modos do anexo. Isso não inclui todas as fontes/âncoras nativas, importação de ticks ou motores de trading com trajetória intrabar.

## Exigência de fonte e compatibilidade

`IndicatorSpec.required_interval` é opcional. Só os três registros novos publicam `required_interval: "1m"` no catálogo. A API verifica o intervalo real do dataset da sessão **antes de criar o processamento**; requisição incompatível retorna 422 e não entra na fila. O nó também rejeita duração diferente de 1m em execução programática. Não há substituição automática por taker volume ou repartição de candles5m/1h em minutos fictícios.

A interface mostra a exigência e impede adicionar o indicador quando a sessão tem outro intervalo. O envio revalida o catálogo e o intervalo. O usuário deve criar uma sessão usando um conjunto 1m já importado ou adquirido pelo fluxo existente. Nenhum endpoint, dependência, banco auxiliar ou contrato de análise novo foi necessário.

As 109 entradas anteriores do catálogo foram comparadas integralmente com o snapshot anterior e permanecem idênticas. O novo campo é omitido quando não se aplica. Snapshots antigos, schemas/defaults, IDs e cálculos anteriores continuam preservados.

O formulário compartilhado também passou a preservar o tipo de enums numéricos. A duração selecionada como5 ou60 é enviada como inteiro; enums textuais continuam strings. A correção é genérica em `ParameterSchema`, `ParameterSelect` e `parameterValue`, sem tratamento exclusivo de um indicador.

## Agregação e disponibilidade

O único parâmetro é `aggregate_minutes`, inteiro estrito5 ou60, default 60. A grade é UTC, ancorada no relógio e não no início do dataset. O relógio exige todos os minutos contíguos, uniformes e completos. Uma barra agregada só é publicada após receber todos os seus 5 ou 60 candles. Blocos iniciais/finais parciais ficam ausentes; não há preenchimento antecipado.

Os pontos da análise mantêm o timestamp de abertura do candle1m de origem. Assim, uma barra00:00–00:59:59.999 é publicada no ponto do minuto00:59, conhecido no fechamento desse minuto. `bar_open_time_ms` registra00:00, a abertura da barra agregada. Nenhum valor é retroativamente colocado na primeira barra do agrupamento.

Entre fechamentos agregados, todas as saídas permanecem `null`. Volume realmente zero em uma barra completa gera zeros válidos. Exportações preservam essa diferença. Saídas podem ser selecionadas individualmente; duas seleções da mesma fórmula com 5 e 60 minutos mantêm estados separados.

## Regras de direção e OHLC

**Up/Down:** C>O classifica todo o volume 1m como alta; C<O, como baixa. No doji(C=O), C≥fechamento1m anterior é alta; C menor é baixa. O primeiro doji observado inicia em alta. O volume de baixa é armazenado/publicado com sinal negativo para apresentação.

**Delta:** C>O usa sinal+1; C<O,−1. Em doji, compara C com o fechamento anterior; maior/menor muda a polaridade. Em empate exato conserva a última polaridade, inicializada positiva. A polaridade e o fechamento anterior atravessam os limites de barras e dias; somente o acumulado CVD reinicia diariamente.

Cada delta1m é `volume-base×polaridade`. Na barra agregada, inicia-se o caminho em0 e somam-se os deltas no fechamento dos minutos. DeltaOpen=0; High/Low são máximo/mínimo desse caminho incluindo0; Close é a soma final. Não se inferem oscilações dentro de cada minuto.

**CVD diário:** soma os deltas de barras agregadas completas do dia. A abertura da nova barra é o fechamento cumulativo anterior; High/Low adicionam a abertura aos extremos do caminho de delta; Close adiciona o delta final. À meia-noite, a abertura cumulativa volta a0. Se a amostra começou depois de00:00, todas as saídas CVD daquele dia ficam ausentes; a publicação só começa após um dia cujo início foi observado. Up/Down e Delta ainda podem publicar as barras agregadas completas desse primeiro dia parcial.

As regras de doji são deliberadamente diferentes. Por exemplo, um doji empatado com o fechamento anterior pode ser classificado como alta em Up/Down e continuar negativo no Delta após uma polaridade negativa. Portanto, `up+down` não precisa ser igual a DeltaClose.

## Arquitetura e apresentação

`intrabar_components.py` compartilha o acumulador incremental entre as três fórmulas. Seu estado tem tamanho constante: relógio, direção, fechamento anterior, somas e extremos. `intrabar_registry.py` concentra registro, exigência de fonte e metadados. Os construtores e atualizações usam o contexto Decimal50 existente.

Todas as saídas de volume ficam em painéis próprios, sem distorcer o eixo de preço. Up/Down usa histogramas; OHLC de Delta/CVD são quatro linhas selecionáveis. Não foi acrescentado um renderer de candles OHLC de volume. Timestamps de origem ficam na API/exports e são omitidos das linhas numéricas do gráfico. O gráfico de preço continua usando os candles 1m da sessão, não um segundo dataset de preço1h. O PDF mantém parâmetros e candles; não contém os painéis completos dos indicadores.

## Validação e reprodução

`tests/fixtures/report_intrabar_reference.json` congela **1.500 candles reais de 1m e 25 barras de 1h**, incluindo a virada de dia. A extração lê os anexos034/116/120, inclusive os OHLC de detalhes, alinha as saídas ao minuto de fechamento e não importa os novos kernels. Cada grupo de60 minutos também foi reconciliado com OHLC do candle horário real e volume-base(total com tolerância 1e-4 para somas float). Os hashes SHA-256 dos minutos, dataset horário e anexos são preservados.

```sh
python scripts/export_intrabar_reference.py --report-root ../candlelab-docs/relatorio_127_indicadores_tradingview --output tests/fixtures/report_intrabar_reference.json
```

A extração foi repetida e conferida byte a byte. Nulls são comparados exatamente; referências float usam tolerâncias relativa 1e-9/absoluta 1e-8 contra Decimal. Há casos manuais para doji divergente, OHLC do caminho, volume zero, parcial inicial/final, continuidade, intervalo inválido, reinício diário e polaridade carregada. Cobertura adicional inclui causalidade, isolamento, precisão ambiente, source requirements, rejeição antes da fila, metadados, HTTP/worker e catálogo anterior estável.

**1.379 testes da API**, **sete integrações reais** e **227 testes do frontend** aprovados. Dois testes HTTP antigos opt-in continuam ignorados na suíte comum. Ruff, TypeScript, Prettier e builds normal/demo aprovados.

A sétima integração real persiste e reabre os três registros em 1.500 minutos, confronta todas as séries com os anexos e verifica 25 fechamentos CVD, reinício diário e ausência de ordens/finanças. Na interface, testes verificam bloqueio em 5m, envio inteiro em 1m e preservação de enums textuais.

Chrome 158 verificou 1.500 pontos, 25 fechamentos horários contra os anexos e 300 fechamentos CVD5 recalculados independentemente, além de recarga, zoom, desktop/celular e downloads CSV/JSON/PDF. Cada formato de séries percorreu oito páginas reais. Capturas finais foram inspecionadas e os processos próprios/banco temporário removidos.

[Interface, ensaio de navegador e evidências](../../candlelab-web/docs/).

## Pendências

Vincular um dataset 1m a uma sessão cujo preço principal tem outro intervalo; agregação intrabar para execução de ordens/trading; ticks e fontes externas/multiativos/derivativos; renderer OHLC de volume e painéis completos no PDF. Permanecem demais fichas dos 127, equivalências parciais, visualizações especializadas, composição de ordens/proteções, políticas financeiras uniformes, sessões trimestrais, Ratings completo e revisões versionadas anteriores. O núcleo de volume por candles 1m em análise independente está implementado.
