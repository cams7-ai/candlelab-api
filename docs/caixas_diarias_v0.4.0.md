# Caixas diárias UTC — Multi-time period charts — 0.4.0

Atualizado em 25/11/2026.

## Entrega e limites

A ficha **066 — Multi-time period charts** passa a ter o modo visual **Caixas diárias UTC**, calculado a partir dos candles carregados. Cada retângulo cobre os candles observados no dia e seus extremos H–L. O resumo informa o número de dias, os parciais e o OHLC do último dia. Contorno violeta contínuo identifica dia completo; âmbar tracejado identifica dia parcial. O texto “Dia parcial” aparece quando há pelo menos 70 pixels visíveis de largura para acomodá-lo.

O desenho é **retrospectivo**: o high/low final de um dia histórico só ficou disponível no encerramento desse dia. O modo não fornece uma série causal para estratégias. “Parcial” significa cobertura incompleta nos dados carregados, inclusive no começo da amostra; não depende do relógio atual nem implica atualização em tempo real. Dias inteiros ausentes não são inventados.

A cobertura é do exemplo **diário UTC** do relatório. Seleção de outros períodos, calendários de sessão, Heikin Ashi e exportação desse desenho para PDF continuam pendentes. Não representa equivalência integral com todas as opções nativas do TradingView. O PDF mantém a apresentação já existente; CSV/JSON do processamento não incorporam caixas ou OHLC agregados pela visualização.

Por ficha, são **120 indicadores com alguma implementação na API ou web, incluindo equivalências parciais**, e **sete sem implementação específica**: 003 Advance-decline line; 004 Advance-decline ratio; 033 Correlation coefficient; 035 Cumulative volume index; 063 Moon phases; 074 Open interest; 083 Price target. As 23 estratégias têm executores, com diferenças documentadas. O catálogo da API permanece em **123 registros de cálculo** e **62 estratégias/componentes**. Versão **0.4.0**, sem dependências novas ou migração.

## Uso e arquitetura

Marque **Caixas diárias UTC** no gráfico. A opção começa desligada e seu estado é local à instância, sem persistência ao recarregar. Pode ser usada com candles normais, Barras de Bollinger, indicadores, média visível e marcadores. Zoom, arraste e redimensionamento usam as coordenadas nativas. Caixas são recortadas pela área do gráfico e pela escala de preços corrente; não expandem o autoscale nem acrescentam timestamps ou séries.

`utcDayBoxes.ts` agrega o dataset uma vez, sob demanda, em O(N). Compara preços decimais em BigInt, preservando strings de OHLC; a conversão para Number ocorre somente na geometria, como no gráfico de preços existente. `candlePrice.ts` centraliza o parser também usado pela média visível. Cada dia completo exige primeiro candle na meia-noite, último fechamento no fim do dia e contagem correspondente à resolução. Timestamps devem ser seguros, crescentes e alinhados; duração uniforme deve dividir o dia UTC, e OHLC deve ser válido. A função recusa fonte incoerente. Lacunas dentro de um dia produzem parcial; o importador público continua com sua validação de continuidade.

`utcDayBoxesPrimitive.ts` usa a API pública de primitiva da biblioteca instalada, desenhando atrás dos preços. Uma busca binária seleciona apenas os dias que intersectam o viewport; a geometria respeita DPR. As bordas de meia barra são derivadas dos centros inteiros e do espaçamento: a versão instalada retorna zero para índices lógicos fracionários. A primitiva é reutilizada ao alternar o controle e removida no descarte do gráfico. `UTCDayBoxesSummary.tsx` mantém apresentação separada de cálculo/renderização.

Não houve mudança do runtime da API, endpoints, schemas, snapshots, sinais, ordens ou resultados financeiros. Os 85 arquivos Python de produção conferem com a base anterior. A suíte completa pytest da API não foi reexecutada nesta etapa; o fluxo real API/worker foi exercitado no ensaio do navegador.

## Validação

- TypeScript, Prettier, Ruff do extrator e builds conectado/demo aprovados.
- **286 testes do frontend aprovados**, dois HTTP opt-in ignorados; após a correção de coordenadas, os 26 testes dos módulos afetados foram repetidos e aprovados.
- Fixture independente por Decimal com 1.200 candles: **51 dias, 49 completos e dois parciais**. Cinquenta dias conferem com o anexo 066; o primeiro é recalculado pelo prefixo efetivamente carregado. Hashes das duas fontes registrados e reextração byte a byte idêntica.
- Testes cobrem resoluções de 1min/5min/1h, meia-noite, início/fim parcial, lacunas, preços além da precisão Number, entrada inválida, ausência de mutação, interseção do viewport, contornos, DPR 1/2, índices inteiros, fonte sem coordenadas e descarte.
- Comparação da média visível antes/depois: **1.232 janelas idênticas**, incluindo limites fracionários e janelas vazias.
- Chrome com API e worker reais: conferência do resumo diário, alternância sem recriar canvas, contornos com largura positiva, média visível/zoom/arraste, candles normais e pavios largos, desktop 1440px e celular 390px sem overflow.
- Backtest com 40 compras e 40 vendas simuladas preservou marcadores e snapshot. CSV/JSON percorreram 12 páginas reais, seis por formato, mantendo apenas a SMA2 de controle e seus metadados. Snapshots permaneceram estritamente idênticos. Processos próprios e banco exclusivo do ensaio foram removidos.

Fixture: `src/test/fixtures/daily_boxes_reference.json`, reutilizando os candles de `visible_average_reference.json`. Extração: `scripts/export_daily_boxes_reference.py`. Ensaio: `scripts/validate-daily-boxes.cjs`, com `CANDLELAB_VISUAL_TEST=1`, frontend 15175 e API/worker 18004 em banco exclusivo. Evidências em `docs/` no projeto web.
