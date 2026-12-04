# Arquitetura 0.4.0

Escopo confirmado: refatoração estrutural e migração dos recursos atuais, preparando a expansão. Esta versão não implementa o conjunto integral de 127 indicadores nem as 23 estratégias do relatório TradingView.

## Separação de responsabilidades

- `domain/indicators/`: primitivas numéricas por família; o `__init__.py` preserva os imports históricos. `runtime.py` declara parâmetros, fontes, saídas e políticas de inicialização de dez cálculos já existentes.
- `domain/strategy_features.py`: dependências de cálculo por estratégia/componente, incluindo receitas. Uma regra não precisa construir todos os indicadores do catálogo.
- `domain/individual_rules.py`: decisões individuais; `components.py` mantém as regras compartilhadas e receitas.
- `domain/tutorial_catalog.py`: parâmetros e descrições do catálogo, separados da execução.
- `domain/tutorial.py`: coordenação de contexto, avaliação, risco e estado da estratégia.
- `domain/risk.py`: funções de stop percentual e trailing ATR, com a ordem de aplicação mantida pelo coordenador.
- `domain/orders.py`: intenção de execução validada e funções puras de preço limite e tamanho da compra. Mercado, limite, confirmação maker e orçamento parcelado preservam as políticas anteriores. Tipos não suportados, como stop de entrada, são rejeitados em vez de executados como mercado.
- `domain/series.py`: contrato tipado de apresentação, separado do indicador e da estratégia.

## Grafo de indicadores

`IndicatorGraph` pertence a uma execução/dataset. `engine.simulate` vincula o mesmo grafo às folhas de combinações, inclusive aninhadas, antes do primeiro candle. Um ID e uma configuração validada identificam um nó. Pedidos idênticos no mesmo candle reutilizam o resultado, sem atualizar novamente a recorrência. Configurações diferentes têm estados distintos. O cache retorna cópias dos mapas de saída, e não compartilha carteiras, posições, stops ou estado entre estratégias.

As dependências são fixadas pelos consumidores desde o primeiro candle. Ordem temporal regressiva, conteúdo conflitante no mesmo timestamp e dependência iniciada tardiamente são rejeitados. Não existe cache global entre runs. O reaproveitamento ocorre por cálculo completo registrado; subcomponentes internos de MACD/Bollinger não são automaticamente deduplicados com outros nós.

## Catálogo técnico

`GET /api/v1/indicators` retorna `contract_version: "INDICATORS@1"` e dez IDs:

`SMA@1`, `EMA@1`, `RSI@1`, `BOLLINGER@1`, `VOLATILITY@1`, `MACD@1`, `ROC@1`, `DONCHIAN@1`, `VOLUME_MEAN@1`, `VWAP@1`.

Cada item declara nome, schema, padrões, campos de saída, fonte e inicialização. O endpoint informa os cálculos migrados; não oferece um novo processamento independente, seletor de 127 indicadores ou execução dos scripts documentais. `VOLATILITY@1` calcula ATR e ADX conjuntamente.

## Metadados de apresentação

Novas runs recebem `series_metadata` na criação. O snapshot associa cada chave de série a `label`, `unit`, `pane`, `style`, `bounds` e `threshold_parameters`. Combinações preservam os prefixos `member_N__`, inclusive nos grupos internos. O snapshot não é recalculado ao consultar um processamento antigo.

O schema `SeriesDescriptor` permite linhas ou histogramas e escala opcional; nomes de painel agrupam séries de uma mesma folha. Limiares referenciam os parâmetros efetivos. Runs anteriores podem não possuir o campo; o frontend mantém uma tabela explícita para as chaves históricas.

## Compatibilidade numérica e financeira

Foram preservados IDs, parâmetros, catálogo de 34 estratégias/componentes, políticas e resultados financeiros existentes. Permanecem as sementes SMA das EMAs, o descarte do primeiro TR/DM, o volume de janela anterior, o VWAP diário UTC, stops observados no fechamento e as condições das estratégias `@1`. Corrigir divergências metodológicas conhecidas ou introduzir novas regras exige trabalho explícito/versionado; esta refatoração não anuncia essas mudanças como realizadas.

O pacote não acrescenta dependências. OpenAPI e versão da aplicação são 0.4.0; o prefixo HTTP continua `/api/v1`. Resultados de runs já persistidas não precisam de migração de banco.

## Como estender

1. Implementar um nó causal `update(Candle) -> dict[str, Decimal | None]` e parâmetros estritos; registrar um ID versionado com fonte e inicialização.
2. Declarar a dependência no consumidor desde o primeiro candle; manter estado de posição fora do nó.
3. Acrescentar regra individual ou componente e registrar seus parâmetros sem ampliar um despacho central de condições.
4. Declarar todas as séries publicadas em `series.py`; implementar suporte visual explícito quando o tipo exceder linha/histograma.
5. Verificar fórmula, aquecimento, causalidade, reinicialização, composição e contabilidade com os testes e anexos apropriados.

A expansão futura ainda inclui ordens stop de entrada, pirâmide, outros custos/políticas, dados multiativos/intrabarras, indicadores independentes e visualizações geométricas. Não basta cadastrar nomes desses recursos.

## Regras corrigidas @2

Após a migração estrutural, cinco versões corrigidas foram acrescentadas sem remover os 34 IDs originais. O catálogo atual tem 39 itens; os resultados de `@1` continuam preservados. `domain/rule_updates.py` registra as variantes e `rule_version` seleciona as correções nas funções compartilhadas. Veja [correções e validação atualizadas](correcoes_regras_v0.4.0.md).


## Validação sem avanço de estado

A resolução do ID, a validação dos parâmetros e a verificação de dependências tardias ocorrem antes de avançar o relógio do grafo ou limpar o cache. Uma consulta rejeitada por esses motivos preserva o candle atual, os nós e seus resultados, permitindo que o consumidor prossiga com uma consulta válida. Isso também se aplica a uma primeira consulta inválida, que não fixa o início da execução.

Somente `None` (parâmetro omitido) e objetos válidos podem selecionar os padrões do indicador; listas, booleanos, números e strings vazias são rejeitados pela validação de parâmetros. Os cálculos e os resultados de consultas válidas permanecem iguais. Essa garantia cobre as validações anteriores ao cálculo; não define recuperação automática para uma exceção interna do calculador.

Dez casos adicionais de teste cobrem entradas malformadas, ausência de parâmetros e continuidade após rejeição de ID, parâmetros ou dependência tardia. Nove deles reproduziram as falhas antes da correção.

Validação desta revisão: **559 testes passaram**, um teste de aceitação foi ignorado e três integrações externas foram desmarcadas. A suíte inclui as regressões históricas; Ruff e formatação dos arquivos Python alterados foram aprovados. Não houve alteração no frontend ou no contrato HTTP.
