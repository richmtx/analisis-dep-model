# analisis-dep-model

**Modelos estadísticos y servicio de predicción para fútbol**: Liga MX y las cinco grandes ligas europeas.
Es el motor de cálculo de la plataforma **analisis-dep**: estima probabilidades de partidos, mercados de goles,
córners, tiros y tarjetas, fuerza de cada equipo y simulaciones de temporada. Todo se evalúa con temporadas que el
modelo nunca vio.

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-servicio-009688?logo=fastapi&logoColor=white)
![NumPy](https://img.shields.io/badge/NumPy-modelos-013243?logo=numpy&logoColor=white)
![MySQL](https://img.shields.io/badge/MySQL-solo%20lectura-4479A1?logo=mysql&logoColor=white)
![pytest](https://img.shields.io/badge/pytest-pruebas-0A9EDC?logo=pytest&logoColor=white)

> [!IMPORTANT]
> Las probabilidades son **estimaciones estadísticas** y pueden fallar. No garantizan resultados ni ganancias.
> En la evaluación histórica, **el mercado de apuestas predice mejor que el modelo**, y este proyecto lo reporta tal cual.

---

## Contenido

- [La plataforma](#la-plataforma)
- [Qué hace](#qué-hace)
- [Metodología](#metodología)
- [Resultados](#resultados)
- [Ligas soportadas](#ligas-soportadas)
- [Tecnologías](#tecnologías)
- [Instalación](#instalación)
- [Uso](#uso)
- [Servicio HTTP](#servicio-http)
- [Estructura del proyecto](#estructura-del-proyecto)
- [Datos](#datos)
- [Autor](#autor)

---

## La plataforma

analisis-dep está formada por tres proyectos:

```mermaid
flowchart LR
    U([Usuario]) --> F["analisis-dep<br/>Angular"]
    F -->|HTTP| B["analisis-dep-api<br/>NestJS"]
    B -->|lectura y escritura| DB[(MySQL)]
    B -->|HTTP local| M["analisis-dep-model<br/>FastAPI · este repositorio"]
    M -->|solo lectura| DB
    B --> AF[API-Football]
    B --> OA[The Odds API]
```

| Proyecto | Papel |
|---|---|
| **analisis-dep** | Interfaz web: cartelera, pronósticos, bitácora, comparativa, escenarios y desempeño del modelo. |
| **analisis-dep-api** | Backend: descarga partidos, estadísticas y momios, guarda la bitácora y sirve la API al frontend. |
| **analisis-dep-model** | Este repositorio: entrena y evalúa los modelos y responde las predicciones al backend. |

El modelo **solo lee** la base de datos; nunca escribe en ella.

---

## Qué hace

- **Resultado (1X2):** Elo con logit ordenado y **Dixon-Coles** con decaimiento temporal, ajustados por liga.
- **Mercados de goles:** marcador exacto, goles totales, goles por equipo, ambos anotan, doble oportunidad,
  portería a cero y margen de victoria, derivados de la matriz de marcadores de Dixon-Coles.
- **Mercados adicionales:** córners, tiros a puerta, tarjetas y primer tiempo, con modelos de conteo
  (Poisson o binomial negativa con encogimiento). **Solo se publican los aprobados** en la prueba final, liga por liga.
- **Fuerza de cada equipo:** Elo, ataque, defensa y goles esperados contra un rival promedio, con su evolución semanal.
- **Simulación de temporada:** Monte Carlo de 10,000 temporadas con probabilidades de título, puestos europeos y
  descenso, desempates oficiales por liga y escenarios «¿y si…?» con resultados fijados.
- **Partido hipotético:** cualquier par de equipos de la misma liga, de local o en cancha neutral.
- **Desempeño del modelo:** métricas históricas contra el mercado, listas para mostrarse en la interfaz.

---

## Metodología

El objetivo es medir con honestidad qué tan bueno es cada modelo antes de mostrarlo.

1. **Walk-forward por día.** Cada predicción usa solo partidos jugados en días anteriores. Hay pruebas automáticas
   que lo verifican: cambiar resultados posteriores a una fecha no cambia las predicciones de esa fecha.
2. **Selección y prueba final separadas.** Las temporadas se dividen en historial, selección de parámetros y una
   **prueba final que se evalúa una sola vez**. La prueba final no se usa para elegir nada.
3. **Referencias exigentes.** Cada modelo se compara contra el **mercado de apuestas** (Pinnacle al cierre, sin
   margen) o, donde no hay momios, contra la frecuencia histórica de la liga.
4. **Métricas:** log loss, Brier, calibración por rangos de 10 % e **intervalo de confianza del 95 % por bootstrap pareado**.
5. **Reglas de decisión fijadas de antemano.** Un mercado se aprueba solo si su intervalo queda completamente a favor
   del modelo y su calibración es razonable. Si el resultado no concluye, no se publica.

---

## Resultados

### Resultado (1X2) contra el mercado

Diferencia de log loss **modelo − mercado** (positivo = mejor el mercado), en las cinco ligas europeas y Liga MX:

| Temporada | Partidos con mercado | Diferencia (IC 95 %) |
|---|---:|---|
| 2023 (selección de parámetros) | 2,088 | +0.026 (+0.018 a +0.034) |
| 2024 | 2,092 | +0.024 (+0.016 a +0.032) |
| 2025 (prueba final) | 1,033 | +0.020 (+0.009 a +0.030) |

**El mercado es mejor en todas las temporadas.** Por eso la interfaz muestra la diferencia con el mercado como
*desacuerdo*, nunca como oportunidad.

### Desempeño según el desacuerdo con el mercado (2023–2025)

| Desacuerdo | Partidos | Acierto modelo | Acierto mercado |
|---|---:|---:|---:|
| Menos de 5 puntos | 2,282 | 54.7 % | 55.0 % |
| De 5 a 10 | 1,825 | 52.3 % | 54.0 % |
| De 10 a 15 | 753 | 50.6 % | 54.5 % |
| Más de 15 | 353 | 47.0 % | 56.7 % |

Cuanto más se aleja el modelo del mercado, más se equivoca: un desacuerdo grande es una señal de cautela.

### Mercados adicionales (prueba final 2025)

Quedaron aprobadas **20 de 48** combinaciones de mercado y liga:

| Mercado | Ligas aprobadas |
|---|---|
| Córners por equipo | Las 6 |
| Resultado al descanso | Las 6 |
| Tiros a puerta por equipo | 4 de 6 |
| Tarjetas totales | Serie A y Ligue 1 |
| Totales de córners, tiros a puerta y goles del primer tiempo | Ninguna |

### Simulador de temporada (backtest 2023/24 a 2025/26)

Simulando desde las jornadas 10, 19 y 28, contra una proyección simple de puntos por partido:

| Evento | Log loss simulador | Log loss referencia |
|---|---:|---:|
| Título | 0.047 | 0.054 |
| Champions (4 primeros) | 0.150 | 0.159 |
| Descenso directo | 0.154 | 0.181 |

Le gana a la referencia en los tres eventos (con claridad estadística en descenso) y está bien calibrado.

### Competiciones europeas (estudio en curso)

Pronosticar Champions, Europa League y Conference exige comparar ligas entre sí. En la prueba final 2025/26
(113 partidos) el modelo mejoró a la referencia ingenua (−0.029 en log loss), pero el intervalo cruza el cero.
**Resultado: no concluye.** Se volverá a evaluar al cierre de 2026/27 con partidos aún no vistos, sin cambiar el modelo.

Los detalles de cada evaluación están en [`reports/`](reports/).

---

## Ligas soportadas

| Liga | Id de API-Football | Historial |
|---|---:|---|
| Liga MX | 262 | 2012/13 en adelante (CSV + MySQL) |
| Premier League | 39 | 2022/23 en adelante |
| La Liga | 140 | 2022/23 en adelante |
| Serie A | 135 | 2022/23 en adelante |
| Bundesliga | 78 | 2022/23 en adelante |
| Ligue 1 | 61 | 2022/23 en adelante |

Cada liga tiene sus propios parámetros y su propio `model_version`.

---

## Tecnologías

- **Python 3.12**
- **FastAPI** y **Uvicorn** para el servicio HTTP
- **NumPy** para los modelos y las simulaciones
- **SQLAlchemy** para leer MySQL
- **pytest** para las pruebas

La lista completa está en [`requirements.txt`](requirements.txt).

---

## Instalación

Requisitos: Python 3.12 y la base MySQL `analisis_dep` que llena **analisis-dep-api**.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env   # llenar DB_HOST, DB_PORT, DB_USER, DB_PASSWORD y DB_NAME
```

---

## Uso

Con el entorno virtual activado:

```powershell
# Servicio HTTP para el backend (escucha solo en 127.0.0.1:8000)
python serve.py

# Pruebas (la mayoría necesita MySQL)
python -m pytest
```

### Evaluaciones

| Comando | Qué hace | Tiempo aprox. |
|---|---|---|
| `python run_evaluation.py seleccion` / `final` | Liga MX: selección 2016–2023 y prueba final 2024 | 30 min / 2 min |
| `python run_europe.py seleccion` / `final` | Ligas europeas: selección 2023/24 y prueba final 2024/25 | 5 min |
| `python run_mercados.py todo` | Mercados adicionales: selección y prueba final 2025 | 25 min |
| `python run_desempeno.py` | Genera los datos de la página «Desempeño del modelo» | segundos |
| `python run_escenarios.py` | Valida el simulador de temporada | 30 s |
| `python run_uefa.py` | Estudio de competiciones europeas | 1 min |

Las pruebas finales están protegidas: no se repiten por accidente.

### Predicción de un partido desde la terminal

```powershell
python predict.py --equipos
python predict.py "America" "Chivas" --fecha 2025-03-15
```

---

## Servicio HTTP

Solo lo usa el backend en la misma máquina: escucha en `127.0.0.1` y no tiene CORS.
Documentación interactiva en http://127.0.0.1:8000/docs.

| Método | Ruta | Descripción |
|---|---|---|
| `GET` | `/health` | Estado de la base, modelos cargados y mercados aprobados por liga |
| `POST` | `/predictions` | Predicciones por partido: 1X2, mercados de goles y mercados adicionales |
| `GET` | `/performance` | Evaluación histórica para la página de desempeño |
| `GET` | `/ratings` | Fuerza de cada equipo de una liga |
| `GET` | `/ratings/history` | Evolución semanal de uno o dos equipos |
| `GET` | `/simulation` | Simulación del resto de la temporada |
| `POST` | `/simulation` | Escenario «¿y si…?» con resultados fijados |
| `POST` | `/hypothetical` | Partido hipotético entre dos equipos |

El detalle de cada campo está en [`docs/servicio.md`](docs/servicio.md).

---

## Estructura del proyecto

```text
analisis-dep-model/
├── analisis_model/
│   ├── models/            # Elo, Dixon-Coles, frecuencias y modelos de conteo
│   ├── data.py            # Carga de partidos desde MySQL
│   ├── history.py         # Historial combinado MySQL + CSV
│   ├── evaluation.py      # Walk-forward, log loss, Brier y calibración
│   ├── market.py          # Momios y probabilidades sin margen
│   ├── europe.py          # Ligas europeas
│   ├── extra_markets.py   # Córners, tiros, tarjetas y primer tiempo
│   ├── ratings.py         # Fuerza de los equipos
│   ├── scenarios.py       # Simulación de temporada y partido hipotético
│   ├── uefa.py            # Estudio de competiciones europeas
│   └── service.py         # Servicio FastAPI
├── config/zonas.json      # Zonas y desempates por liga
├── reports/               # Reportes de evaluación y parámetros elegidos
├── tests/                 # Pruebas con pytest
├── run_*.py               # Scripts de evaluación
├── predict.py             # Predicción desde la terminal
└── serve.py               # Arranque del servicio
```

---

## Datos

- **Partidos, estadísticas y momios recientes:** los descarga **analisis-dep-api** desde
  [API-Football](https://www.api-football.com/) y [The Odds API](https://the-odds-api.com/).
- **Historial y momios de cierre de temporadas anteriores:** archivos CSV de
  [football-data.co.uk](https://www.football-data.co.uk/), para uso personal.

---

## Autor

**Ricardo Martínez** · Desarrollador Full Stack · Durango, México
GitHub: [richmtx](https://github.com/richmtx)