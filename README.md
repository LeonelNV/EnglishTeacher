# EnglishTeacher

Tutor de inglés por voz con avatar 2D. El usuario conversa en inglés como en una llamada; el personaje (Aria) responde en tiempo casi real y cambia de expresión según lo que dice. En paralelo, un analizador detecta errores de gramática, vocabulario y fluidez, y actualiza un perfil de aprendizaje que guía las siguientes conversaciones.

> **Estado:** Fase 5 (pulido). Llamada por voz con Aria y su avatar. Cada respuesta del aprendiz se analiza en segundo plano: las correcciones aparecen en la transcripción y, al colgar, un resumen de la llamada. Un perfil por habilidad guía las siguientes conversaciones, y hay vistas de perfil y de métricas. Ver el [plan de la v1](PLAN_V1.md).

## Arquitectura

```
Navegador (React + Vite)                 WebSocket /ws/session              FastAPI
  micrófono → VAD (Silero, wasm) ── PCM16 16 kHz del turno ──────────►  STT (faster-whisper, GPU)
                                                                           │ texto
                                                                           ▼
                                                                        Tutor ─ LLMClient ─ proveedor
                                                                           │ oraciones + emoción (streaming)
  cola de audio por oración ◄── tutor.sentence + audio PCM16 24 kHz ◄──  TTS (Kokoro, GPU), una por oración
```

- **Streaming por oración.** El tutor escribe `[happy] That sounds amazing! [curious] What did you do there?`. El [parser](apps/api/app/services/sentence_parser.py) emite cada oración en cuanto se completa, con su emoción; Kokoro la sintetiza y se envía mientras el LLM sigue generando la siguiente.
- **Proveedores intercambiables.** Los servicios nunca llaman a un SDK directamente: pasan por [`LLMProvider`](apps/api/app/providers/llm.py). Tutor y analizador se configuran por separado en el `.env`.
- **Memoria.** Se envían al modelo los últimos `HISTORY_TURNS` mensajes; los que salen de esa ventana se resumen en segundo plano con el modelo del analizador. Un turno solo sale de la ventana cuando el resumen ya lo cubre.
- **Voz.** El VAD del navegador ([mic.ts](apps/web/src/audio/mic.ts)) corta el turno tras 900 ms de silencio y lo envía como un solo bloque PCM16. En el servidor, [ws/session.py](apps/api/app/ws/session.py) encadena STT → tutor → TTS; el texto de cada oración llega antes que su audio. Formatos en [audio.py](apps/api/app/audio.py).
- **Pausas del aprendiz.** Quien aprende hace pausas a media frase ("so right now I'm... uh..."). Si la transcripción suena incompleta (termina en "...", en una muletilla o en un conector como "and"/"the"/"my"; ver [turn_taking.py](apps/api/app/services/turn_taking.py)), el servidor espera hasta `TURN_HOLD_S` (1.5 s desde el fin de la voz) antes de responder. Si el aprendiz sigue hablando, Aria responde una sola vez a todas las partes. El tiempo de espera queda en `TurnMetrics.hold_ms`.
- **Avatar.** Una imagen por pose en [public/avatar/](apps/web/public/avatar/) (PNG 512×512 transparentes). La pose se deriva del estado de la llamada ([avatarPose.ts](apps/web/src/avatar/avatarPose.ts)):
  - `listen_idle` mientras el aprendiz habla, y `listen_nod` en sus pausas de más de 400 ms.
  - `thinking` desde que termina su turno.
  - `talk_<emoción>` cuando **empieza a sonar** cada oración; entre dos oraciones de la misma respuesta se mantiene la última.
  - `listen_idle` al terminar el audio o al interrumpir.

  Cambio de pose con fundido de 150 ms. El rebote al hablar sigue el volumen real del audio (`AnalyserNode`). `blink.png` aparece cada 3–6 s en `idle` y `listen_idle`. Si falta una imagen se muestra un placeholder. En `/avatar-debug` se fuerza cada pose a mano.
