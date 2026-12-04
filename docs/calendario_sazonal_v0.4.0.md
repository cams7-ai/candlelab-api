# Tabela sazonal dos 12 meses UTC — 0.4.0

Atualizado em 25/11/2026.

## Entrega e uso

A análise independente oferece `SEASONALITY_CALENDAR@1`, com **36 saídas**: média de retorno, desvio amostral e contagem para cada um dos 12 meses UTC. Uma única seleção cobre o calendário inteiro, preservando o limite de oito indicadores por análise. O catálogo passa de 120 para **121 registros de cálculo**, com 62 estratégias/componentes e executores para as 23 fichas de estratégias. Registros e versões não equivalem a fichas distintas dos 127; a cobertura integral continua pendente.

Na interface, escolha **Sazonalidade — tabela dos 12 meses UTC** e as saídas desejadas. A tabela aparece nos detalhes da análise com os dados da última observação persistida, independentemente do zoom do gráfico. Exibe mês, retorno médio, desvio amostral e contagem. Mantém as strings decimais originais, trocando apenas o separador visual para vírgula; não arredonda nem recalcula estatísticas. Decimais longos quebram dentro da célula; em telas estreitas, a tabela tem rolagem horizontal e região acessível pelo teclado.

Contagem zero é um valor válido. A média sem amostras e o desvio com menos de duas ocorrências aparecem como **Indisponível**; campos não selecionados aparecem como **Não selecionado**. As 36 séries deste registro ficam na tabela, sem criar dezenas de linhas no gráfico. Os candles e outros indicadores continuam no gráfico. CSV/JSON preservam todos os pontos e campos selecionados. O PDF conserva a representação genérica por painéis; tabela sazonal específica no PDF e heatmap não fazem parte desta etapa.

## Cálculo compartilhado e disponibilidade

`UTCMonthReturn` cuida do relógio e da conclusão dos meses. `MonthStatistics` mantém contagem, média e M2 por Welford, calculando desvio com divisor n−1. `MonthlySeasonality` continua expondo o contrato de `SEASONALITY_MONTH@1`; `CalendarSeasonality` aplica os mesmos acumuladores a 12 grupos em um único nó. O estado numérico é limitado a 12 acumuladores e ao mês em formação, independente do histórico. Fábrica e grafo mantêm Decimal50.

Para cada ocorrência completa, retorno = `(fechamento final/abertura inicial−1)×100`. Só publica no fechamento do último candle do mês completo, sem reescrever pontos anteriores. Meses parciais ou com lacunas são excluídos; fevereiro respeita anos bissextos. Usa todo o histórico carregado, sem filtro por anos ou janela móvel. As estatísticas de um mês permanecem iguais até sua próxima ocorrência completa.

As saídas seguem `m01_mean_return_pct`, `m01_stddev_sample_pct`, `m01_sample_count`, ..., `m12_sample_count`. O registro não recebe parâmetros. Metadados distinguem percentuais de contagem. A seleção explícita de saídas foi ampliada de **32 para 36** e o OpenAPI foi atualizado; seleções anteriores permanecem válidas. Selecionar todas as saídas continua canonizado no snapshot sem lista explícita; restrições de campos inexistentes/duplicados foram preservadas. API, worker, persistência, paginação e exports existentes são reutilizados; sem dependências novas ou migração.

## Compatibilidade

As **120 entradas anteriores do catálogo** permanecem integralmente idênticas. Foram comparados **30.528 resultados** de `SEASONALITY_MONTH@1` (janeiro, fevereiro e dezembro sobre 10.176 candles), com igualdade das saídas e strings decimais antes/depois da refatoração; SHA-256 registrado. Não foram alteradas regras de trading, versões publicadas nem políticas financeiras. O catálogo demo foi regenerado, sem implementar cálculo financeiro no navegador.

## Referências e qualidade do histórico

A fixture `report_calendar_reference.json.gz` preserva os 10.176 candles contínuos de janeiro/2025 a fevereiro/2026 e os dois casos mensais anteriores. Acrescenta referências para os 12 meses, derivadas dos mesmos 14 retornos mensais do anexo 101, com média e desvio pela biblioteca padrão, sem importar cálculos da aplicação. Janeiro/fevereiro têm duas ocorrências; os demais, uma (desvio nulo). Hashes e reextração byte a byte conferidos.

A auditoria adicional encontrou **29 lacunas e 57 candles com fechamento inválido**, em 14 meses, no arquivo histórico de **81.149 linhas**. Esse arquivo não é aceito integralmente pela importação pública atual. O roteiro offline valida cada candle e descarta da comparação os meses que contêm candles rejeitados; não transforma dados, não importa o arquivo e não relaxa o contrato público.

Os 12 grupos resultantes foram confrontados com as amostras independentes do anexo filtradas pelos mesmos meses válidos: **84 ocorrências**, frente às **87** da estatística original do anexo. As demais exclusões já estavam associadas a meses parciais/com lacunas. Não se anuncia igualdade com a tabela original de 87 ocorrências quando a amostra aceita difere. Evidência preserva rejeições, meses excluídos, estatísticas originais e filtradas, resultados e hashes.

## Validação

**1.474 testes da API**, **dez integrações reais** MongoDB/Redis e **252 testes do frontend** aprovados. Dois testes HTTP opt-in do frontend continuam ignorados. Ruff, TypeScript, Prettier e builds conectado/demo aprovados.

Casos cobrem os 12 grupos contra referências, equivalência com o indicador mensal, precisão ambiente, causalidade, mês parcial, seleção de 36 saídas, restrições e OpenAPI. A integração real grava e reabre 10.176 pontos com o novo calendário e o indicador mensal juntos (41 colunas), confere todas as estatísticas e confirma ausência de séries financeiras. Frontend cobre 12 linhas, valores originais, zero/nulo/não selecionado, snapshots antigos/inválidos, seleção de 36 campos e separação do gráfico.

Chrome 158, API/worker reais: calendário de 12 meses e janeiro de controle, 10.176 pontos/41 colunas; tabela conferida contra os 12 casos do anexo, igualdade estrita dos campos de janeiro em todos os pontos, recarga, zoom e desktop/celular. CSV/JSON percorreram **42 páginas reais de indicadores**, 21 por formato (limite 500). Capturas finais inspecionadas. Processos próprios e banco exclusivo do ensaio removidos; fixtures de integração removem seus próprios bancos, sem limpar Redis ou bases de uso normal.

## Pendências

Heatmap, filtros por anos/janelas, apresentação sazonal específica no PDF, previsão e regras de negociação por sazonalidade não foram acrescentados. Permanecem outras fichas/equivalências parciais dos 127, dados externos/multiativos/derivativos, desenhos nativos, vínculo intrabar entre datasets/execução, composição de ordens/proteções e políticas financeiras anteriores. A tabela numérica dos 12 meses está concluída na interface para o histórico aceito da sessão.

## Reprodução

- Fixture: `python scripts/export_calendar_reference.py --report-root ../candlelab-docs/relatorio_127_indicadores_tradingview --output tests/fixtures/report_calendar_reference.json.gz` na API.
- Auditoria offline: `python scripts/verify_seasonality_history.py --report-root ../candlelab-docs/relatorio_127_indicadores_tradingview --output /tmp/calendar-history-audit.json` na API.

- [Compatibilidade do catálogo e saídas mensais](evidencias_calendario_v0.4.0/compatibility.json).
- [Auditoria histórica com rejeições e amostras aceitas](evidencias_calendario_v0.4.0/full-history.json).
