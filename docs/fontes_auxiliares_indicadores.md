# Fontes auxiliares para análises de indicadores

Atualizado em 05/12/2026.

Em Novo processamento → Análise de indicadores, o carregamento de fontes usa o mesmo formulário da tela Candles, em um modal com as abas **Buscar na Binance** e **Enviar JSON**. Ativo, intervalo e período inicial são definidos pelo estudo. Após carregar, a fonte é selecionada no indicador, sem iniciar o processamento nem perder os parâmetros. A fonte pode ser escolhida também entre datasets já carregados.

## Requisitos por indicador

| Indicadores | Fonte | Sessão principal |
|---|---|---|
| `PRIOR_DAY_VOLUME_PROFILE@1` | 1m do mesmo ativo, cobrindo cada dia UTC anterior completo | Intervalos cujos candles permaneçam dentro de um dia UTC |
| `UP_DOWN_INTRABAR@1`, `VOLUME_DELTA_INTRABAR@1`, `CVD_INTRABAR@1` | 1m do mesmo ativo, cobrindo todos os minutos até o fechamento principal | 1m, 5m ou 1h |
| `RETURN_CORRELATION@1`, `CORRELATION@2` | Candles do ativo de comparação | Mesmo intervalo e timestamps da sessão |
| `BREADTH_LINE@1`, `BREADTH_RATIO@1`, `BREADTH_CVI@1` | Uma fonte para cada ativo de `universe_json` | Mesmo intervalo e timestamps da sessão |

## Indicadores intrabar

Em uma sessão de 5m ou 1h, a duração agregada deve ser, respectivamente, 5 ou 60 minutos. Ao adicionar o indicador, a interface configura esse valor e bloqueia o envio em caso de incompatibilidade. Outros intervalos principais permanecem indisponíveis. Em sessões de 1m, continua possível escolher agregação de 5 ou 60 minutos e usar os próprios candles, sem fonte auxiliar.

A fonte de CVD precisa iniciar à meia-noite UTC do primeiro dia da sessão ou antes. Os demais intrabar precisam cobrir o início do bloco agregado. A aquisição já preenche esses limites. O servidor valida o relógio, a continuidade e a cobertura antes de enfileirar. O worker verifica o hash salvo e lê os minutos em ordem até o fechamento de cada candle principal. O resultado é associado à abertura do candle principal e disponibilizado no fechamento. Não há utilização de minutos futuros, preenchimento de lacunas ou substituição por volume por agressor.

A fórmula original permanece inalterada. Quando a fonte contém histórico anterior adicional, ele também é consumido em ordem, preservando a direção anterior dos dojis e o estado diário do CVD. `bar_open_time_ms` identifica o bloco agregado. As saídas selecionadas, a precisão Decimal50 e o fluxo de exportação são preservados.

```json
{
  "indicators": [{
    "key": "delta",
    "indicator_id": "VOLUME_DELTA_INTRABAR@1",
    "parameters": {"aggregate_minutes": 60}
  }],
  "dataset_sources": {"delta": {"BTCUSDT": "ID_DATASET_1M"}}
}
```

## Correlação e breadth

Cada seletor oferece **Carregar candles de ATIVO**, abrindo o modal com aquele símbolo e o intervalo da sessão fixos. Carregar um segundo ativo preserva o primeiro vínculo. Alterar o ativo de comparação ou o universo remove vínculos anteriores para evitar reutilizar fontes incompatíveis.

O servidor recorta datasets vinculados aos timestamps da sessão antes de persistir os snapshots. Assim, uma fonte já carregada pode conter candles anteriores ou posteriores adicionais. Os candles necessários devem coincidir exatamente em abertura e fechamento; dados ausentes são rejeitados. O contrato dos snapshots JSON manuais permanece exigindo cobertura exata.

No modo de fontes vinculadas, todas as fontes do universo precisam ser selecionadas; não se mistura universo parcialmente vinculado com snapshot manual. Um JSON importado pelo modal é um arquivo de candles Binance de 12 campos por linha, diferente dos snapshots manuais de comparação ou universo.

`policy.analysis_sources` registra ID, ativo, intervalo e hash das fontes. Essa política participa da chave de cache. Datasets vinculados não podem ser excluídos enquanto forem referenciados por análises.

## Verificação

Os testes `test_intrabar_sources.py` da API comparam os três indicadores com o grafo original em 1m, nos fechamentos de 5m e 1h. Verificam prefixos sem dados futuros, lacunas, duplicatas, cobertura, CVD desde meia-noite, agregação incompatível, hashes, API/worker e recorte multiativos. No frontend, `profileSources.test.tsx` cobre os modais, aquisição/importação, seleção automática e preservação de múltiplos vínculos.

## Limite total de aquisição

O padrão de `CANDLELAB_MAX_CANDLES` é 300.000, incluindo `.env.example` e Compose. O período de 10/06/2026 00:00 a 23/11/2026 23:59 UTC, em 1m, exige 240.480 candles e cabe nesse limite. O limite por requisição continua separado: no máximo 1.000 candles por página da Binance, com padrão de até 500.

`GET /api/v1/instruments` publica `acquisition_limits`, com o limite total configurado, o máximo por requisição e a duração de cada intervalo em milissegundos. O formulário compartilhado mostra a estimativa do período e bloqueia uma busca que exceda o limite da API. A estimativa considera as aberturas UTC inclusivas, o alinhamento à grade e somente candles já fechados. A mesma validação é executada na API antes da primeira chamada à Binance; a verificação acumulada durante o download é mantida como proteção adicional.

Uma fonte já carregada pode ser reutilizada mesmo que ultrapasse o teto de uma nova aquisição. Nesse caso, o novo download permanece bloqueado. Após alterar a configuração de limite, recarregue a API e o worker e atualize a página para obter os valores atuais. O limite de tamanho de arquivo JSON permanece independente do limite de candles.
