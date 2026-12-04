# Fechamento das pendências 0.4.0

Consulte o [relatório de fechamento](../../candlelab-docs/docs/), com uso, validação e limites.

Novo `TECHNICAL_RATINGS_MTF@1`: timeframes_json padrão `["1h","4h","1d"]`, opções 5m/15m/1h/4h/1d/1w/1M. Cada timeframe deve ser maior ou igual ao intervalo principal. Apenas períodos UTC completos publicam valores confirmados. Tabela e PDF da visualização mostram os três grupos e último fechamento.

Em Análise de indicadores, adicione ANALYST_PRICE_TARGET@1 e use **Usar mock fictício de Price Target**. Dados são explicitamente fictícios; fonte/provider e diagnóstico MOCK_PRICE_TARGET persistem na execução/exportações. O mock não substitui dados reais; importação validada continua disponível.

Trimestres: marque **Criar sessões trimestrais independentes**, mesmo sem perfil comum. auxiliary_json agora é recortado automaticamente nas estratégias e combinações aninhadas/salvas, com validação antes de criar filhos. Estratégias que exigem livros, maker ou duas pernas usam motor nativo e liquidação final explícita ao fechamento, com ledger/custos; não habilite o perfil financeiro comum nesses casos.

Catálogo: 137 cálculos e 64 estratégias/componentes; 127 fichas e 23 estratégias. 1.603 testes gerais API, 14 integrações no MongoDB original e 298 testes web aprovados. Sem dependência nova ou migração. MongoDB original validado sem remover volumes. Adaptações proprietárias continuam documentadas; não há certificação de igualdade nativa integral.