- **Análisis del aprendiz** ([ws/analysis.py](apps/api/app/ws/analysis.py)). Una *respuesta* es todo lo que el aprendiz dijo entre dos respuestas de Aria (puede ser de varios fragmentos). Cuando Aria empieza a responder, la respuesta pasa al análisis, que corre en segundo plano y en orden:
  1. Espera a que la conversación deje libre la GPU: Aria ya sintetizó su respuesta y el aprendiz no está hablando ni siendo transcrito.
  2. Vuelve a transcribir cada fragmento con `ANALYSIS_STT_MODEL` (`large-v3-turbo`) y un prompt "disfluente" que hace que Whisper conserve los errores (el modelo de la conversación los corrige).
  3. Calcula la fluidez ([fluency.py](apps/api/app/services/fluency.py)): palabras por minuto, pausas largas (> 0.5 s, también entre fragmentos) y muletillas.
  4. Le pide al analizador ([analyzer.md](apps/api/app/prompts/analyzer.md)) los errores con una lista cerrada de habilidades ([skills.py](apps/api/app/services/skills.py)), y las habilidades bien usadas. Se descartan las correcciones que no citan al aprendiz, que no cambian nada o que tocan una palabra que Whisper oyó con poca confianza.
  5. Guarda errores, fluidez y puntajes (`ErrorRecord`, `FluencyRecord`, `SkillState`, `SkillObservation`) y envía `analysis.result`.

  El puntaje de cada habilidad va de 0 a 1 y empieza en 0.5. Un acierto lo sube `α·(1−s)`; un error lo baja `α·(severidad/3)·s`, con α = `SKILL_ALPHA` (0.15). Al empezar una llamada, el tutor recibe en `PROFILE_SUMMARY` las 3 habilidades más débiles (con al menos 3 observaciones) y las 2 más fuertes. Al colgar, el servidor espera hasta `SUMMARY_WAIT_S` a los análisis pendientes y envía `session.summary`: fortalezas, 3 áreas de enfoque con un ejemplo, errores por área y estadísticas de fluidez. Un fallo del análisis solo se registra; la conversación sigue igual.

  Si el aprendiz interrumpe una respuesta de Aria antes de oír nada de ella (pasa cuando el STT hace que una frase incompleta parezca terminada), el análisis recupera esa respuesta y la une a lo que dice después.

  En el navegador, las correcciones aparecen bajo el último mensaje de cada respuesta: lo dicho tachado, la corrección y la explicación en español ([AnswerFeedbackCard](apps/web/src/analysis/AnswerFeedbackCard.tsx)). *Hide corrections* las oculta, y la preferencia se guarda en el navegador. Al colgar, el micrófono y el audio se cortan al instante; mientras llega `session.summary` se muestra "Preparing your summary…", y luego el [resumen](apps/web/src/analysis/SummaryPanel.tsx). Si la conexión se cierra sin resumen, se vuelve a la pantalla de inicio.
- **Barge-in.** En cuanto el VAD oye algo, el volumen de Aria baja; cuando confirma voz (250 ms), el audio se detiene y el cliente envía `user.speech_start` con la última oración que alcanzó a sonar. El servidor cancela LLM y TTS y quita del historial (y de la base, `Turn.interrupted`) lo que no se escuchó.
- **Pausas del aprendiz.** Si vuelve a hablar mientras se transcribe lo anterior, el servidor guarda esa parte y responde a las dos juntas cuando termina; si vuelve a hablar mientras Aria ya genera, la respuesta se cancela y la siguiente cubre ambas partes.
- **Primer token lento.** Los modelos en la nube a veces tardan 10-20 s en empezar. Si el primer token no llega en `TUTOR_FIRST_TOKEN_TIMEOUT_S` (4 s), se cancela y se reintenta una vez.
- **Respuesta vacía.** Con ciertas conversaciones Gemini responde vacío, sin dar razón y todas las veces (pasó con "For example, I rolled... The 7 Kingdong's knife."). Repetir la misma petición no sirve, así que el reintento agrega al mensaje del aprendiz una nota pidiéndole que responda; eso lo destrabó en 8 de 8 pruebas. Si aun así no llega nada, Aria dice "Sorry, I lost my train of thought. Could you say that again?" en vez de quedarse callada.
- **Métricas por turno** (`TurnMetrics`): STT, primer token y primera oración del LLM, TTS de la primera oración, fin del turno → primer audio en el servidor, y la latencia que reporta el navegador (`client.metrics`: su fin de voz → primer sonido).
- **Costo y presupuesto.** Cada llamada queda registrada (`LLMCall`: proveedor, modelo, tokens, latencia, costo estimado con [pricing.toml](apps/api/app/pricing.toml)). Si una respuesta se corta, los tokens se estiman, porque también se cobran. Las llamadas de pago se detienen al llegar a `LLM_BUDGET_USD - LLM_BUDGET_MARGIN_USD`; el gasto actual está en `GET /api/budget`.

En Docker, `web` (nginx) sirve el frontend y redirige `/api` y `/ws` al servicio `api`, así que el navegador habla siempre con un solo origen. En desarrollo hace lo mismo el proxy de Vite.

## Estructura

