# Validação 0.4.0

Data: 24/11/2026. Escopo: refatoração estrutural dos recursos existentes. Preparação e testes em cópia isolada em `/tmp/candlelab-v040/api`, usando as dependências locais do projeto. Os arquivos validados são aplicados ao repositório sem substituir `.env`, banco, dependências ou histórico Git.

## Estado atual

Consulte o [estado consolidado da 0.4.0](estado_v0.4.0.md). As correções versionadas, a validação do grafo e a aceitação com o anexo de 865 candles foram executadas posteriormente. Os números e serviços descritos abaixo pertencem à primeira etapa da migração.

## Resultado da migração inicial

- Suíte sem integrações externas: **516 passaram, 1 ignorado, 3 desmarcados**.
- O teste de aceitação ignorado depende de um arquivo histórico adicional ausente; os três testes desmarcados exigem serviços reais. Nenhum MongoDB/Redis real ou endpoint de exchange foi usado.
- Os testes existentes de regressão comparam hashes dos resultados completos ao fixture anterior; o fixture não foi regenerado para aceitar a refatoração.
- Novos testes cobrem atualização única por candle, isolamento entre runs, compartilhamento em combinações aninhadas, rejeição de uso temporal inválido, validação de ordens, catálogo HTTP e snapshot de metadados.
- Cobertura de metadados verificada para todas as 34 estratégias/componentes publicados.
- Ruff lint e formatação: aprovados.
- `uv lock --check --offline`: aprovado, 34 pacotes resolvidos; nenhuma dependência adicionada.
- OpenAPI regenerado: versão 0.4.0, incluindo `/api/v1/indicators` e `Run.series_metadata` tipado.

Comando equivalente da suíte no repositório:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
  .venv/bin/python -m pytest -q -p no:cacheprovider -m 'not integration'
```

O TestClient necessitou execução fora do sandbox restrito para suas threads e comunicação local. Os serviços usados pelos testes são mocks. Um aviso de depreciação Starlette/AnyIO permanece, sem falha dos testes.

## Limites

Não foram implementados os 127 indicadores e as 23 estratégias completos. Não foram alteradas silenciosamente regras e políticas `@1`, nem efetuadas operações reais, migração de dados ou publicação. As divergências metodológicas previamente documentadas continuam pendências explícitas para versões/regras futuras. Os testes confirmam compatibilidade do comportamento atual, não igualdade com o TradingView ou rentabilidade.

## Validação posterior das correções

As correções versionadas e a integração real foram executadas depois desta validação estrutural inicial. Veja [resultados atualizados](correcoes_regras_v0.4.0.md).
