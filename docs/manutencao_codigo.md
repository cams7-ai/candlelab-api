# Organização e manutenção do código

Atualização: 26/11/2026. Refatoração interna da versão 0.4.0; contratos HTTP, cálculos, políticas financeiras e formato dos snapshots preservados.

## Onde alterar

| Responsabilidade | Módulo |
|---|---|
| Orquestração de upload/aquisição/análise/backtest | `candlelab/application/service.py` |
| Resolução de estratégia/configuração salva e carregamento intrabar | `candlelab/application/run_selection.py` |
| Vínculos de datasets e validações da análise independente | `candlelab/application/analysis_sources.py` |
| Criação de datasets, sessões e execuções trimestrais | `candlelab/application/quarterly.py` |
| Agrupamento UTC e recorte puro de snapshots auxiliares | `candlelab/domain/quarterly.py` |
| Validação comum de cobertura/símbolo das folhas auxiliares | `candlelab/domain/auxiliary_sources.py` |
| Serialização das políticas de análise e backtest | `candlelab/domain/run_policies.py` |
| Cálculos e comportamento de ordens/carteira | Módulos existentes de indicadores e motores no domínio |

O serviço principal coordena os componentes e persiste o resultado. Preparação de fontes e consultas ao armazenamento ficam na camada de aplicação. Funções do domínio que agrupam/sliciam snapshots, validam contratos ou constroem políticas não consultam o banco. `RunSelection` e `IntrabarSource` dão nomes e tipos aos resultados intermediários.

Ao acrescentar uma estratégia, mantenha sua resolução no catálogo e sua política financeira em `run_policies.py`; os pontos de entrada normal e trimestral devem reutilizar as mesmas validações de fontes. Preserve os IDs versionados e a serialização de parâmetros: esses dados participam da idempotência e da reprodução de execuções antigas.

## Verificação

Execute `ruff check .`, `ruff format --check .` e a suíte de testes. Os testes HTTP de configurações, fontes e trimestres cobrem o encadeamento dos módulos. Integrações exigem bancos temporários próprios em MongoDB e chaves isoladas no Redis.

A refatoração foi confrontada com a árvore anterior: 137 contratos de cálculo, 64 contratos de estratégias, 34.250 pontos e 203 pedidos de processamento (parâmetros, políticas, metadados e hashes) idênticos. Veja o [relatório de refatoração](../../candlelab-docs/docs/).
