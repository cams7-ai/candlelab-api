# Seleção de saídas e exportação de análises — 0.4.0

Registro histórico da etapa de saídas/exportação, de 25/11/2026. As contagens,
limitações e validações abaixo descrevem aquela etapa. Para o estado atual,
consulte a [entrega consolidada](entrega_consolidada_v0.4.0.md) e o
[fechamento das pendências](fechamento_pendencias_v0.4.0.md).
A [continuação com 31 novos registros de cálculo](indicadores_mercado_v0.4.0.md)
registra a etapa seguinte.

Atualizado em 25/11/2026. Esta continuação permite escolher as saídas de cada indicador e baixar as séries completas pela interface em CSV e JSON. Não acrescenta fórmulas: continuam **28 registros de cálculo**, **62 estratégias/componentes** e executores específicos para as **23 fichas**. O catálogo de 127 indicadores permanece parcialmente implementado.

## Seleção de saídas

O endpoint continua `POST /api/v1/sessions/{session_id}/analyses`. Cada seleção aceita o campo opcional `outputs`:

```json
{
  "indicators": [
    {
      "key": "macd",
      "indicator_id": "MACD@2",
      "parameters": {"fast": 12, "slow": 26, "signal": 9},
      "outputs": ["histogram"]
    },
    {
      "key": "forca",
      "indicator_id": "DMI@1",
      "parameters": {"period": 14},
      "outputs": ["adx", "plus_di", "minus_di"]
    }
  ]
}
```

- Omissão ou `null` conserva todas as saídas. As análises antigas continuam interpretadas dessa forma.
- Uma lista deve conter ao menos uma saída publicada pelo indicador. Saídas desconhecidas, duplicadas e valores de tipo incorreto são rejeitados antes de criar o processamento. O limite de lista é 32; o maior indicador atual possui 16 saídas.
- A lista é normalizada na ordem do registro. Alterar apenas a ordem não cria conteúdo distinto para idempotência. Selecionar todas equivale a omitir o campo.
- O campo ausente não é acrescentado ao JSON de snapshot. Isso conserva o formato anterior e os hashes das requisições antigas com todas as saídas.
- O grafo continua calculando a fórmula completa e suas dependências. Apenas as saídas selecionadas são publicadas nas séries, nos metadados e no snapshot. Seleção de saída não é uma nova fórmula ou atalho de cálculo.
- O diagnóstico `NO_VALID_VALUES:<chave>` considera somente as saídas selecionadas. Uma saída não escolhida com valor válido não esconde o aquecimento insuficiente da selecionada.

Por exemplo, selecionar apenas `adx` não publica ATR ou DI. Selecionar apenas `histogram` mantém as EMAs necessárias internamente. A identificação temporal dos pivôs continua na barra de confirmação, sem backfill; timestamps selecionados permanecem disponíveis na API e nos arquivos, sem serem desenhados como preço.

`INDICATOR_ANALYSIS@1`, `CANDLELAB_ANALYSIS@1` e `NO_ORDERS@1` permanecem compatíveis: o novo campo é opcional e o comportamento anterior não foi alterado. As análises continuam sem ordens ou resultados financeiros.

## Arquivos completos pela interface

Os botões **Exportar CSV** e **Exportar JSON** aparecem em análises concluídas na tabela da sessão. A interface busca novamente o processamento e seu dataset de origem, percorre todas as páginas de indicadores e só oferece o arquivo depois de concluir a leitura e as verificações. Não exporta apenas o trecho visível do gráfico nem a primeira página.

São conferidos o ID/hash do dataset, quantidade de candles, primeiro/último timestamp, ordem temporal e correspondência de colunas com os metadados. Falha em uma página, cursor repetido, conteúdo truncado ou divergência de metadados interrompe a exportação sem oferecer arquivo parcial. Uma mudança de sessão cancela a requisição; exportação e exclusão não são executadas simultaneamente pela interface.

### JSON

Contrato de arquivo `INDICATOR_SERIES_EXPORT@1`, com `availability=candle_close`, snapshot completo do processamento, dados descritivos do dataset e todos os pontos persistidos. Valores decimais continuam strings e valores ausentes continuam `null`. Seleção, versões, parâmetros, política, hash e metadados podem ser auditados no próprio arquivo.

### CSV

UTF-8 com BOM, separador vírgula, campos entre aspas e linhas CRLF. Colunas iniciais: `open_time_ms` e `open_time_utc`; em seguida, todas as saídas publicadas, identificadas pelo prefixo da seleção. A data ISO UTC representa a abertura usada como âncora; os cálculos ficam disponíveis no fechamento, não nesse instante de abertura.

Os valores são escritos diretamente das strings decimais, sem `Number`, arredondamento ou formatação de moeda. Zero é preservado e `null` vira campo vazio. O CSV não inclui os snapshots completos; use JSON quando precisar deles. Aplicativos que importam CSV podem converter números por conta própria; o JSON conserva explicitamente seu tipo string.

Os arquivos são gerados no navegador a partir da API paginada. Não foi criado serviço de exportação assíncrona, formato XLSX ou exportação de dados externos. O PDF continua registrando seleção/parâmetros e candles; não recebeu os painéis completos dos indicadores.

## Código e validação

A seleção foi acrescentada ao modelo de análise existente, sem duplicar fórmulas. O frontend usa os outputs publicados no catálogo para os checkboxes. `analysisExport.ts` concentra leitura paginada, verificações, serialização e download; a tela coordena estado, mensagens e cancelamento.

Os testes cobrem os 28 registros com seleção de saída, formato antigo dos snapshots, normalização, idempotência, validação, diagnóstico, publicação pelo worker, precisão decimal, zero/null, snapshots, paginação, falha intermediária, cursor repetido e bloqueio de arquivos incompletos. As integrações reais verificam persistência das saídas escolhidas após reconexão.

Regressão: **809 testes da API**, **quatro integrações reais** e **218 testes do frontend** aprovados. Dois testes HTTP antigos opt-in do frontend permanecem ignorados na suíte comum.

Resultados consolidados e ensaio de navegador estão na [documentação do frontend](../../candlelab-web/docs/). OpenAPI foi atualizado. A versão continua 0.4.0 e não houve dependências novas.

## Pendências

Demais indicadores dos 127; composição de estratégias com ordens/proteções; política financeira uniforme e sessões trimestrais; fontes externas, multiativos/derivativos/intrabarras; visualizações geométricas/deslocadas; grupo completo de Ratings e revisão versionada das divergências já documentadas. Selecionar saídas não corrige nem altera silenciosamente essas fórmulas.