```
apps/
  api/   FastAPI · Python 3.11 · uv · SQLModel · ruff · mypy · pytest
    app/providers/   LLM, STT (faster-whisper) y TTS (Kokoro)
    app/services/    tutor, parser, cliente de LLM, precios, analizador, fluidez, perfil
    app/ws/          sesión WebSocket (pipeline de voz, barge-in), análisis y protocolo
    app/routes.py    GET /api/profile y /api/metrics
    app/prompts/     prompts en Markdown (tutor.md, history_summary.md, analyzer.md)
    scripts/         benchmarks del tutor y de voz, evaluación de STT y del análisis
    eval/            set de evaluación del analizador y proveedores a comparar
  web/   React · Vite · TypeScript strict · Tailwind · ESLint · Prettier · Vitest
    src/audio/       VAD, reproductor por oración, PCM
    src/call/        página de la llamada, estado y VoiceCall
    src/analysis/    correcciones y resumen de la llamada
    src/views/       páginas /profile y /metrics (gráficas en SVG, sin librerías)
docker-compose.yml       docker-compose.gpu.yml (GPU para Whisper y Kokoro)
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
   docker compose -f docker-compose.yml -f docker-compose.gpu.yml up --build
   ```

   Abre http://localhost:8080. La imagen de la API pesa varios GB (torch con CUDA) y el primer arranque descarga Whisper y Kokoro a `apps/api/models/`. Sin GPU NVIDIA, usa solo `docker-compose.yml` y pon `WHISPER_DEVICE=cpu` y `TTS_DEVICE=cpu` en `.env` (funciona, pero mucho más lento).

   **En local** (requiere [uv](https://docs.astral.sh/uv/) y Node.js 26)

   ```bash
   # Terminal 1 — API en http://localhost:8000
   cd apps/api && uv sync --group speech && uv run --group speech uvicorn app.main:app --reload

   # Terminal 2 — web en http://localhost:5173
   cd apps/web && npm install && npm run dev
   ```

Docker y la API local comparten la misma base SQLite (`apps/api/data/tutor.db`), así que el historial y el registro de gasto son uno solo.

Usa **audífonos** en Chrome o Edge: con bocinas, el micrófono puede oír a Aria y cortarla. Sin el grupo `speech` (o con `STT_PROVIDER=none` y `TTS_PROVIDER=none`) la app funciona como chat de texto.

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

### Proveedores de LLM

El tutor y el analizador se configuran por separado con `TUTOR_PROVIDER` / `ANALYZER_PROVIDER`:

| Proveedor | Para qué | Configuración |
|---|---|---|
| `openai_compatible` | Gemini, Ollama, OpenAI | `*_BASE_URL` y `*_API_KEY` |
| `anthropic` | Claude con el SDK oficial | `*_API_KEY` (o `ANTHROPIC_API_KEY`); `*_BASE_URL` no se usa |
| `bedrock` | Cualquier modelo de Bedrock con boto3 (Converse / ConverseStream) | `AWS_REGION`, `AWS_PROFILE` opcional; credenciales del entorno (`aws login`, `~/.aws`, variables `AWS_*`) |

`*_REASONING_EFFORT` se traduce para cada proveedor: `minimal`/`none` apaga el *thinking* en Claude (con Nova 1 no hace nada, porque no razona) y gpt-oss lo convierte en `low`, su nivel mínimo. Con Claude no se envía `temperature`: los modelos actuales rechazan valores distintos del predeterminado.

Ejemplo con Bedrock como tutor:

```
TUTOR_PROVIDER=bedrock
TUTOR_MODEL=amazon.nova-micro-v1:0
TUTOR_REASONING_EFFORT=
```

Usa IDs de modelo de la misma región (`amazon.nova-micro-v1:0`) y no perfiles multirregión (`us.…`, `global.…`): esos perfiles también enrutan a otras regiones y una SCP de la organización puede negarlo. Bedrock se probó corriendo la API localmente; en Docker el contenedor todavía no recibe las credenciales de AWS.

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

## Resultados de la fase 1b (Bedrock, us-east-1)

Mismo benchmark (1 corrida de 6 turnos por modelo), solo con modelos que tienen inferencia *on-demand* en us-east-1. Claude Haiku 5.5 y Nova 2 Lite solo existen como perfiles multirregión, y la SCP de la cuenta los niega (`AccessDeniedException`, sin costo).

| Modelo | 1.er token p50 | 1.ª oración p50 | Etiquetas válidas | Costo / corrida | Observaciones |
|---|---|---|---|---|---|
| **amazon.nova-micro-v1:0** | 405 ms | **544 ms** | 14/18 | $0.00017 | El más rápido y barato. Abusa de `[neutral]`. |
| amazon.nova-lite-v1:0 | 434 ms | 674 ms | 15/19 | $0.00029 | Más variedad de emociones, algo más lento. |
| openai.gpt-oss-20b-1:0 (`low`) | 518 ms | 604 ms | 12/13 | $0.00038 | Razona antes de responder; sigue peor la persona. |

`complete_json` (salida estructurada vía una herramienta forzada) devolvió JSON válido en los tres.

Conversación de aceptación con **Nova Micro** como tutor y Gemini como analizador: 1.ª oración p50 de **549 ms**, y en el turno 10 recuerda a Rocky y a Valeria ✅. Sus respuestas son correctas pero menos expresivas que las de Gemini (casi todo `[neutral]`), así que **Gemini 3.5 Flash-Lite sigue siendo el tutor por defecto**; Nova Micro queda como alternativa barata.

El proveedor `anthropic` (API directa de Claude) está probado solo con mocks porque no hay API key.

Gasto real total registrado en el ledger hasta esta fase: **~$0.02** de $5.

## Resultados de la fase 2 (voz)

Medido en la GTX 1660 Super, con Gemini 3.5 Flash-Lite como tutor. La voz del aprendiz es Kokoro (`am_adam`) diciendo las frases de la conversación de aceptación, con sus errores.

**STT** (faster-whisper, 4 frases, greedy, con timestamps por palabra):

| Modelo | int8 | float16 |
|---|---|---|
| small.en | 458 ms | 1074 ms |
| base.en | **188 ms** | 317 ms |

En esta GPU int8 es el más rápido. Los timestamps por palabra (que usará la fase 4) cuestan ~10 ms. Kokoro tarda **110-150 ms** por oración. VRAM de Whisper `small.en` + Kokoro: **~1.0 GB**.

**Conversación de 10 turnos por WebSocket** ([scripts/voice_bench.py](apps/api/scripts/voice_bench.py)), latencias del servidor desde que recibe el turno hasta que envía el primer audio:

| Whisper | STT p50 | LLM 1.ª oración p50 | TTS p50 | Fin del turno → primer audio p50 / p95 |
|---|---|---|---|---|
| small.en | 624 ms | 563 ms | 150 ms | **1378 ms** / 11659 ms* |
| base.en | 233 ms | 554 ms | 132 ms | **917 ms** / 1161 ms |

\* Un turno en que Gemini tardó 18.8 s en dar el primer token. Por eso existe ahora el reintento por primer token lento.

Las dos versiones recuerdan los datos del turno 1 en el turno 10. `base.en` transcribió peor una frase ("We may be go" en vez de "We maybe go").

**En el navegador** (Edge con un micrófono falso que reproduce un WAV del aprendiz; se mide desde que termina la voz en el audio hasta que suena la respuesta):

| Configuración | Silencio de fin de turno | Fin del turno (VAD) → primer sonido | Fin de la voz → primer sonido |
|---|---|---|---|
| small.en, 600 ms | ~545 ms | 1350-1800 ms | **~1.9-2.3 s** |
| base.en, 600 ms | ~545 ms | ~1225 ms | **~1.8 s** |
| base.en, 400 ms | ~350 ms | ~1245 ms | **~1.6 s**, pero corta el turno en pausas cortas |

- **Barge-in:** el volumen baja en el primer frame con voz y el audio se detiene 190 ms después, al confirmarse la voz; el servidor cancela la respuesta en ~10 ms. La oración que no sonó desaparece del historial.
- **Meta de < 1.5 s:** el servidor la cumple (1.38 s con `small.en`), la experiencia completa no: al tiempo del servidor se suma el silencio que el VAD espera para saber que el turno terminó. En el navegador además el STT fue más lento que en el benchmark (444-506 ms con `base.en`), porque el audio incluye el relleno y el silencio final, y el navegador compite por la CPU.
- **Docker con GPU** (`docker-compose.gpu.yml`): misma latencia que en Windows nativo (~2.0-2.3 s percibidos con `small.en`), ~1.3 GB de VRAM para Whisper y Kokoro. La imagen de la API pesa ~7 GB (torch y las librerías de CUDA).
- **Evaluar el STT con tu voz** ([stt_eval.py](apps/api/scripts/stt_eval.py)):
  1. Con `SAVE_AUDIO=true`, cada turno de voz se guarda en `data/audio/<sesión>/` (WAV + `manifest.jsonl`, con el contexto que tenía Whisper). No sale de tu máquina.
  2. `uv run --group speech python -m scripts.stt_eval refs` crea `references.tsv` con lo que transcribió el servidor. Corrige las líneas mal transcritas con lo que dijiste realmente; `?` omite un turno.
  3. `uv run --group speech python -m scripts.stt_eval run -v` compara modelos con y sin contexto (WER, latencia, VRAM) y muestra cada turno con errores.

  Resultado con una llamada real (18 turnos, 290 palabras; la referencia es lo que transcribió `small.en`, revisado por el aprendiz):

  | Configuración | Turnos distintos | p50 | VRAM |
  |---|---|---|---|
  | `small.en` (actual) | — | 615 ms | ~360 MB |
  | `small.en` + contexto | 3/18 | 640 ms | ~360 MB |
  | `distil-small.en` | 6/18 | 430 ms | ~230 MB |
  | `distil-small.en` + contexto | 10/18, con bucles inventados | 450 ms (p95 3.7 s) | ~230 MB |
  | `large-v3-turbo` (± contexto) | 6/18 | 1.4 s | ~900 MB |

  Se queda `small.en` sin contexto (`WHISPER_CONTEXT=false`). El contexto no corrigió nada y sí cambió el sentido de una frase ("I can put" → "I can't put"). `distil-small.en` es más rápido pero comete errores propios ("relats", "When I write writing"). `large-v3-turbo` agrega ~0.8 s a cada respuesta.

  Para la fase 4: `small.en` normaliza la gramática del aprendiz. Los otros tres modelos escucharon "Today **are** playing the Miami Heat" y "for most of the people **is** hard", y `small.en` escribió "Today **I'm** playing" y "**it's** hard". `large-v3-turbo` es más literal (conserva repeticiones como "with my with my friends"). Como el análisis de errores corre en segundo plano y la latencia no le importa, podría usar una transcripción más literal que la de la conversación.
- **Llamadas reales (fase 2b):** con 600 ms de silencio, las pausas del aprendiz partían cada respuesta en 2-4 fragmentos, y dos veces Aria empezó a hablar a media frase ("so right now I'm..."). Por eso el silencio subió a 900 ms y se agregó la espera para turnos incompletos.
- **Whisper corrige errores**: "I goed" se transcribe "I go". Es importante para el analizador de la fase 4.

Para repetir las mediciones:

```bash
cd apps/api
uv run python -m scripts.bench_tutor --model gemini-3.5-flash-lite \
  --base-url https://generativelanguage.googleapis.com/v1beta/openai/ --reasoning-effort minimal --runs 2
uv run python -m scripts.bench_tutor --model llama3.2 --base-url http://localhost:11434/v1 --runs 2
uv run python -m scripts.bench_tutor --provider bedrock --model amazon.nova-micro-v1:0
uv run python -m scripts.ws_conversation --url ws://localhost:8000/ws/session   # con la API corriendo
uv run --group speech python -m scripts.voice_bench --url ws://localhost:8000/ws/session
```

## Resultados de la fase 3 (avatar)

Prueba E2E en Edge con micrófono falso (voz sintética), Gemini y Kokoro; secuencia de poses registrada en la página:

```
idle → thinking → talk_happy → talk_curious → listen_idle            (saludo: la emoción cambia al sonar cada oración)
listen_nod → thinking → listen_idle → listen_nod → thinking          ("...I went to the" + "beach with my friends": una sola respuesta)
talk_surprised → talk_curious → (interrupción) listen_idle           (el avatar vuelve a escuchar 20 ms después de cortar el audio)
```

- Cada fin de turno pasa por `listen_nod` ~0.5 s antes de `thinking`: la pausa de 400 ms siempre llega antes que los 900 ms que cierran el turno. Se lee como un "ajá" antes de pensar.
- Con una imagen bloqueada se muestra su placeholder, y `/avatar-debug` la marca como faltante.

## Resultados de la fase 4a (análisis)

**Transcripción literal.** Con las 18 referencias de tu llamada (`stt_eval`), `large-v3-turbo` con el prompt disfluente conservó los 4 errores del aprendiz que había en las referencias, entre ellos "Today are playing" y "for most of the people is hard", que `small.en` corregía. Tarda ~1.3 s por fragmento y usa ~0.8 GB más de VRAM (total medido: 3.3 GB de 6 GB).

**Latencia de la conversación.** Medida con `voice_bench`. `--pace` espera como en una llamada real: suena el audio de Aria y luego el aprendiz habla lo que dura su clip.

| Medición (p50 / p95, ms) | STT | fin del turno → primer audio |
|---|---|---|
| Con ritmo real, sin análisis | 843 / 921 | 1837 / 2481 |
| Con ritmo real, con análisis | 835 / 975 | 1756 / 8331 (*) |
| Sin pausas, sin análisis | 606 / 733 | 1598 / 3567 |
| Sin pausas, con análisis y sin la espera de GPU | **1969 / 2026** | 2780 / 3127 |
| Sin pausas, con análisis y con la espera de GPU | 572 / 1758 | 1418 / 2570 |

- Compartir la GPU triplicaba el STT de la conversación. Por eso la transcripción literal espera a que la conversación esté inactiva. Con ritmo real nunca se traslapan: el análisis termina mientras suena Aria, y el STT es el mismo con y sin análisis. El STT sube de ~600 a ~840 ms con ritmo real, con o sin análisis: la GPU baja su frecuencia entre turnos.
- (*) Un turno en el que el stream de Gemini se detuvo 12 s después del primer token (una llamada del analizador tardó 18 s en ese mismo momento). Es variabilidad de Gemini, no de la GPU.
- Sin pausas (el peor caso, poco realista), el análisis queda atrás y termina después de colgar: se guarda igual, pero el resumen no lo incluye.

**El analizador con tu llamada** (`analysis_eval`, `gemini-3.5-flash-lite`, 14 respuestas, ~$0.0005 por respuesta):
- Detecta "there is some things" → "there are", "depends of" → "depends on", "in the right side" → "on the right side", "I just relax" → "relaxed" y "most of the people" → "most people".
- No detecta el sujeto faltante en "Today are playing" ni en "for most of the people is hard", ni siquiera con reasoning `low` o pidiéndole antes la respuesta corregida. `gemini-3.6-flash` y `gemini-3.8-flash` no respondieron con esta llave (429 y timeout).
- `amazon.nova-lite-v1:0` (Bedrock) cuesta un tercio (~$0.00014 por respuesta) y sí detectó el "it" que falta en "for most of the people is hard", pero inventa correcciones ("they are" → "they are winning", "left hand" → "left arm") y marca repeticiones que el prompt excluye. Se queda Gemini.
- Las palabras con poca confianza resultaron ser justamente los errores del aprendiz: en la transcripción literal, "is" y "of" tenían 0.33 porque a Whisper le parecen improbables. Con el umbral inicial (0.5), la protección descartaba esas correcciones; quedó en 0.2.

```bash
cd apps/api
uv run --group speech python -m scripts.analysis_eval -s <sesión>                   # transcripción literal + analizador
uv run --group speech python -m scripts.analysis_eval -s <sesión> --text reference  # analiza lo que dijiste (references.tsv)
uv run --group speech python -m scripts.voice_bench --pace
```

## Resultados de la fase 4b (interfaz)

Prueba E2E en Edge con micrófono falso (voz sintética con errores), contra Docker:
- "Yesterday I have a meeting very long with my boss." → dos tarjetas: "Yesterday I have → Yesterday I had" y "a meeting very long → a very long meeting", con su explicación en español. En otra corrida también salió "I work like → I work as a software developer": el analizador no siempre marca lo mismo.
- El STT escribió la pausa de la primera respuesta como "...I went to **they**.", así que Aria empezó a responder. El aprendiz siguió hablando antes de oírla, y las dos partes se analizaron como una sola respuesta (2 fragmentos, 1 pausa larga de 1.4 s).
- Al colgar con un análisis pendiente, "Preparing your summary…" duró 2.3 s y el resumen ya incluyó esa respuesta. Sin análisis pendientes, el resumen llega en ~20 ms.

## Resultados de la fase 5a (evaluación del analizador)

**El set** ([analyzer_cases.yaml](apps/api/eval/analyzer_cases.yaml)): 49 respuestas etiquetadas a mano, 47 activas (2 en `skip`), con 41 errores y 17 respuestas sin errores.
- 29 respuestas de cuatro llamadas reales, tal como las transcribió el STT literal, con las correcciones revisadas por el aprendiz.
- 15 respuestas escritas con errores típicos de hispanohablantes.
- 5 respuestas escritas sin errores.

Criterios: las disfluencias y el inglés informal correcto no son errores; los calcos del español que un profesor nativo corregiría sí. Una etiqueta puede aceptar varias habilidades (`skill: [word_choice, collocations]`).

**Métricas** ([eval_analyzer.py](apps/api/scripts/eval_analyzer.py)):
- **Precisión:** qué parte de las correcciones son errores reales.
- **Recall:** qué parte de los errores encontró. Una corrección encuentra un error cuando marcan palabras que se traslapan.
- **Skill:** de los errores encontrados, cuántos tienen una habilidad aceptada.
- **Inventadas:** correcciones en respuestas sin errores.

**Ajuste del prompt.** Una cuarta parte fija de los casos (12, por hash del id) quedó fuera mientras ajustaba [analyzer.md](apps/api/app/prompts/analyzer.md). Los ejemplos del prompt son distintos a los del set.
- Qué se agregó:
  - orden de palabras del español (verbo antes del sujeto, adverbio entre verbo y objeto);
  - sujeto faltante dentro de oraciones subordinadas;
  - "the" en vez de posesivo, y "by" para el autor de una obra;
  - calcos y falsos amigos;
  - una sección para elegir la habilidad: palabra distinta = vocabulario, aunque sea un verbo; tiempo equivocado = `verb_tense`;
  - no corregir alternativas correctas, nombres propios ni palabras dichas en español a propósito.
- La regla de nombres propios salió de un caso reservado ("George R. R. Murray → Martin"), así que la partición reservada ya no está del todo sin ver.

Mismo modelo (`gemini-3.5-flash-lite`, reasoning `minimal`), los 47 casos, 2 corridas:

| Prompt | Precisión | Recall | Recall vocabulario | Skill | Inventadas |
|---|---|---|---|---|---|
| Fase 4 | 90% | 68% | 40% | 95% | 0 de 34 |
| Fase 5a | 89% | 77% | 60% | 92% | 3 de 34 |

- Detecta 9 puntos más de errores (20 más en vocabulario) con casi la misma precisión. "I like a lot that story" ya sale como orden de palabras, no como tiempo verbal.
- Siguen escapándose "Today are playing the Miami Heat…", "matches" en vez de "games", "small/large books" en vez de "short/long", y "relaxed" en vez de "relaxing".
- Entre corridas iguales los números varían 2–4 puntos: el set es chico y el modelo no es determinista.
- Reasoning `low` no da una mejora consistente: con el prompt anterior salió peor (85% / 71%) y con el final un poco mejor (tabla de abajo). Cuesta y tarda lo mismo; el analizador se queda en `minimal` hasta tener un set más grande.

**Comparación de proveedores** ([compare_providers.py](apps/api/scripts/compare_providers.py), [providers.yaml](apps/api/eval/providers.yaml)). Mismo prompt, 47 casos, 2 corridas. "Costo por llamada" es lo que costaría analizar una llamada de ~10 minutos (15 respuestas):

| Analizador | Precisión | Recall | Skill | Inventadas | p50 | Costo por llamada | Fallos |
|---|---|---|---|---|---|---|---|
| **gemini-3.5-flash-lite (minimal)** | 88% | 73% | 93% | 3 de 34 | 1023 ms | $0.0107 | 0 |
| gemini-3.5-flash-lite (low) | 87% | 76% | 97% | 3 de 34 | 1033 ms | $0.0107 | 0 |
| nova-micro (Bedrock) | 41% | 68% | 11% | 38 de 34 | 819 ms | $0.0015 | 0 |
| nova-lite (Bedrock) | 41% | 78% | 34% | 46 de 34 | 1158 ms | $0.0026 | 0 |
| gpt-oss-20b (Bedrock) | 60% | 43% | 54% | 6 de 34 | 1976 ms | $0.0034 | 2 |
| qwen3:4b-instruct (Ollama, local) | 76% | 32% | 69% | 2 de 34 | 2033 ms | $0 | 0 |

- **Gemini sigue siendo el analizador.** Es el único con precisión alta y recall aceptable. Cuesta ~1 centavo de dólar por llamada.
- **Nova Micro y Nova Lite** son 4–7 veces más baratos y Nova Lite tiene buen recall, pero inventan más de una corrección por respuesta sin errores y casi nunca eligen bien la habilidad. Mostrarle eso al aprendiz haría más daño que bien.
- **gpt-oss-20b** encuentra menos de la mitad de los errores y a veces devuelve JSON inválido. **qwen3:4b** local es gratis y casi no inventa, pero encuentra un tercio de los errores: sirve para correr sin internet, no como opción por defecto.
- Gasto total registrado en Bedrock en todo el proyecto: ~$0.06 de los $5 del tope.

```bash
cd apps/api
uv run python -m scripts.eval_analyzer run --runs 2 -v           # analizador del .env, todo el set
uv run python -m scripts.eval_analyzer run --split tune          # solo los casos para ajustar
uv run python -m scripts.compare_providers --runs 2 --only nova  # configs cuyo nombre contiene "nova"
uv run --group speech python -m scripts.eval_analyzer draft      # borrador de casos desde las llamadas guardadas
```

Los casos que salen de llamadas nuevas se revisan antes de subirlos al repo, porque pueden contener datos personales.

## Resultados de la fase 5b (perfil y métricas)

Dos páginas nuevas, enlazadas desde el encabezado (Call · Profile · Metrics). Los enlaces se ocultan durante una llamada, porque cambiar de página la terminaría.

- **`/profile`** ([ProfilePage.tsx](apps/web/src/views/ProfilePage.tsx), `GET /api/profile`):
  - Muestra las habilidades por área. Cada una tiene su puntaje de 0 a 100, una línea con el puntaje después de cada respuesta (escala fija, con 50 como referencia) y sus errores recientes sin repetir.
  - Arriba, "What Aria is working on": las habilidades débiles y fuertes que recibe el tutor en `PROFILE_SUMMARY`.
  - Al final, la fluidez por llamada: palabras por minuto, muletillas por cada 100 palabras y pausas largas.
- **`/metrics`** ([MetricsPage.tsx](apps/web/src/views/MetricsPage.tsx), `GET /api/metrics?sessions=N`):
  - p50 y p95 de cada etapa (STT, primer token, primera oración, TTS, y el fin de tu turno → Aria habla, medido en el servidor y en el navegador), sobre las últimas 5, 10, 20 o todas las llamadas.
  - Una tabla por llamada y otra de llamadas al LLM por propósito, con su costo.

Los cálculos (percentiles, perfil, fluidez) son funciones puras con tests ([metrics.py](apps/api/app/services/metrics.py), [profile.py](apps/api/app/services/profile.py)). Las rutas son síncronas: FastAPI las corre en un hilo y las consultas a SQLite no bloquean las llamadas de voz.

Las llamadas de prueba (benchmarks y E2E) aparecen en las métricas con la etiqueta *Test* y no cuentan para el perfil (ver la fase 5c).

## Resultados de la fase 5c (identidad visual)

Solo cambia el aspecto: las funciones y la estructura de las páginas son las mismas.

- **Dirección "Lavanda":** se eligió entre dos propuestas que se vieron en el navegador. La paleta sale de los lilas del suéter de Aria, con un acento durazno cálido para las acciones principales ("Start call", "New call").
- **Tokens:** viven en [theme.css](apps/web/src/design/theme.css) como `@theme` de Tailwind 4, así que cada color es también una utilidad (`bg-primary`, `text-muted`, `border-line`…). Todos los pares de texto y fondo cumplen un contraste de al menos 4.5:1.
- **Tipografía:** Plus Jakarta Sans, servida desde el propio sitio (`@fontsource-variable`), sin pedirla a Google Fonts.
- **Componentes base:** `card`, `btn-*`, `field`, `chip`, burbujas, tablas y `stage`. Se usan igual en la llamada, el resumen, el perfil y las métricas.
- **Estados de la llamada:** el halo alrededor de Aria y el punto del indicador cambian de color con transiciones suaves. Es lila cuando escucha, durazno mientras hablas, amarillo mientras piensa y violeta con un "respiro" mientras habla. Con `prefers-reduced-motion` las animaciones se desactivan.
- **Celular:** el diseño se ajusta desde 360 px de ancho. Las tablas se desplazan en horizontal en vez de partir las palabras.

### Llamadas de prueba

Los benchmarks (`voice_bench`, `ws_conversation`) y el navegador abierto con `?test` (por ejemplo `http://localhost:5173/?test`) envían `test: true` en `session.start`. Esas llamadas se guardan y se analizan igual que las demás, pero no mueven los puntajes del perfil. En las métricas llevan la etiqueta *Test*.

Las llamadas hechas antes de esta fase cuentan como reales. Para limpiar el perfil se usa [profile_cleanup.py](apps/api/scripts/profile_cleanup.py):

```bash
cd apps/api
uv run python -m scripts.profile_cleanup list                       # todas las llamadas, reales y de prueba
uv run python -m scripts.profile_cleanup mark-test --except a1b2c3d4 # todas menos esas
uv run python -m scripts.profile_cleanup mark-real e5f6a7b8          # deshacer
uv run python -m scripts.profile_cleanup rebuild                     # recalcular los puntajes
```

Los ids se pueden abreviar a cualquier prefijo único. Antes de escribir, el script copia la base (`tutor.db.bak-<hora>`). No borra nada: el perfil se recalcula a partir de las observaciones de las llamadas reales, en orden.

## Checks

Son los mismos que corre la CI (GitHub Actions) en cada PR. Los tests usan proveedores falsos (LLM, STT y TTS): no hacen llamadas reales, no gastan y no necesitan el grupo `speech`.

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
- [x] **1b — Proveedores `anthropic` y `bedrock`.**
- [x] **2 — Voz:** VAD, STT (faster-whisper), TTS (Kokoro), barge-in y métricas de latencia.
- [x] **3 — Avatar:** máquina de estados y página `/avatar-debug`.
- [x] **4 — Análisis y perfil:** analizador asíncrono, fluidez, puntajes por habilidad y resumen.
- [ ] **5 — Pulido:**
  - [x] **5a:** evaluación del analizador y comparación de proveedores.
  - [x] **5b:** vistas de perfil y métricas.
  - [x] **5c:** identidad visual y llamadas de prueba.
  - [ ] **5d:** README final y prueba con un clon limpio.
