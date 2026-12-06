# EnglishTeacher

Tutor de inglés por voz con avatar 2D. El usuario conversa en inglés como en una llamada; el personaje (Aria) responde en tiempo casi real y cambia de expresión según lo que dice. En paralelo, un analizador detecta errores de gramática, vocabulario y fluidez, y actualiza un perfil de aprendizaje que guía las siguientes conversaciones.

> **Estado:** Fase 1 (conversación en texto). Chat de texto provisional con Aria por streaming, con etiquetas de emoción por oración y memoria de la conversación. Ver el [plan de la v1](PLAN_V1.md).

## Arquitectura

```
Navegador (React + Vite)  ──  WebSocket /ws/session  ──  FastAPI
  chat (fase 1) → voz + avatar                            Tutor ─ LLMClient ─ proveedor (Gemini, Ollama, …)
                                                            │       └ costo, presupuesto, registro de llamadas
                                                            └ SentenceParser: oraciones + emoción en streaming
```

- **Streaming por oración.** El tutor escribe `[happy] That sounds amazing! [curious] What did you do there?`. El [parser](apps/api/app/services/sentence_parser.py) emite cada oración en cuanto se completa, con su emoción, para que en la fase 2 el TTS empiece a hablar mientras el LLM sigue generando.
- **Proveedores intercambiables.** Los servicios nunca llaman a un SDK directamente: pasan por [`LLMProvider`](apps/api/app/providers/llm.py). Tutor y analizador se configuran por separado en el `.env`.
- **Memoria.** Se envían al modelo los últimos `HISTORY_TURNS` mensajes; los que salen de esa ventana se resumen en segundo plano con el modelo del analizador. Un turno solo sale de la ventana cuando el resumen ya lo cubre.
- **Interrupción.** Un mensaje nuevo mientras Aria responde cancela la respuesta en curso, y solo lo que alcanzó a entregarse queda en el historial (base del barge-in de la fase 2).
- **Costo y presupuesto.** Cada llamada queda registrada (`LLMCall`: proveedor, modelo, tokens, latencia, costo estimado con [pricing.toml](apps/api/app/pricing.toml)). Si una respuesta se corta, los tokens se estiman, porque también se cobran. Las llamadas de pago se detienen al llegar a `LLM_BUDGET_USD - LLM_BUDGET_MARGIN_USD`; el gasto actual está en `GET /api/budget`.

En Docker, `web` (nginx) sirve el frontend y redirige `/api` y `/ws` al servicio `api`, así que el navegador habla siempre con un solo origen. En desarrollo hace lo mismo el proxy de Vite.

## Estructura

```
apps/
  api/   FastAPI · Python 3.11 · uv · SQLModel · ruff · mypy · pytest
    app/providers/   interfaz de LLM e implementaciones
    app/services/    tutor, parser, cliente de LLM, precios, prompts
    app/prompts/     prompts en Markdown (tutor.md, history_summary.md)
    scripts/         benchmark del tutor y conversación de prueba
  web/   React · Vite · TypeScript strict · Tailwind · ESLint · Prettier · Vitest
docker-compose.yml
.env.example
```

## Cómo correrlo

1. Copia la configuración y pon tu API key de Gemini en `TUTOR_API_KEY` y `ANALYZER_API_KEY`:

   ```bash
   cp .env.example .env
   ```

