# api/weather — previsão solar e meteorologia

Esta pasta contém os scripts que:

1. preveem o tempo e quanta energia cada instalação solar vai produzir até ao fim da semana (ao domingo, a semana seguinte toda);
2. desenham o gráfico da produção prevista para amanhã;
3. comparam a previsão com o que os painéis teriam produzido com o tempo que de facto fez.

Os dados meteorológicos vêm da [Open-Meteo](https://open-meteo.com/) (gratuita, não precisa de chave). Os resultados ficam numa base de dados PostgreSQL.

## Índice

- [Preparação (só da primeira vez)](#preparação-só-da-primeira-vez)
- [Resumo dos comandos](#resumo-dos-comandos)
- [Ficheiros de configuração](#ficheiros-de-configuração)
- [solar_forecast.py](#solar_forecastpy--previsão-da-produção-solar)
- [plot_tomorrow.py](#plot_tomorrowpy--gráfico-de-amanhã)
- [forecast_check.py](#forecast_checkpy--previsão-vs-produzido)
- [db.py](#dbpy--ligação-à-base-de-dados)
- [store.py e charts.py](#storepy-e-chartspy--sql-e-gráficos-partilhados)
- [Tabelas da base de dados](#tabelas-da-base-de-dados)
- [Testes](#testes)
- [Erros comuns](#erros-comuns)

---

## Preparação (só da primeira vez)

Todos os comandos correm a partir da **pasta `Projeto/`** (a raiz do repositório), e não de dentro de `api/weather/`.

**1. Instalar as bibliotecas Python**

```
pip install -r requirements.txt
```

**2. Criar o ficheiro `.env`** a partir do exemplo e mudar a password:

```
copy .env.example .env
```

(em macOS/Linux: `cp .env.example .env`)

O `.env` guarda as credenciais da base de dados e **nunca vai para o Git** (está no `.gitignore`).

**3. Ligar a base de dados** (precisa do Docker Desktop aberto):

```
docker compose up -d db
```

Para a desligar: `docker compose stop db`. Os dados ficam guardados no volume `pgdata` e não se perdem ao desligar.

As tabelas são criadas automaticamente na primeira vez que um script corre, a partir de [database/schema.sql](../../database/schema.sql).

---

## Resumo dos comandos

| O que quero fazer | Comando | Precisa da base de dados? |
|---|---|---|
| Prever a produção da semana (ao domingo) ou atualizá-la (noutro dia) | `python -m api.weather.solar_forecast` | Sim |
| Ver o gráfico de amanhã | `python -m api.weather.plot_tomorrow` | Não |
| Comparar previsão vs produzido de ontem | `python -m api.weather.forecast_check` | Sim |
| Comparar previsão vs produzido de um dia | `python -m api.weather.forecast_check --date 2026-10-26` | Sim |
| Comparar a previsão de um domingo passado com a sua semana | `python -m api.weather.forecast_check --replay 2026-10-11` | Sim |
| Correr os testes | `python -m pytest api/weather/tests` | Só alguns testes |

Todas as datas estão no formato `AAAA-MM-DD` e em **UTC**.

Os scripts terminam com código `0` se tudo correu bem e `1` se alguma instalação falhou. Assim, um agendador (como o Agendador de Tarefas do Windows ou o `cron`) consegue detetar falhas. Se uma instalação falhar, as outras continuam.

---

## Ficheiros de configuração

Estão em [configs/](configs/).

### [installations.yaml](configs/installations.yaml) — as instalações solares

Cada entrada é uma casa com painéis:

```yaml
installations:
  - user_id: demo_coimbra   # identificador da instalação
    latitude: 40.2069
    longitude: -8.42
    tilt: 30                # inclinação: 0 = painel deitado, 90 = vertical
    azimuth: 0              # orientação (ver nota abaixo)
    kwp: 3.5                # potência de pico instalada, em kW
```

> **Atenção ao `azimuth`:** segue a convenção da Open-Meteo, **não** a da bússola. `0` = sul, `-90` = este, `90` = oeste.

Para acrescentar uma instalação, basta acrescentar uma entrada. Todos os scripts correm para todas as instalações da lista.

### [open_meteo.yaml](configs/open_meteo.yaml) — definições da Open-Meteo e do modelo

| Chave | Para que serve |
|---|---|
| `url`, `hourly` | API de previsão e as 3 variáveis pedidas e guardadas (radiação no plano do painel, temperatura, vento) |
| `model_version` | nome da versão da fórmula; **mudar sempre que se mudar a fórmula ou uma constante** |
| `constants` | constantes do modelo dos painéis (`noct`, `gamma`, `pr`; ver abaixo) |
| `check` | definições do `forecast_check.py` (API de satélite e modelo `satellite_radiation_seamless`, API do arquivo, API das previsões antigas) |

> Se acrescentares uma variável a `hourly`, tens de acrescentar também a coluna à tabela `solar_forecast` em [database/schema.sql](../../database/schema.sql). Se não o fizeres, o script recusa-se a correr e diz qual coluna falta.

---

## solar_forecast.py — previsão da produção solar

```
python -m api.weather.solar_forecast
```

É o script principal. Segue as quatro etapas clássicas de um *pipeline* de dados (ETL + validação), e cada uma é uma secção do ficheiro:

| Etapa | Função | O que faz |
|---|---|---|
| Extract | `fetch_hourly` | pede à Open-Meteo a previsão hora a hora |
| Transform | `estimate_energy` | converte o tempo em energia (kWh) |
| Validate | `validate` | verifica se os dados fazem sentido |
| Load | `insert_forecast` | guarda na tabela `solar_forecast` |

### 1. Extract — buscar a previsão

Para cada instalação, pede à Open-Meteo as 3 variáveis de `hourly`, hora a hora, e guarda-as:

- `gti` (*global tilted irradiance*, na Open-Meteo `global_tilted_irradiance`): a radiação solar que chega **ao plano do painel**, em W/m². A Open-Meteo já a calcula para a inclinação e orientação de cada instalação.
- `temperature_2m`: temperatura do ar, em °C.
- `wind_speed_10m`: vento a 10 m, em km/h (não entra na fórmula; fica guardado ao lado).

### Que dias a previsão cobre

As semanas vão de **segunda a domingo (UTC)**. O mesmo comando faz duas coisas, conforme o dia em que corre:

| Dia em que corre | Cobre | Para quê |
|---|---|---|
| domingo | **segunda 00:00 até ao domingo seguinte 23:00** (7 dias) | a previsão da semana |
| outro dia | **do dia seguinte 00:00 até domingo 23:00** dessa semana | atualizar o resto da semana, caso o tempo tenha mudado |

Exemplos: uma execução na terça cobre quarta a domingo; uma no sábado cobre só o domingo. O próprio dia em que corre nunca é incluído.

Pode correr-se quantas vezes se quiser. Cada execução fica guardada, e para cada dia vale a **mais recente feita antes desse dia** (ver [forecast_check.py](#forecast_checkpy--previsão-vs-produzido)).

O script calcula a janela (`forecast_window`) e pede à Open-Meteo exatamente esses dias (`start_date`/`end_date`).

Os pedidos ficam em cache durante 1 hora (`.cache.sqlite`) e são repetidos até 5 vezes se a ligação falhar.

### 2. Transform — do tempo à energia

O modelo é físico e simples. Para cada hora:

1. **Temperatura da célula:** ao sol, os painéis aquecem mais do que o ar.
   `T_célula = T_ar + (NOCT − 20) / 800 × gti`
2. **Perda por calor:** um painel quente produz menos (`gamma` é negativo, −0,4% por °C acima de 25 °C).
   `fator_temperatura = 1 + gamma × (T_célula − 25)`
3. **Energia:**
   `energia_kWh = kWp × (gti / 1000) × fator_temperatura × PR`

| Constante | Valor | Significado |
|---|---|---|
| `noct` | 45 °C | temperatura nominal de funcionamento da célula |
| `gamma` | −0,004 | perda de potência por °C acima de 25 °C |
| `pr` | 0,80 | *performance ratio*: perdas no inversor, cabos e sujidade |

Como `gti` é a média da radiação ao longo da hora, a potência média em kW nessa hora é igual à energia em kWh. Valores negativos são cortados para 0.

### 3. Validate — verificações

A previsão é rejeitada (e **não é guardada**) se:

- não tiver exatamente as horas da janela (do dia seguinte 00:00 até domingo 23:00), seguidas, uma a uma;
- houver valores em falta;
- a radiação ou o vento forem negativos;
- a energia de uma hora for negativa ou maior que `1,2 × kWp` (um pouco acima do pico, porque em horas frias e muito soalheiras o painel pode passar ligeiramente a potência nominal).

A mesma função `validate` verifica o "produzido" no `forecast_check.py`.

### 4. Load — guardar

Grava tudo na tabela `solar_forecast` **numa só transação**: ou fica a previsão toda guardada, ou nada.

- **Cada execução fica guardada** e não apaga as anteriores. É identificada por `forecast_run_at` (a hora a que o script correu).
- `lead_days` diz a quantos dias de distância está cada hora do dia em que correu: 1 = dia seguinte (D+1), e assim por diante, até 7.
- `source` = `live`. As linhas com `replay` são domingos passados reconstruídos pelo `forecast_check --replay` (ver abaixo).

**Exemplo de saída:**

```
demo_coimbra: 98.4 kWh forecast, 180 rows saved to solar_forecast
```

---

## plot_tomorrow.py — gráfico de amanhã

```
python -m api.weather.plot_tomorrow
```

Desenha um **gráfico de barras** com a energia prevista para cada hora de **amanhã**, uma imagem por instalação.

- Reaproveita as etapas *Extract* e *Transform* do `solar_forecast.py`: vai buscar a previsão à Open-Meteo **na hora** e calcula a energia.
- **Não usa a base de dados** (não precisa do Docker ligado) e **não guarda** nada na base de dados.
- "Amanhã" é na **hora de Lisboa**, das 00:00 às 23:00. Funciona bem nos dias em que a hora muda (dias com 23 ou 25 horas).
- O título mostra a instalação, o kWp e a data. O subtítulo mostra o **total do dia** e a **hora de pico**.
- Guarda a imagem em `data/plots/<user_id>_<AAAA-MM-DD>.png` e abre-a numa janela.

**Exemplo de saída:**

```
demo_coimbra: 14.2 kWh tomorrow, chart saved to data\plots\demo_coimbra_2026-10-28.png
```

---

## forecast_check.py — previsão vs produzido

```
python -m api.weather.forecast_check                      # ontem (UTC)
python -m api.weather.forecast_check --date 2026-10-26    # um dia à escolha
python -m api.weather.forecast_check --replay 2026-10-11  # um domingo passado: a semana toda
```

Serve para avaliar se a previsão acerta. `--date` e `--replay` não podem ser usados juntos.

### A ideia: a previsão em vigor

Cada dia é comparado com a **previsão em vigor nesse dia**: a execução mais recente feita **desde o domingo que abre a sua semana até ao fim da véspera**. É a de domingo, ou uma atualização feita depois durante a semana. Assim vê-se se as atualizações melhoram as recomendações.

Exemplo, com uma execução no domingo e uma atualização na terça:

| Dia verificado | Previsão usada | Antecedência (`lead_days`) |
|---|---|---|
| segunda | domingo | 1 dia |
| terça | domingo (a atualização de terça só cobre a partir de quarta) | 2 dias |
| quarta | terça | 1 dia |
| ... | terça | ... |
| domingo | terça | 5 dias |

Por isso, **é preciso ter corrido o `solar_forecast.py` no domingo** ou depois, antes do dia verificado (ou usar `--replay`). As execuções `live` têm prioridade; um `replay` só é usado se essa semana não tiver nenhuma execução `live` (a API web faz o mesmo). O gráfico diz de que dia é a previsão usada (por exemplo, "Previsão de ter 13/10, 1 dia antes").

### O que é o "produzido"

**Não existe contador real.** O "produzido" é o que os painéis teriam produzido **com o tempo que de facto fez**:

```
produzido = estimate_energy(tempo observado do dia)
```

- **Radiação (`gti`)**: medida por satélite, na [Satellite Radiation API](https://open-meteo.com/en/docs/satellite-radiation-api) da Open-Meteo, com o modelo `satellite_radiation_seamless` (chega cerca de 1 hora depois). **Sem esse parâmetro `models`, a API responde com valores de um modelo meteorológico, não de satélite.**
- **Temperatura e vento**: da Archive API da Open-Meteo. São valores de modelo, porque o satélite não os mede. A temperatura só altera a produção em poucos por cento.
- A fórmula e as constantes são as mesmas da previsão. Por isso, a diferença entre as duas curvas vem **só do tempo**: mede o erro da previsão meteorológica.
- Não é uma medição do contador: não inclui sombras, avarias nem o limite do inversor. No relatório deve ser apresentado assim.
- O satélite pode rever os valores nos dias seguintes. Verificar o mesmo dia mais tarde pode dar valores ligeiramente diferentes; a linha guardada é substituída.

### Passos para cada instalação e dia

1. vai buscar o tempo observado (satélite + arquivo), calcula a energia, verifica (a mesma `validate` do `solar_forecast.py`) e guarda na tabela `solar_actual` (correr de novo **substitui** e não duplica);
2. procura a previsão em vigor desse dia na tabela `solar_forecast` (tem de ter as 24 horas);
3. desenha um **gráfico de linhas**: previsão (azul, tracejado) vs produzido (laranja, contínuo), com os totais e a diferença em %;
4. guarda a imagem em `data/plots/<user_id>_<AAAA-MM-DD>_check.png`.

O dia tem de **já ter terminado** (em UTC). Hoje é recusado. Como o satélite chega cerca de 1 hora depois, convém correr depois das 02:00 UTC.

**Exemplo de saída:**

```
demo_coimbra 2026-10-26: forecast 12.3 kWh, produced 11.2 kWh (-9%), chart data\plots\demo_coimbra_2026-10-26_check.png
```

### `--replay`: ver uma semana passada sem esperar

Útil quando não se correu o `solar_forecast.py` naquele domingo, ou para avaliar várias semanas passadas. Dá-se a data de um **domingo passado**, e a semana seguinte tem de já ter terminado.

1. Vai à **Previous Runs API** da Open-Meteo, que guarda o que as previsões antigas diziam. Para o dia `domingo + k`, usa o que a previsão dizia **k dias antes**. É muito próximo da previsão desse domingo, mas não exatamente igual.
2. Calcula a energia, verifica e **guarda** a previsão em `solar_forecast` com `source = 'replay'` e `forecast_run_at` = esse domingo às 00:00 UTC. Um replay anterior do mesmo domingo é substituído; as execuções `live` nunca são tocadas. Assim a aplicação web tem previsão para as semanas passadas (recomendações e decisões de demonstração).
3. Vai buscar o "produzido" dos 7 dias (segunda a domingo), guarda-o em `solar_actual` e compara cada dia com a previsão reconstruída: o replay não sabe que atualizações teriam sido pedidas.

Se a previsão antiga vier com buracos (acontece às vezes a 7 dias), é rejeitada e não é guardada.

---

## db.py — ligação à base de dados

Não se corre diretamente. É usado pelos outros scripts.

| Função | O que faz |
|---|---|
| `connect` | liga ao PostgreSQL usando `DATABASE_URL` (do `.env`) |
| `ensure_schema` | cria as tabelas que faltam, correndo `database/schema.sql` (seguro de repetir) |
| `check_columns` | confirma que as colunas necessárias existem na tabela |
| `open_database` | faz os três passos anteriores e, se algo falhar, explica numa linha porquê |
| `write_rows` | grava várias linhas numa só transação; com `conflict`, substitui as linhas que já existem |

Os scripts verificam a base de dados **antes** de pedir dados à API. Assim, se a base de dados estiver desligada, falham logo, sem gastar pedidos.

O `db.py` não importa nenhum outro ficheiro desta pasta: o simulador de consumo (`api/consumption/Dockerfile`) copia só o `db.py` para a sua imagem.

---

## store.py e charts.py — SQL e gráficos partilhados

Também não se correm diretamente. Juntam o que os três scripts partilham.

**`store.py`**: todo o SQL das tabelas `solar_forecast` e `solar_actual`.

| Função | O que faz | Usada por |
|---|---|---|
| `insert_forecast` | grava uma previsão (`live` ou `replay`) | `solar_forecast.py` |
| `replace_replay_forecast` | grava um domingo reconstruído, substituindo o replay anterior desse domingo | `forecast_check.py --replay` |
| `latest_run` | a execução mais recente num intervalo de tempo, com `live` antes de `replay` | `forecast_check.py` |
| `forecast_energy` | a energia de uma execução entre duas horas | `forecast_check.py` |
| `upsert_actual` | grava o "produzido" (substitui as horas que já existem) | `forecast_check.py` |

A regra de qual é a previsão em vigor num dia (`forecast_in_force`) fica no `forecast_check.py`, porque precisa das funções da semana do `solar_forecast.py`.

**`charts.py`**: as cores, o estilo dos eixos e os dois gráficos, `plot_day` (amanhã, usado pelo `plot_tomorrow.py`) e `plot_check` (previsão vs produzido, usado pelo `forecast_check.py`). `save_chart` grava-os em `data/plots/`.

---

## Tabelas da base de dados

Todas as horas estão em **UTC**.

| Tabela | Escrita por | Uma linha por | Chave |
|---|---|---|---|
| `solar_forecast` | `solar_forecast.py` | instalação × execução × hora | `user_id, forecast_run_at, time` |
| `solar_actual` | `forecast_check.py` | instalação × hora | `user_id, time` |

A base de dados também tem regras (`CHECK`) iguais às verificações em Python, por exemplo energia ≥ 0 e radiação ≥ 0. Assim, nenhum valor errado entra por outro caminho.

As bases de dados criadas antes de dezembro de 2026 podem ter mais 20 colunas meteorológicas na `solar_forecast` (humidade, nuvens, precipitação, ...), de quando se guardavam as 23 variáveis. Aceitam `NULL` e já não são escritas.

Para espreitar os dados:

```
docker compose exec db psql -U solarcast -d solarcast
```

```sql
SELECT forecast_run_at, count(*), round(sum(energy_kwh)::numeric, 1) AS kwh
FROM solar_forecast GROUP BY forecast_run_at ORDER BY forecast_run_at DESC;
```

(`solarcast` é o utilizador e a base de dados do `.env.example`. Usa os teus, se os mudaste.)

---

## Testes

```
python -m pytest api/weather/tests
```

| Ficheiro | Testa |
|---|---|
| `test_pv_model.py` | a fórmula da energia |
| `test_forecast_window.py` | que dias a previsão cobre, ao domingo e noutros dias |
| `test_validate.py` | as verificações (horas, valores em falta, valores negativos, energia máxima) |
| `test_store.py` | a gravação em `solar_forecast` (`live` e `replay`) |
| `test_plot_tomorrow.py` | a escolha das horas de "amanhã" na hora local |
| `test_forecast_check.py` | de onde vem o "produzido" (satélite e arquivo), a previsão em vigor (domingo, atualizações e replay quando não há `live`), o replay (gravar e substituir) e a gravação em `solar_actual` |
| `test_db.py` | a ligação, a criação das tabelas e a verificação de colunas |

Os testes que precisam da base de dados **são saltados** (*skipped*) se `TEST_DATABASE_URL` não estiver definido (no `.env`; ver `.env.example`). Quando correm, **desfazem tudo o que escrevem**, por isso podem usar a mesma base de dados dos scripts.

O ficheiro `tests/weather_api.ipynb` é um caderno de exploração da API, não é um teste.

---

## Erros comuns

| Mensagem | Causa | Solução |
|---|---|---|
| `DATABASE_URL is not set` | falta o ficheiro `.env` | `copy .env.example .env` |
| `cannot connect to the database ... Is it running?` | a base de dados está desligada | abrir o Docker Desktop e `docker compose up -d db` |
| `columns missing from table ...` | variável nova no YAML sem coluna na tabela | acrescentar a coluna em `database/schema.sql` |
| `ModuleNotFoundError: No module named 'api'` | o comando não correu a partir de `Projeto/` | `cd` para a pasta `Projeto` e usar `python -m ...` |
| `no forecast in force for ...` | o `solar_forecast.py` não correu desde o domingo dessa semana até à véspera do dia | usar `--replay <domingo>` |
| `... is not over yet` | o dia (ou a semana do replay) ainda não acabou em UTC | escolher um dia anterior |
| `missing values in gti` ou `does not cover` no `forecast_check` | o satélite ainda não tem a última hora do dia | correr mais tarde (depois das 02:00 UTC) |
