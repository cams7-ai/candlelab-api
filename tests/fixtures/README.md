# Fixtures de teste

## Anexo local de 865 candles

`candles-btcusdt-spot-5m_2026-08-19T0000Z_a_2026-08-22T0000Z.json` foi copiado sem alteração de bytes do repositório local irmão `replayquant`, em `data/binance/`, em 24/11/2026. A suíte não depende da presença desse repositório.

- SHA-256: `0e55f222022b2e3a4272e3e3cfb3307c9fc4f196fff9dc2ff17c68b24ef2e23f`.
- 865 linhas, cada uma com os 12 campos do formato de klines Binance.
- Primeira abertura: `2026-08-19T00:00:00Z` (`1787097600000`).
- Última abertura: `2026-08-22T00:00:00Z` (`1787356800000`).
- Último fechamento temporal: `1787357099999`.

O arquivo serve para aceitação do contrato de importação, contagem, continuidade temporal e rejeição do intervalo incompatível. Não foi baixado novamente nem autenticado junto à Binance. A versão normalizada de mesmo nome em `replayquant/data/fixtures/` usa `source: FICTICIA`; portanto, não se afirma aqui que esta cópia comprove dados reais de mercado. O teste valida o anexo local, não a procedência de mercado.

`tests/test_acceptance.py` usa esta cópia por padrão. `CANDLELAB_ACCEPTANCE_FILE` permite testar outro anexo compatível. Nenhum dado é importado no banco principal; o teste usa TestClient e armazenamento em memória.

## Demais arquivos

`btcusdt-5m.json` é a fixture pequena da suíte. `composition_baseline.json` contém os hashes históricos dos resultados completos; esses hashes não foram regenerados nesta entrega.

## Referência numérica da expansão 0.4.0

`report_indicator_reference.json` contém os primeiros 300 candles do anexo `relatorio_127_indicadores_tradingview/data/BTCUSDT-1h-calculo.json.gz` e doze conjuntos de séries extraídos dos arquivos `calculos/*-completo.json.gz`. Cada conjunto identifica o anexo de origem e seu SHA-256. Os valores esperados não foram calculados pelos nós novos da API. Nulls são exatos; comparações float/Decimal usam as tolerâncias documentadas em `docs/expansao_v0.4.0.md`. A suíte funciona sem o repositório de documentação.

## Referência independente das ordens stop

`report_stop_reference.json` reúne 491 candles contínuos válidos de `relatorio_23_estrategias_tradingview/data/BTCUSDT-1h-historico-klines.json.gz` e 137 preenchimentos dos anexos `calculos/*-completo.json.gz` das fichas 02, 03, 04, 10, 15, 16 e 23. Os anexos são identificados por nome e SHA-256. A seleção termina antes da primeira divergência de 1 ms no fechamento temporal do arquivo e antes de lacunas; os candles não foram corrigidos. Os testes comparam barra, lado e preço-base anterior ao slippage, sem alegar igualdade de custos ou retorno. A fixture não foi calculada pelo motor novo e não depende do repositório documental para executar.

## Sazonalidade mensal — 0.4.0

`report_calendar_reference.json.gz` congela 10.176 candles horários contíguos de 01/01/2025 a 28/02/2026, extraídos do histórico real BTC/USDT Spot do pacote dos 127 indicadores. Inclui duas amostras de janeiro e duas de fevereiro do anexo 101, médias e desvios amostrais calculados independentemente pela biblioteca padrão. SHA-256 dos dois arquivos de origem está incluído. A extração usa `scripts/export_calendar_reference.py`, sem importar código da aplicação, e foi repetida com igualdade byte a byte. O recorte não representa todo o histórico 2017–2026 do anexo.

## Perfil do dia anterior — 0.4.0

`report_profile_reference.json.gz` congela 1.560 candles reais de 1m de BTC/USDT Spot: o dia UTC completo de 23/11/2026 e as duas primeiras horas de 24/11/2026. Inclui os cinco níveis do anexo 013, a origem diária, faixas, volumes e índices da área de valor. Hashes SHA-256 das fontes estão no arquivo. A extração usa `scripts/export_profile_reference.py` sem importar cálculos da aplicação e foi repetida byte a byte. Os níveis são uma aproximação de perfil por HLC3 dos minutos, não negócios por preço nem o indicador proprietário.

A continuação da tabela sazonal acrescenta `calendar_cases` aos mesmos dados da fixture mensal: os 12 grupos derivados das 14 amostras do anexo, sem alterar os candles nem os dois casos anteriores. A auditoria do arquivo histórico completo, com lacunas/candles inválidos, está documentada em `docs/calendario_sazonal_v0.4.0.md`.

## Advance-decline ratio (bars) — 0.4.0

`report_bar_ratio_reference.json.gz` preserva 1.200 candles horários reais e a série de razões do anexo 005; contagens de altas/baixas foram extraídas independentemente de C/O. Inclui hashes das fontes, aquecimento nulo e identificação da ficha. O exportador `scripts/export_bar_ratio_reference.py` não importa cálculos da aplicação e foi repetido com resultado byte a byte idêntico. Dojis consomem posições da janela sem voto; razão e contagens são comparadas separadamente.

## Zigzag online — 0.4.0

`report_zigzag_reference.json.gz` preserva 1.200 candles e sete séries online reconstruídas dos eventos independentes do anexo 077, filtrados pela regra do anexo 126. Há 97 eventos aceitos e 45 âncoras ao fim do recorte; as 44 anteriores à última foram conferidas com o desenho final. O extremo final pode mudar depois do recorte, portanto o desenho retrospectivo não é usado como sinal histórico. O exportador não importa cálculos da aplicação; usa frações exatas e registra hashes das três fontes. Extração repetida e conferida byte a byte.
