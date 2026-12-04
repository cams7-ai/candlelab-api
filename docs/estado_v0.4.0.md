# Estado consolidado da versão 0.4.0

Atualizado em 24/11/2026.

## Escopo entregue

Refatoração estrutural e migração dos recursos existentes para permitir expansão com legibilidade e reutilização. A implementação integral dos 127 indicadores e das 23 estratégias do relatório TradingView não faz parte do escopo aprovado desta versão.

A API tem dez cálculos no catálogo técnico e 39 itens no catálogo de estratégias/componentes. Cinco versões `@2` corrigem recuperação Bollinger e elegibilidade do ranking. As versões `@1` e os snapshots antigos permanecem disponíveis. O grafo compartilha cálculos compatíveis por execução e rejeita consultas inválidas antes de alterar relógio/cache. O frontend apresenta novas séries pelo snapshot de metadados, com compatibilidade explícita para as chaves antigas.

## Validações concluídas

- API: **560 testes passaram, nenhum ignorado, três integrações desmarcadas** na suíte sem serviços externos, agora incluindo a aceitação do anexo local de 865 candles.
- Integrações reais da etapa anterior: **três testes passaram** com MongoDB e Redis, cobrindo worker, persistência, concorrência e cache.
- Frontend: **195 testes passaram e dois live foram ignorados por padrão**. Os dois testes live foram executados separadamente e passaram com API, worker, MongoDB e Redis reais, usando candles sintéticos.
- Ruff, TypeScript, Prettier e builds conectado/demo aprovados nas respectivas etapas. Esta revisão altera documentação e acrescenta uma fixture, sem mudar cálculos ou código de produção.
- Os testes históricos continuam aprovados; não houve atualização dos hashes para aceitar diferenças.

O anexo de 865 candles foi encontrado no repositório local `replayquant/data/binance/` e incluído nos testes da API sem modificar seus bytes. A aceitação verifica importação HTTP, contagem, limites temporais e rejeição de intervalo incompatível. Não houve autenticação da procedência dos dados junto à exchange. A versão normalizada do mesmo anexo no ReplayQuant declara `source: FICTICIA`; a aprovação não deve ser descrita como comprovação de dados reais de mercado.

## Validação visual concluída

O host da ferramenta integrada permaneceu indisponível. Após autorização para usar a alternativa proposta, a inspeção foi executada com Playwright e Chrome locais, perfil temporário e banco exclusivo de teste. Foram aprovados 12 fluxos nos builds demo/conectado, com viewport desktop de 1440 × 1000 e celular de 390 × 844, canvas real, teclado, seletores, zoom, importação do anexo, processamento pelo worker, recarga e exportação PDF.

A inspeção revelou compressão do painel RSI. A distribuição dos painéis foi corrigida para usar fatores proporcionais, mantendo-os legíveis ao redimensionar. A suíte do frontend continuou com 195 testes aprovados e dois live ignorados por padrão; esses dois já foram aprovados separadamente na etapa anterior. Não há pendência conhecida no roteiro de validação da 0.4.0. Veja [relatório, reprodução e evidências visuais](../../candlelab-web/docs/validacao_visual_v0.4.0.md).

## Expansões futuras

Continuam fora desta entrega: completar os 127 indicadores e as 23 estratégias; execução independente de indicadores; ordens stop de entrada; pirâmide; novas políticas de custo/execução; dados multiativos/intrabarras e visualizações geométricas. Essas funcionalidades exigem escopo, regras e validação próprios.

Não houve publicação, migração do banco principal ou envio de ordens. Os registros anteriores de validação foram preservados como históricos e agora apontam para este estado consolidado.

## Evidências

- [Arquitetura e correção da validação do grafo](arquitetura_v0.4.0.md).
- [Correções versionadas e integrações](correcoes_regras_v0.4.0.md).
- [Fixture, procedência e hash](../tests/fixtures/README.md).
- [Validação funcional do frontend](../../candlelab-web/docs/validacao_integrada_v0.4.0.md).

Para executar a aceitação com a fixture incluída:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
  .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_acceptance.py
```