2. Elige una forma de correrlo:

   **Con Docker** (requiere Docker; en Windows, Docker Desktop con WSL2)

   ```bash
   docker compose up --build
   ```

   Abre http://localhost:8080.

   **En local** (requiere [uv](https://docs.astral.sh/uv/) y Node.js 26)

   ```bash
   # Terminal 1 — API en http://localhost:8000
   cd apps/api && uv sync && uv run uvicorn app.main:app --reload

   # Terminal 2 — web en http://localhost:5173
   cd apps/web && npm install && npm run dev
   ```

Docker y la API local comparten la misma base SQLite (`apps/api/data/tutor.db`), así que el historial y el registro de gasto son uno solo.

### Usar un modelo local (Ollama)

```bash
ollama pull llama3.2
```

En `.env`, para el tutor (el analizador puede seguir en Gemini):

```
TUTOR_MODEL=llama3.2
TUTOR_BASE_URL=http://localhost:11434/v1
TUTOR_REASONING_EFFORT=
```

Desde Docker, usa `http://host.docker.internal:11434/v1`.

## Resultados de la fase 1

Medido en una GTX 1660 Super (6 GB) con [scripts/bench_tutor.py](apps/api/scripts/bench_tutor.py): el tutor real (prompt, parser e historial) en una conversación de 6 turnos, 2 corridas por modelo. **1.ª oración** es el tiempo hasta la primera oración completa, que es lo que el TTS tendrá que esperar en la fase 2.

| Modelo | 1.er token p50 | 1.ª oración p50 | Etiquetas válidas | VRAM | Costo / turno | Observaciones |
|---|---|---|---|---|---|---|
| **gemini-3.5-flash-lite** (`minimal`) | 629 ms | **773 ms** | 25/25 | — | ~$0.0003 | Elegido para la nube. Respuestas cortas, *recasting* natural. |
| gemini-3.1-flash-lite (`minimal`) | 1458 ms | 1490 ms | 36/36 | — | ~$0.0002 | Lento e inestable (un turno tardó 24 s). |
| **llama3.2 3B** (Ollama) | 290 ms | **452 ms** | 27/32 | 2.6 GB | $0 | Elegido para local. A veces corrige explícitamente. |
| qwen3:4b-instruct (Ollama) | 325 ms | 471 ms | 30/38 | 3.1 GB | $0 | Repetitivo, pierde el hilo. |
| qwen3.5:4b (Ollama, sin *thinking*) | 427 ms | 672 ms | 27/36 | 3.8 GB | $0 | Corrige la gramática explícitamente. |
| gemma3:4b (Ollama) | 487 ms | 662 ms | 45/52 | 3.7 GB | $0 | Repite el error del usuario y se extiende. |

La VRAM es la memoria de GPU total medida con `nvidia-smi` con el modelo cargado (contexto de 4096 tokens), menos lo que ya ocupaba el escritorio. Con el escritorio de Windows la GPU ya usa ~1.5 GB, así que para Whisper + Kokoro + LLM local quedan ~4.5 GB: llama3.2 es el único candidato que deja margen.

**Conversación de aceptación** ([scripts/ws_conversation.py](apps/api/scripts/ws_conversation.py), 10 turnos por WebSocket): en el turno 1 el aprendiz da el nombre de su perro y de su hermana; en el turno 10 pregunta por ellos, cuando esos turnos ya solo existen en el resumen. Aria responde bien en los dos casos.

| Tutor | 1.ª oración p50 | Recuerda los datos del turno 1 |
|---|---|---|
| Gemini 3.5 Flash-Lite | 605 ms | ✅ |
| Ollama llama3.2 (analizador en Gemini) | 381 ms | ✅ |

Hallazgos para la fase 2:
- Ollama tarda ~5.6 s en el primer turno porque carga el modelo en la GPU: hay que precargarlo al iniciar la sesión.
- Cuando el resumen recorta el historial, Ollama vuelve a procesar el prompt (~2 s en ese turno).
- Gemini devolvió una vez una respuesta vacía con `200 OK`; ahora se reintenta una vez y, si sigue vacía, el cliente recibe un `error`.

Para repetir las mediciones:

```bash
cd apps/api
uv run python -m scripts.bench_tutor --model gemini-3.5-flash-lite \
  --base-url https://generativelanguage.googleapis.com/v1beta/openai/ --reasoning-effort minimal --runs 2
uv run python -m scripts.bench_tutor --model llama3.2 --base-url http://localhost:11434/v1 --runs 2
uv run python -m scripts.ws_conversation --url ws://localhost:8000/ws/session   # con la API corriendo
```

## Checks

Son los mismos que corre la CI (GitHub Actions) en cada PR. Los tests usan un proveedor falso: no hacen llamadas reales ni gastan.

```bash
# API
cd apps/api
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest

# Web
cd apps/web
npm run lint && npm run format:check && npm run typecheck && npm test && npm run build
```

## Fases

- [x] **0 — Esqueleto:** monorepo, Docker Compose, linters, CI, eco por WebSocket.
- [x] **1 — Conversación en texto:** proveedor `openai_compatible` (Gemini, Ollama), tutor con emociones, memoria, costo y presupuesto.
- [ ] **1b — Proveedores `anthropic` y `bedrock`.**
- [ ] **2 — Voz:** VAD, STT (faster-whisper), TTS (Kokoro), barge-in y métricas de latencia.
- [ ] **3 — Avatar:** máquina de estados y página `/avatar-debug`.
- [ ] **4 — Análisis y perfil:** analizador asíncrono, fluidez, puntajes por habilidad y resumen.
- [ ] **5 — Pulido:** vistas de perfil y métricas, evaluación del analizador y comparación de proveedores.
