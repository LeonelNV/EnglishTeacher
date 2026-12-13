# Arquitectura y decisiones de diseño

Detalle técnico de EnglishTeacher. El resumen y el diagrama están en el [README](../README.md); los resultados medidos en cada fase, en la [bitácora](bitacora.md).

## Flujo de una llamada

```
Navegador (React + Vite)                 WebSocket /ws/session              FastAPI
  micrófono → VAD (Silero, wasm) ── PCM16 16 kHz del turno ──────────►  STT (faster-whisper, GPU)
                                                                           │ texto
                                                                           ▼
                                                                        Tutor ─ LLMClient ─ proveedor
                                                                           │ oraciones + emoción (streaming)
  cola de audio por oración ◄── tutor.sentence + audio PCM16 24 kHz ◄──  TTS (Kokoro, GPU), una por oración
```

- **Streaming por oración.** El tutor escribe `[happy] That sounds amazing! [curious] What did you do there?`. El [parser](../apps/api/app/services/sentence_parser.py) emite cada oración en cuanto se completa, con su emoción; Kokoro la sintetiza y se envía mientras el LLM sigue generando la siguiente.
- **Proveedores intercambiables.** Los servicios nunca llaman a un SDK directamente: pasan por [`LLMProvider`](../apps/api/app/providers/llm.py). Tutor y analizador se configuran por separado en el `.env`.
- **Memoria.** Se envían al modelo los últimos `HISTORY_TURNS` mensajes; los que salen de esa ventana se resumen en segundo plano con el modelo del analizador. Un turno solo sale de la ventana cuando el resumen ya lo cubre.
- **Voz.** El VAD del navegador ([mic.ts](../apps/web/src/audio/mic.ts)) corta el turno tras 900 ms de silencio y lo envía como un solo bloque PCM16. En el servidor, [ws/session.py](../apps/api/app/ws/session.py) encadena STT → tutor → TTS; el texto de cada oración llega antes que su audio. Formatos en [audio.py](../apps/api/app/audio.py).
- **Pausas del aprendiz.** Quien aprende hace pausas a media frase ("so right now I'm... uh..."). Si la transcripción suena incompleta (termina en "...", en una muletilla o en un conector como "and"/"the"/"my"; ver [turn_taking.py](../apps/api/app/services/turn_taking.py)), el servidor espera hasta `TURN_HOLD_S` (1.5 s desde el fin de la voz) antes de responder. Si el aprendiz sigue hablando, Aria responde una sola vez a todas las partes. El tiempo de espera queda en `TurnMetrics.hold_ms`.
- **Avatar.** Una imagen por pose en [public/avatar/](../apps/web/public/avatar/) (PNG 512×512 transparentes). La pose se deriva del estado de la llamada ([avatarPose.ts](../apps/web/src/avatar/avatarPose.ts)):
  - `listen_idle` mientras el aprendiz habla, y `listen_nod` en sus pausas de más de 400 ms.
  - `thinking` desde que termina su turno.
  - `talk_<emoción>` cuando **empieza a sonar** cada oración; entre dos oraciones de la misma respuesta se mantiene la última.
  - `listen_idle` al terminar el audio o al interrumpir.

  Cambio de pose con fundido de 150 ms. El rebote al hablar sigue el volumen real del audio (`AnalyserNode`). `blink.png` aparece cada 3–6 s en `idle` y `listen_idle`. Si falta una imagen se muestra un placeholder. En `/avatar-debug` se fuerza cada pose a mano.
