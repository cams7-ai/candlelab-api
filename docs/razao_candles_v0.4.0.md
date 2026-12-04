# Razão de candles de alta/baixa — 0.4.0

Atualizado em 25/11/2026.

## Correspondência e contrato

A ficha **005 — Advance-decline ratio (bars)** foi implementada como `ADVANCE_DECLINE_BARS@1`, disponível na análise independente. O catálogo passa de 121 para **122 registros de cálculo**, mantendo 62 estratégias/componentes e executores para as 23 fichas de estratégias. As **121 entradas anteriores** foram comparadas integralmente e permanecem idênticas. Sem dependências novas, migrações ou alterações de regras de negociação; versão mantida em 0.4.0.

Por ficha, a cobertura passa a **116 dos 127 indicadores com alguma implementação, inclusive parcial**, e **11 sem implementação específica**. Essas contagens não significam 116 equivalências completas ao produto nativo. As 23 estratégias têm executores, com diferenças e políticas financeiras ainda documentadas.

O parâmetro `period` é inteiro estrito de 1 a 10.000, com padrão 20. Para a janela que inclui o candle atual:

- Alta: fechamento maior que a abertura do próprio candle.
- Baixa: fechamento menor que a abertura do próprio candle.
- Doji: não entra em nenhuma contagem, mas ocupa uma posição da janela de barras.
- Razão: quantidade de altas / quantidade de baixas.

| Saída | Aquecimento e valor | Unidade/painel |
|---|---|---|
| `value` | Nulo antes da janela completa ou quando não há baixas; zero é válido quando existem baixas e nenhuma alta | Razão |
| `advances` | Contagem de altas, somente após a janela completa | Contagem, painel separado |
| `declines` | Contagem de baixas, somente após a janela completa | Contagem, junto às altas |

A direção não usa fechamento anterior, volume, tamanho do corpo nem ativos diferentes. Uma janela de 20 barras com dojis continua tendo 20 barras, e não 20 candles direcionais. A primeira saída possível é a barra de índice 19 no padrão. A razão 1 representa igualdade das contagens; a linha-guia visual em 1 não foi adicionada. Denominador zero usa `null`, sem infinito ou valor arbitrário. Não é um sinal automático de compra/venda nem uma implementação das fichas multiativos 003/004.

## Arquitetura e disponibilidade

O cálculo incremental `AdvanceDeclineBars` fica em `market_components.py`, com fila limitada ao período e contadores inteiros: tempo constante por candle, memória O(período). A divisão usa o contexto Decimal50 do grafo/factory existente. `market_registry.py` concentra registro e apresentação, separando contagens da razão.

O indicador reutiliza o pipeline de análise independente, schema de parâmetros, seleção de saídas, snapshots, worker, persistência, paginação, gráfico e CSV/JSON. Os valores são conhecidos no fechamento de cada candle, sem preenchimento retroativo. Configurações e execuções têm estado próprio. Os intervalos existentes 1m/5m/1h são aceitos, sem fonte externa.

Na interface, escolha **Advance-decline ratio — candles de alta/baixa**, configure o período e selecione as saídas. O catálogo demo foi regenerado pelo exportador existente; o demo continua ilustrativo, sem motor matemático novo no navegador. CSV/JSON mantêm todos os valores e pontos originais; a visualização usa o conversor numérico já existente. O indicador não foi incorporado automaticamente às estratégias.

## Validação

**1.488 testes da API**, **onze integrações reais** MongoDB/Redis e **253 testes do frontend** aprovados. Dois testes HTTP opt-in do frontend continuam ignorados. Ruff, TypeScript, Prettier e builds conectado/demo aprovados.

A fixture `report_bar_ratio_reference.json.gz` congela **1.200 candles horários reais**, as razões do anexo 005 e contagens inteiras derivadas independentemente das comparações C/O, sem importar código da aplicação. Registra SHA-256 dos arquivos de origem. A extração foi repetida e comparada byte a byte. Todos os pontos e aquecimentos foram confrontados; referências float usam tolerância relativa 1e−9/absoluta 1e−8.

Testes manuais cobrem janela completa, inclusão/remoção de barras, doji ocupando posição, numerador/denominador zero, período 1, direção C/O versus fechamento anterior, independência de tamanho do corpo e volume, causalidade, precisão ambiente, isolamento, parâmetros inválidos e metadados. HTTP/worker cobre snapshot, seleção restrita de saídas e conclusão sem resultados financeiros. A integração MongoDB real reabre os 1.200 pontos e confere as três séries, sem eventos, patrimônio ou ledger.

Chrome com API/worker reais: indicador padrão e SMA2 de controle, recarga, zoom, desktop/celular e CSV/JSON completos. Todos os pontos exportados foram comparados com o anexo/contagens independentes; SMA2 final foi calculada separadamente. Foram percorridas **12 páginas reais de indicadores**, seis por formato (limite 200). Capturas finais inspecionadas; serviços próprios e banco exclusivo do ensaio removidos, sem limpar Redis ou bancos usuais.

## Reprodução e escopo restante

`python scripts/export_bar_ratio_reference.py --report-root ../candlelab-docs/relatorio_127_indicadores_tradingview --output tests/fixtures/report_bar_ratio_reference.json.gz` na API. A fonte é a ficha 005 e seus anexos completos no pacote documental local.

Continuam sem implementação específica: **003, 004, 021, 033, 035, 063, 066, 074, 083, 117 e 126**. Permanecem também as equivalências parciais, fontes externas/multiativos/derivativos, desenhos especializados, vínculo intrabar entre datasets/execução, composição de ordens/proteções, políticas financeiras uniformes, sessões trimestrais e ampliação de Ratings. Registros/versões do catálogo não equivalem a fichas únicas.
