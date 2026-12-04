# Visible Average Price — média da janela visível — 0.4.0

Atualizado em 25/11/2026.

## Entrega e contagem

A ficha **117 — Visible average price** foi implementada como **visualização retrospectiva na web**, calculada a partir dos fechamentos dos candles efetivamente visíveis. A média acompanha zoom, rolagem, ajuste da janela e troca da fonte de candles. O controle começa desligado e pode ser usado no gráfico da sessão, inclusive junto a análises ou backtests existentes.

Por ficha, passam a ser **118 indicadores com alguma implementação na API ou web, incluindo coberturas parciais**, e **nove sem implementação específica**. As 23 estratégias têm executores específicos; as diferenças de equivalência/política financeira continuam documentadas.

O catálogo da API permanece em **123 registros de cálculo**, com 62 estratégias/componentes. Não foi criado registro de execução para esta visualização dependente do viewport. Versão mantida em **0.4.0**, sem dependências novas, migrações ou alterações dos cálculos, regras de trading, endpoints ou snapshots da API.

## Uso e convenções

No gráfico, marque **Média visível**. Uma linha tracejada exibe a média e o resumo informa quantidade de candles, média até 12 casas e primeiro/último timestamp da amostra. Esses timestamps correspondem às **aberturas** dos candles, em UTC.

**Últimos 240** reproduz a amostra gráfica do anexo 117; em datasets menores, usa os candles disponíveis. **Ver tudo** calcula a média de todo o dataset mostrado. Zoom, arraste horizontal e redimensionamento recalculam a amostra. Desmarcar a opção oculta a linha e o resumo; a escolha é local à instância do gráfico e não persiste após recarregar a página.

São incluídos os candles cujos centros estão dentro dos limites lógicos visíveis, com bordas inclusivas, limitados ao dataset carregado. Uma tolerância de 1e−9 índice lógico absorve ruído de coordenadas. Candles parcialmente cortados cujo centro está fora ficam excluídos. Ao deslocar uma janela com limites fracionários, a contagem pode variar em uma barra; o resumo informa a contagem real. Área sem candles válidos não publica uma média.

A fonte é **close**, como no anexo. A linha é retrospectiva: a média usa todos os fechamentos da janela escolhida, inclusive os posteriores ao início daquela janela. Não representa uma série causal conhecida no primeiro candle. Não integra ordens, sinais, patrimônio, séries persistidas ou CSV/JSON/PDF do processamento; essas exportações conservam o contrato anterior. Outras fontes de preço e exportação específica do viewport não foram adicionadas.

## Precisão e arquitetura

`visibleAverage.ts` prepara somas prefixadas decimais com BigInt, sem somar preços em ponto flutuante. A preparação é feita sob demanda, uma vez por fonte/instância do gráfico, em O(N) de tempo/memória; consultas da janela usam diferença de dois prefixos, em O(1). Os preços aceitos são positivos, até 12 casas e módulo até 10^12, coerentes com os limites dos dados da API. Fonte inválida ou timestamps fora de ordem deixam o cálculo indisponível.

A soma é exata. Somente a média visual é arredondada a **12 casas decimais, metade para par (HALF_EVEN)**. A string do resumo preserva esse resultado, com vírgula visual; coordenadas/etiqueta do canvas usam Number e a formatação gráfica existente. Não é uma alteração da política Decimal50 dos indicadores executados pela API.

`Chart.tsx` mantém estado, linha de preço e assinatura de mudança da janela. Atualizações reutilizam o mesmo gráfico/linha. Ao desmontar, remove assinatura e linha; callbacks antigos ficam inativos. A troca de candles recria o índice para a nova fonte. Os candles originais não são alterados. A lógica matemática fica em módulo separado da apresentação.

## Referência e validação

**268 testes do frontend aprovados**, com dois testes HTTP opt-in ignorados. TypeScript, Prettier e builds conectado/demo aprovados. O exportador Python da fixture também passou no Ruff.

A fixture `src/test/fixtures/visible_average_reference.json` preserva **1.200 candles horários reais** e a média retrospectiva das **últimas 240 barras** do anexo 117. Preserva hashes do dataset e anexo, timestamps da amostra e a referência **62469.48741666667**. Resultado visual com arredondamento decimal: **62469.487416666667**. O confronto usa tolerância absoluta 1e−8 contra a referência float; a extração foi repetida e conferida byte a byte, sem importar cálculos da aplicação.

Testes cobrem soma decimal, metade para par, valores próximos do limite, limites fracionários/externos, janela vazia, preços inválidos, timestamps fora de ordem, ausência de mutação, atualizações do viewport sem recriar o gráfico, troca de fonte, opção desligada, seleção das últimas 240 barras e descarte de callbacks/linha.

Chrome 158 com API/worker e MongoDB/Redis reais conferiu **sete janelas**: inicial, 240 do anexo, zoom, arraste, período completo, desktop e celular. Quantidade, timestamps e média foram recalculados independentemente para cada janela. Foram verificados teclado, alternância da opção, ausência de overflow horizontal, linha/resumo e capturas finais. Snapshot do processamento permaneceu estritamente idêntico antes/depois.

CSV/JSON percorreram **12 páginas reais**, seis por formato, conservando somente a série SMA2 de controle e seus metadados, sem a média do viewport. O ensaio encerrou os processos próprios e removeu seu banco exclusivo, sem limpar Redis ou bancos usuais.

**A suíte completa da API e as integrações pytest não foram reexecutadas nesta etapa**, pois seu código de runtime permaneceu idêntico; o fluxo foi validado com backend/worker reais no navegador. As contagens anteriores de 1.506 testes da API e doze integrações são registro da etapa anterior, não desta execução.

## Reprodução e pendências

Fixture: `python scripts/export_visible_average_reference.py --report-root ../candlelab-docs/relatorio_127_indicadores_tradingview --output src/test/fixtures/visible_average_reference.json`, a partir de `candlelab-web`. O roteiro usa apenas a biblioteca padrão Python.

Continuam sem implementação específica **003, 004, 021, 033, 035, 063, 066, 074 e 083**. Permanecem equivalências parciais, desenho retrospectivo do Zigzag, fontes externas/multiativos/derivativos, desenhos especializados, vínculo intrabar entre datasets/execução, composição de ordens/proteções, políticas financeiras uniformes, sessões trimestrais, ampliação de Ratings e apresentações sazonais adicionais.