- **Análisis del aprendiz** ([ws/analysis.py](../apps/api/app/ws/analysis.py)). Una *respuesta* es todo lo que el aprendiz dijo entre dos respuestas de Aria (puede ser de varios fragmentos). Cuando Aria empieza a responder, la respuesta pasa al análisis, que corre en segundo plano y en orden:
  1. Espera a que la conversación deje libre la GPU: Aria ya sintetizó su respuesta y el aprendiz no está hablando ni siendo transcrito.
  2. Vuelve a transcribir cada fragmento con `ANALYSIS_STT_MODEL` (`large-v3-turbo`) y un prompt "disfluente" que hace que Whisper conserve los errores (el modelo de la conversación los corrige).
  3. Calcula la fluidez ([fluency.py](../apps/api/app/services/fluency.py)): palabras por minuto, pausas largas (> 0.5 s, también entre fragmentos) y muletillas.
  4. Le pide al analizador ([analyzer.md](../apps/api/app/prompts/analyzer.md)) los errores con una lista cerrada de habilidades ([skills.py](../apps/api/app/services/skills.py)), y las habilidades bien usadas. Se descartan las correcciones que no citan al aprendiz, que no cambian nada o que tocan una palabra que Whisper oyó con poca confianza.
  5. Guarda errores, fluidez y puntajes (`ErrorRecord`, `FluencyRecord`, `SkillState`, `SkillObservation`) y envía `analysis.result`.

  El puntaje de cada habilidad va de 0 a 1 y empieza en 0.5. Un acierto lo sube `α·(1−s)`; un error lo baja `α·(severidad/3)·s`, con α = `SKILL_ALPHA` (0.15). Al empezar una llamada, el tutor recibe en `PROFILE_SUMMARY` las 3 habilidades más débiles (con al menos 3 observaciones) y las 2 más fuertes. Al colgar, el servidor espera hasta `SUMMARY_WAIT_S` a los análisis pendientes y envía `session.summary`: fortalezas, 3 áreas de enfoque con un ejemplo, errores por área y estadísticas de fluidez. Un fallo del análisis solo se registra; la conversación sigue igual.

  Si el aprendiz interrumpe una respuesta de Aria antes de oír nada de ella (pasa cuando el STT hace que una frase incompleta parezca terminada), el análisis recupera esa respuesta y la une a lo que dice después.

  En el navegador, las correcciones aparecen bajo el último mensaje de cada respuesta: lo dicho tachado, la corrección y la explicación en español ([AnswerFeedbackCard](../apps/web/src/analysis/AnswerFeedbackCard.tsx)). *Hide corrections* las oculta, y la preferencia se guarda en el navegador. Al colgar, el micrófono y el audio se cortan al instante; mientras llega `session.summary` se muestra "Preparing your summary…", y luego el [resumen](../apps/web/src/analysis/SummaryPanel.tsx). Si la conexión se cierra sin resumen, se vuelve a la pantalla de inicio.
- **Barge-in.** En cuanto el VAD oye algo, el volumen de Aria baja; cuando confirma voz (250 ms), el audio se detiene y el cliente envía `user.speech_start` con la última oración que alcanzó a sonar. El servidor cancela LLM y TTS y quita del historial (y de la base, `Turn.interrupted`) lo que no se escuchó.
- **Pausas del aprendiz.** Si vuelve a hablar mientras se transcribe lo anterior, el servidor guarda esa parte y responde a las dos juntas cuando termina; si vuelve a hablar mientras Aria ya genera, la respuesta se cancela y la siguiente cubre ambas partes.
- **Primer token lento.** Los modelos en la nube a veces tardan 10-20 s en empezar. Si el primer token no llega en `TUTOR_FIRST_TOKEN_TIMEOUT_S` (4 s), se cancela y se reintenta una vez.
- **Respuesta vacía.** Con ciertas conversaciones Gemini responde vacío, sin dar razón y todas las veces (pasó con "For example, I rolled... The 7 Kingdong's knife."). Repetir la misma petición no sirve, así que el reintento agrega al mensaje del aprendiz una nota pidiéndole que responda; eso lo destrabó en 8 de 8 pruebas. Si aun así no llega nada, Aria dice "Sorry, I lost my train of thought. Could you say that again?" en vez de quedarse callada.
- **Métricas por turno** (`TurnMetrics`): STT, primer token y primera oración del LLM, TTS de la primera oración, fin del turno → primer audio en el servidor, y la latencia que reporta el navegador (`client.metrics`: su fin de voz → primer sonido).
- **Costo y presupuesto.** Cada llamada queda registrada (`LLMCall`: proveedor, modelo, tokens, latencia, costo estimado con [pricing.toml](../apps/api/app/pricing.toml)). Si una respuesta se corta, los tokens se estiman, porque también se cobran. Las llamadas de pago se detienen al llegar a `LLM_BUDGET_USD - LLM_BUDGET_MARGIN_USD`; el gasto actual está en `GET /api/budget`.

En Docker, `web` (nginx) sirve el frontend y redirige `/api` y `/ws` al servicio `api`, así que el navegador habla siempre con un solo origen. En desarrollo hace lo mismo el proxy de Vite.

## Proveedores de LLM (detalle)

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

## Modelo local con Ollama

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
