# Análise independente de indicadores — 0.4.0

Registro histórico da primeira etapa de análise independente, de 25/11/2026.
As contagens, limitações e resultados abaixo descrevem aquela etapa. Para o estado
atual (137 cálculos e 64 estratégias/componentes), consulte a
[entrega consolidada](entrega_consolidada_v0.4.0.md), o
[fechamento das pendências](fechamento_pendencias_v0.4.0.md) e os
[exemplos HTTP atuais](../README.md#análises-independentes-de-indicadores--050).
A [continuação com seleção de saídas e CSV/JSON](saidas_exportacao_v0.4.0.md)
registra a etapa seguinte.

Na entrega de 25/11/2026, os **28 registros de cálculo existentes** passaram a poder ser processados sem escolher uma estratégia de trading. Não foram acrescentadas fórmulas nesta etapa. O catálogo então continha **62 estratégias/componentes**, incluindo executores específicos das **23 fichas**; os 127 indicadores estavam parcialmente implementados.

## Contrato HTTP

```http
POST /api/v1/sessions/{session_id}/analyses
Content-Type: application/json
Idempotency-Key: uma-chave-unica
```

```json
{
  "indicators": [
    {"key": "media_curta", "indicator_id": "SMA@1", "parameters": {"period": 10}},
    {"key": "media_longa", "indicator_id": "SMA@1", "parameters": {"period": 30}},
    {"key": "forca", "indicator_id": "RSI@1", "parameters": {"period": 14}}
  ]
}
```

Resposta HTTP 202: processamento com `kind=analysis`, `strategy_id=INDICATOR_ANALYSIS@1`, `status=queued` e `summary=null`. O identificador interno não aparece no catálogo de estratégias e não pode ser enviado como estratégia de trading no endpoint `/runs`. A criação tem endpoint próprio; acompanhamento, listagem, séries, paginação e exclusão reutilizam os endpoints existentes de processamentos.

- Entre **1 e 8 seleções**, cada uma com chave única de até 32 caracteres: letra minúscula inicial, letras minúsculas, números ou sublinhados.
- IDs, versões, saídas, defaults e schemas vêm de `GET /api/v1/indicators`.
- A mesma fórmula pode ser selecionada mais de uma vez. Chaves diferentes preservam resultados separados, inclusive com períodos diferentes. Configurações idênticas compartilham um nó do grafo e atualizam uma vez por candle.
- Parâmetros desconhecidos, chaves duplicadas, ID inexistente, contadores booleanos e valores fora dos limites são rejeitados antes de criar a tarefa. Defaults são normalizados na criação.
- A chave de idempotência segue o escopo da sessão já usado pelos processamentos. Repetir a mesma requisição retorna o mesmo processamento; reutilizar a chave para outro conteúdo retorna 409.

O snapshot guarda a seleção normalizada em `parameters.indicators_json`, como JSON do objeto de requisição, preservando a compatibilidade com os parâmetros escalares existentes. Não é necessário enviar JSON dentro de string no endpoint novo. Versões dos indicadores, parâmetros e metadados ficam registrados na tarefa; o dataset mantém seu hash de conteúdo.

## Execução e resultados

O worker identifica o contrato `INDICATOR_ANALYSIS@1` e usa `CANDLELAB_ANALYSIS@1` com política `NO_ORDERS@1`. O grafo de indicadores é o mesmo usado pelas estratégias, com contexto Decimal e estado próprio por execução. Não há cópia das fórmulas para o frontend.

Há um ponto por candle, desde o início do dataset. Uma saída recebe prefixo de seleção, como `media_curta__value`; valores indisponíveis por aquecimento ou denominador nulo continuam `null`. Os valores são conhecidos no fechamento e nunca são deslocados retroativamente. Pivôs permanecem ancorados na barra de confirmação; sua origem temporal aparece em `pivot_time_ms` sem criar conhecimento antecipado.

A análise não cria sinais, operações, patrimônio, ledger financeiro ou avaliações de compra/venda. `summary` permanece `null`, mesmo com `status=completed`; séries `events` e `equity` são vazias. Caixa, taxa e passo do instrumento não entram nas fórmulas. O passo e a versão do instrumento continuam no contexto do processamento, mas não provocam execução de ordens. Registros antigos sem `kind` são expostos como `backtest` por padrão.

Se nenhuma saída de uma seleção produzir valor válido em todo o dataset, `diagnostics` inclui `NO_VALID_VALUES:<chave>`. Isso não significa necessariamente erro: pode ser aquecimento insuficiente ou condição degenerada. Valores parcialmente válidos continuam disponíveis; não se promete que todas as saídas de um indicador terminem aquecidas.

## Apresentação

Os metadados persistidos definem nome, unidade, painel e estilo de cada saída. Médias, bandas, canais, SAR e valores Ichimoku usam o painel de preço; RSI/Estocástico usam limites 0–100; rating/votos usam −1 a 1; MACD conserva histograma; ATR e estados têm painéis próprios quando necessário. Seleções distintas não compartilham escalas de osciladores por acidente.

`pivot_time_ms` é mantido na API como `timestamp_ms` e não é desenhado como linha de preço. Ichimoku continua causal e sem deslocamento visual. Esta etapa não acrescenta gráficos geométricos ou nuvens projetadas.

## Arquitetura e compatibilidade

`domain/analysis.py` contém seleção validada, metadados e coordenação do grafo, sem dependência de transporte ou banco. `Service.analyze` cria a tarefa e o snapshot; o worker reaproveita leases, fencing e publicação de resultados. O armazenamento acrescenta o discriminador de tipo com default de backtest. Os caminhos de trading e suas versões numéricas conservam o comportamento anterior.

O frontend oferece a terceira opção **Análise de indicadores** em Novo processamento. Formulários vêm dos schemas, aceitam múltiplos períodos, permitem remover seleções e validam ao enviar. Reabrir a URL recupera as séries e os parâmetros persistidos. O histórico deixa de oferecer controles de sinais/execuções para análises e marca métricas financeiras como não aplicáveis.

O PDF identifica a análise e registra seleção, parâmetros e candles, sem métricas financeiras. **O PDF não exporta as séries numéricas nem os painéis completos dos indicadores**; esses dados permanecem na interface e no endpoint paginado de séries. O modo demonstração informa HTTP 503 ao tentar analisar: exige API/worker conectados, sem cálculos fictícios apresentados como reais.

## Validação e limites

Regressão: **774 testes da API**, **quatro integrações reais** e **210 testes distintos do frontend** aprovados. Quatro integrações ficam ignoradas na suíte sem configuração externa e são executadas separadamente com MongoDB/Redis. Dois testes antigos opt-in do frontend permanecem ignorados.

Os testes novos verificam os 28 indicadores contra o grafo original, parâmetros normalizados, isolamento de seleções, causalidade por prefixos, metadados, validação, idempotência, paginação, ausência de ordens/finanças, limpeza por exclusão e persistência após reconexão. Os cálculos continuam cobertos pelas referências independentes existentes; esta etapa não altera as fórmulas nem cria nova referência a partir delas.

Ruff, TypeScript, Prettier, OpenAPI e builds normal/demo verificados. O roteiro e as evidências de Chrome com API/worker reais estão na [documentação do frontend](../../candlelab-web/docs/).

Permanecem as divergências já registradas, como as sementes versionadas e o grupo MAs local de Ratings com voto Ichimoku neutro. Também permanecem demais indicadores dos 127, composição de ordens/proteções, política financeira documental uniforme, sessões trimestrais, fontes externas e apresentações adicionais. Não há execução de ordens em exchange ou dados externos fabricados.
