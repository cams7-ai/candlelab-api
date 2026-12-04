# Barras de Bollinger — corpo e pavios largos — 0.4.0

Atualizado em 25/11/2026.

## Entrega e contagem

A ficha **021 — Barras de Bollinger** foi implementada como modo de apresentação do OHLC na web: corpo e pavios têm a mesma largura visual, com cores distintas. São os mesmos candles do gráfico normal; esta ficha não calcula Bandas de Bollinger, desvios, sinais ou novos preços.

Por ficha, são **119 indicadores com alguma implementação na API ou web, incluindo coberturas parciais**, e **oito sem implementação específica**. As 23 estratégias têm executores, com diferenças documentadas. O catálogo da API permanece em **123 registros de cálculo** e 62 estratégias/componentes; não foi criado cálculo de execução para uma mudança de desenho. Versão mantida em **0.4.0**, sem dependências novas, migrações ou alterações do runtime da API.

## Uso

No gráfico, marque **Barras de Bollinger**. A opção começa desligada. O botão **Últimos 60** reproduz a janela de 60 candles horários do anexo; em datasets menores, usa o histórico disponível. Zoom, arraste e ajuste da janela continuam disponíveis. Desmarcar restaura os candles normais sem recriar o gráfico ou alterar a janela.

O estado é local à instância do gráfico e não persiste após recarregar a página. O modo pode ser usado junto a indicadores, média visível e marcadores de sinais/execuções. Os controles deixam explícito que são os mesmos OHLC, sem cálculo de bandas estatísticas.

Não altera os candles armazenados, snapshots, parâmetros, sinais, resultados financeiros ou CSV/JSON do processamento. O PDF conserva seu desenho OHLC padrão e a política de agregação já existente; ele não exporta este estilo do viewport. Exportação específica do estilo para PDF não faz parte desta etapa.

## Renderização e reutilização

`bollingerBars.ts` implementa uma série customizada pela API pública da versão instalada do Lightweight Charts. Usa o Fancy Canvas fornecido pela biblioteca, sem dependência de runtime adicional. A mesma largura em pixels físicos é aplicada à faixa H–L e ao corpo O–C: 0,62 × espaçamento entre barras × fator de agregação visual × DPR, arredondada com mínimo de um pixel. A largura acompanha zoom e densidade de pixels.

O intervalo completo H–L é desenhado primeiro, em azul translúcido (`#567caa40`); o corpo é desenhado depois, em verde para C>=O e vermelho para C<O. Dojis continuam visíveis com altura mínima de um pixel. A geometria usa OHLC convertido para Number, como o gráfico anterior, sem transformar preços; apenas coordenadas do bitmap são arredondadas. Fonte original e valores decimais do backend permanecem intactos.

O renderer percorre somente as barras do recorte fornecido pela biblioteca. Extremos e fechamento são retornados para escala/crosshair; whitespace e coordenadas indisponíveis não geram geometria falsa. Quando a biblioteca solicitar agregação visual, o reducer preserva a abertura mais antiga, máxima, mínima e fechamento mais recente. Isso não muda dados nem a execução intrabar.

A série nativa de preços permanece como origem de dados, escala, rótulo de último preço, marcadores e média visível. No modo largo, sua geometria de candles fica transparente/sem pavio e a série customizada desenha os blocos; a linha do último preço mantém a cor correspondente. A customizada não cria rótulo de preço adicional e fica abaixo das linhas dos indicadores. Desativar oculta somente a customizada e restaura as cores/pavios normais.

A série customizada é criada sob demanda e reutilizada em alternâncias. Não recria canvas nem marcadores ao trocar o modo. O descarte do gráfico libera os dados do renderer e invalida o controlador de estilo. A matemática de indicadores permanece separada da apresentação.

## Referência e validação

**276 testes do frontend aprovados**, com dois testes HTTP opt-in ignorados. TypeScript, Prettier e builds conectado/demo aprovados. O exportador Python da fixture também passou no Ruff.

`bollinger_bars_reference.json` registra convenções e os **60 OHLC reais** do anexo 021, com hashes das fontes. Reutiliza a matriz de 1.200 candles já congelada em `visible_average_reference.json`, evitando duplicar o dataset. O roteiro verifica a igualdade de todas as 60 barras entre as duas referências. Extração repetida e conferida byte a byte, sem importar código da aplicação.

Testes cobrem igualdade da largura de corpo/pavio em DPR 1, 1,5 e 2, cores, doji, recorte da área visível, OHLC do anexo, escala/crosshair, ausência de mutação, coordenadas indisponíveis, descarte e agregação visual. O teste do componente confere alternância sem recriar gráfico/marcadores, camada dos indicadores, seleção das últimas 60 barras e restauração dos candles.

Chrome com API/worker e MongoDB/Redis reais comparou modos largo/normal em desktop e celular. Conferiu canvas original preservado, média visível, amostra de 60 barras, zoom/arraste, ausência de overflow e snapshot de análise estritamente idêntico. CSV/JSON percorreram **12 páginas reais**, seis por formato, preservando somente a SMA2 de controle e seus metadados.

Um backtest `TV_CONSECUTIVE_UP_DOWN@1` executado com o backend/worker reais gerou **40 compras e 40 vendas simuladas**. Os marcadores de sinais e execuções foram conferidos visualmente no modo largo, mantendo o snapshot/resultados idênticos antes/depois da alteração visual. Capturas finais inspecionadas; processos próprios e banco exclusivo do ensaio removidos, sem limpar Redis ou bancos usuais.

**A suíte completa da API e integrações pytest não foram reexecutadas nesta etapa**, pois seu runtime permaneceu idêntico; o fluxo foi conferido com backend/worker reais no navegador. As contagens anteriores da API não representam uma nova execução desta etapa.

## Reprodução e pendências

Fixture, a partir de `candlelab-web`: `python scripts/export_bollinger_bars_reference.py --report-root ../candlelab-docs/relatorio_127_indicadores_tradingview --output src/test/fixtures/bollinger_bars_reference.json`. Usa apenas a biblioteca padrão Python; a matriz compartilhada da ficha 117 deve corresponder ao mesmo dataset de origem.

Continuam sem implementação específica **003, 004, 033, 035, 063, 066, 074 e 083**. Permanecem equivalências parciais, desenho retrospectivo do Zigzag, apresentações especiais no PDF, fontes externas/multiativos/derivativos, vínculo intrabar entre datasets/execução, composição de ordens/proteções, políticas financeiras uniformes, sessões trimestrais, ampliação de Ratings e apresentações sazonais adicionais.
