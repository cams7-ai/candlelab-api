# Correções de regras na 0.4.0

Data: 24/11/2026. Complemento à refatoração estrutural já entregue. Este documento registra os testes da etapa de correções versionadas; veja também o [estado consolidado posterior](estado_v0.4.0.md).

## Versões publicadas

Foram acrescentados cinco IDs, mantendo os 34 anteriores. O catálogo passa a ter 39 itens: quatro legados, 27 individuais/componentes e oito combinações.

| Nova versão              | Correção                                                                                             |
| ------------------------ | ---------------------------------------------------------------------------------------------------- |
| `BOLLINGER_RECOVERY@2`   | Recuperação aceita somente com fechamento entre as bandas inferior e superior, incluindo as bordas.  |
| `MEAN_REVERSION@2`       | Aplica a recuperação corrigida, mantendo o filtro ADX e as saídas anteriores.                        |
| `RSI_BOLLINGER@2`        | Aplica a recuperação corrigida junto ao cruzamento RSI. A receita referencia `BOLLINGER_RECOVERY@2`. |
| `RANKING_CONFIRMATION@2` | BTC precisa pertencer ao universo após o filtro de liquidez, além de satisfazer top N e ROC.         |
| `MOMENTUM_RANKING@2`     | Usa a elegibilidade corrigida na receita de Momentum. A receita referencia `RANKING_CONFIRMATION@2`. |

Os IDs `@1` continuam reproduzindo as regras anteriores. O catálogo os identifica como históricos em `limitations`, informando qual versão usar em novas análises. Configurações salvas, grupos, runs e tarefas antigas não são migrados automaticamente. As versões novas mantêm o nome base da estratégia, sem o sufixo “— corrigida (v2)”; a versão continua identificada pelo ID `@2`.

## Semântica

No ranking corrigido, um BTC excluído por liquidez recebe `rank: null` e não pode autorizar entrada, independentemente de top N ser maior que o tamanho do universo. A receita encerra a posição quando perde elegibilidade, conforme sua regra já existente. O componente de confirmação continua sendo um filtro de entrada nas combinações livres; não fabrica votos de venda.

A comparação de liquidez é inclusiva (`>= min_liquidity`), enquanto o ROC precisa superar estritamente o mínimo. A validação de dataset BTCUSDT e a cobertura dos snapshots auxiliares também se aplicam aos IDs novos, inclusive em composições.

Em Bollinger, a regra continua observada no fechamento e executada posteriormente pelo motor. A correção não transforma a execução em ordem stop intrabar nem muda o alvo na média, as taxas, o stop percentual ou a simultaneidade da confirmação RSI.

## Implementação

`domain/rule_updates.py` registra as versões corrigidas e suas receitas. O contexto de avaliação leva `rule_version` para as duas funções compartilhadas. Os cálculos de indicadores permanecem iguais e podem ser compartilhados pelo grafo. Os testes de regressão histórica não foram regenerados para aceitar diferenças.

A identificação de metadados e componentes compatíveis passou a tratar explicitamente a parte anterior a `@`, preservando os IDs completos para resolução, armazenamento e replay. Versões desconhecidas continuam rejeitadas pelo registro.

## Validação

- 549 testes sem integrações externas passaram; um teste de aceitação foi ignorado por ausência do anexo histórico; três integrações foram executadas separadamente.
- Os três testes de integração com MongoDB 7.0.16 e Redis 7.4.2 reais passaram. Incluem concorrência, reconexão, idempotência, fencing de worker, cache/fallback e persistência de todas as versões publicadas.
- Os 110 hashes históricos de resultado completo permanecem aprovados e inalterados.
- Testes novos cobrem liquidez abaixo/no/acima do limiar, top N ampliado, limites das bandas, recuperação normal, overshoot, composição, dataset incompatível e persistência da versão/metadados.
- Ruff e formatação aprovados; OpenAPI regenerado.

As integrações criaram bancos `candlelab_test_<UUID>` e chaves exclusivas de teste, removidos pelos fixtures. A validação HTTP do frontend usou outra API/worker temporários com banco `candlelab_validation_v040_<UUID>` e somente candles sintéticos; não houve negociação ou acesso a uma exchange.

Consulte também a [validação integrada do frontend](../../candlelab-web/docs/validacao_integrada_v0.4.0.md) a partir da organização de repositórios irmãos. Naquela etapa, a ferramenta retornou que o host de acesso ao navegador estava indisponível. A passagem de testes em jsdom não foi apresentada como prova de renderização visual real. A inspeção foi concluída posteriormente com Chrome e Playwright locais; veja [relatório visual](../../candlelab-web/docs/validacao_visual_v0.4.0.md).
