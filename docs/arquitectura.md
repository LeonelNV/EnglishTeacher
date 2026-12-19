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

- **Streaming por oración.** El tutor escribe `[happy] That sounds amazing! [curious] What did you do there?`. El [parser](../apps/api/app/services/sentence_parser.py) emite cada oración en cuanto se completa, con su emoción; Kokoro la sintetiza y se envía mientras el LLM sigue generando la siguiente. Algunas etiquetas que el modelo inventa se cambian por la emoción más cercana (`friendly` → `happy`, `apologizing` → `sad`, `sympathetic` → `encouraging`; ver `ALIASES` en [emotions.py](../apps/api/app/emotions.py)); cualquier otra queda en `neutral`.
- **Proveedores intercambiables.** Los servicios nunca llaman a un SDK directamente: pasan por [`LLMProvider`](../apps/api/app/providers/llm.py). Tutor y analizador se configuran por separado en el `.env`.
- **Memoria.** Se envían al modelo los últimos `HISTORY_TURNS` mensajes; los que salen de esa ventana se resumen en segundo plano con el modelo del analizador. Un turno solo sale de la ventana cuando el resumen ya lo cubre.
- **Voz.** El VAD del navegador ([mic.ts](../apps/web/src/audio/mic.ts)) corta el turno tras 900 ms de silencio y lo envía como un solo bloque PCM16. En el servidor, [ws/session.py](../apps/api/app/ws/session.py) encadena STT → tutor → TTS; el texto de cada oración llega antes que su audio. Formatos en [audio.py](../apps/api/app/audio.py).
- **STT con segunda opinión** ([providers/stt.py](../apps/api/app/providers/stt.py)). La conversación usa `small.en`, que es rápido pero confunde nombres propios y palabras en español ("Jaguares" → "Juarez"). Cuando lo hace, suele quedar inseguro de esa palabra. Si alguna palabra real (sin muletillas) queda con confianza menor que `STT_SECOND_OPINION_BELOW` (0.4), `large-v3-turbo` transcribe el turno otra vez. Es el mismo modelo del análisis, ya cargado, así que no usa más VRAM. Pasa en uno de cada tres o cuatro turnos y suma ~1.3 s a ese turno. `manifest.jsonl` guarda el primer texto en `first_pass`. Medición y alternativas en la [bitácora](bitacora.md).
- **Pausas del aprendiz.** Quien aprende hace pausas a media frase ("so right now I'm... uh..."). Si la transcripción suena incompleta (termina en "...", en una muletilla o en un conector como "and"/"the"/"my"; ver [turn_taking.py](../apps/api/app/services/turn_taking.py)), el servidor espera hasta `TURN_HOLD_S` (1.5 s desde el fin de la voz) antes de responder. Si el aprendiz sigue hablando, Aria responde una sola vez a todas las partes. El tiempo de espera queda en `TurnMetrics.hold_ms`.
- **Avatar.** Una imagen por pose en [public/avatar/](../apps/web/public/avatar/) (PNG 512×512 transparentes). La pose se deriva del estado de la llamada ([avatarPose.ts](../apps/web/src/avatar/avatarPose.ts)):
  - `listen_idle` mientras el aprendiz habla, y `listen_nod` en sus pausas de más de 400 ms.
  - `thinking` desde que termina su turno.
  - `talk_<emoción>` cuando **empieza a sonar** cada oración; entre dos oraciones de la misma respuesta se mantiene la última.
  - `listen_idle` al terminar el audio o al interrumpir.

  Dentro del círculo de la llamada (`framed`), Aria se ve 20 % más grande y un poco más abajo, así que el borde del círculo corta su cuerpo y no queda un hueco blanco debajo. La máscara solo recorta la mitad de abajo: los signos junto a su cabeza ("?", "!") pueden salirse del círculo. En `/avatar-debug` se ven las dos versiones.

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
- **Origen y red** (v2). En `session.start`, el navegador dice desde dónde abrió la app (`origin`: `pc` para localhost, `lan` para una IP local, `tailnet` para el nombre `*.ts.net` de Tailscale). Durante la llamada, el servidor manda un `ping` cada `PING_INTERVAL_S` (5 s) y el navegador contesta `pong`. La mediana del ida y vuelta queda en `Session.rtt_ms`. `/metrics` agrupa la latencia por origen y se puede filtrar por modo (`?mode=free|roleplay`); cada llamada dice su modo, su tema o escena y, en un roleplay, su nivel, igual que la tabla de fluidez del perfil. Los puntajes de habilidades no se separan por modo. La del navegador incluye la red y la del servidor no, así que la diferencia entre las dos es el costo de llamar desde el celular. El RTT distingue al celular en casa del celular fuera.
- **Llamadas que sobreviven a un corte** (v2, [voiceCall.ts](../apps/web/src/call/voiceCall.ts)). Una llamada dura más que su WebSocket:
  - *Segundo plano.* En el celular (`pointer: coarse`), al ocultar la app o bloquear la pantalla, el cliente manda `session.pause` con la última oración que sonó (como en el barge-in), cierra el socket y apaga el micrófono. Al volver aparece **Continue call**. En la computadora, una pestaña oculta sigue en la llamada.
  - *Red caída.* Si el socket se cierra solo, el cliente muestra "Reconnecting…" y reintenta a 1, 2, 4, 8, 8 y 8 s ([reconnect.ts](../apps/web/src/call/reconnect.ts)). Reintenta antes si el navegador avisa que volvió la red. Si no lo logra, la llamada queda en pausa.
  - *Reanudar.* El socket nuevo se abre con `?resume=<session_id>`. El servidor ([ws/session.py](../apps/api/app/ws/session.py)) acepta si la llamada terminó hace menos de `RESUME_WINDOW_S` (30 min), recarga los turnos de la base y el resumen acumulado (`Session.history_summary`), y continúa con los mismos ids de turno. Si el último turno guardado es del aprendiz, Aria le responde. Si no, recibe una nota de un solo uso para darle la bienvenida y retomar. Si el socket viejo sigue abierto (una conexión móvil medio muerta), el nuevo lo cierra (código 4000) y espera a que guarde lo suyo. Las respuestas analizadas se cuentan en `Session.answers`, así que el resumen final incluye las de antes del corte.
  - *Colgar en pausa.* El cliente reanuda con `reply: false` y manda `session.end` de inmediato, solo para recibir el resumen.
- **Pantalla encendida.** Durante la llamada se pide un *Screen Wake Lock* donde el navegador lo soporta, y se vuelve a pedir al regresar a la app.
- **Audio en iOS.** El `AudioContext` se crea y se desbloquea (con una muestra de silencio) en el toque de *Start call* o *Continue call*. El micrófono usa `echoCancellation`, `noiseSuppression` y `autoGainControl`. En el iPhone basta para que Aria no se escuche a sí misma por la bocina.
- **Permiso del micrófono** ([micStream.ts](../apps/web/src/audio/micStream.ts)). iOS muestra su aviso de permiso encima de lo que esté sonando, y lo vuelve a mostrar cada vez que la página pide el micrófono después de haberlo soltado. Por eso:
  - El micrófono se pide en el mismo toque de *Start call*, antes de abrir el socket: Aria saluda cuando el aviso ya se cerró.
  - Se usa un solo stream en toda la llamada. El VAD lo recibe hecho (`getStream`), y *Mute* deshabilita la pista en vez de detenerla, así que no se vuelve a pedir.
  - Las reconexiones por red conservan el micrófono. La pausa en segundo plano y el colgar lo sueltan (desaparece el indicador de "micrófono en uso"). *Continue call* lo pide otra vez en su toque.
  - Si se niega el permiso, la llamada sigue por texto y aparece "The microphone is not available…".
- **Interfaz en el celular** (v2). Debajo de 768 px (`md`), la pantalla de llamada cambia:
  - Aria ocupa el centro.
  - *Mute*, *Type* y *Hang up* van abajo, en botones de 56 px.
  - La transcripción es una hoja deslizable ([BottomSheet.tsx](../apps/web/src/call/BottomSheet.tsx)). Cerrada muestra la última frase y cuántas correcciones nuevas llegaron. Se abre con un toque o arrastrando hacia arriba, y se cierra arrastrando hacia abajo o con Escape. Lo que decide entre toque, arrastre y "flick" está en funciones puras ([sheet.ts](../apps/web/src/call/sheet.ts)) con tests. Mientras está cerrada, su contenido es `inert`.
  - El campo de texto aparece con *Type*. El foco se pide dentro del toque, porque si no iOS no abre el teclado. El campo usa 16 px para que iOS no haga zoom.

  Entre llamadas, una barra de pestañas abajo reemplaza los enlaces del encabezado. En `/metrics` y `/profile`, cada fila de tabla se vuelve un bloque con sus valores, así que nada se sale de la pantalla. En el perfil, las habilidades se agrupan en *Practicing*, *In progress* y *Strong*, y las dos últimas se pliegan. Todo control mide al menos 44×44 px: `.btn` lo trae de base. En la computadora, la llamada se ve como antes.
- **Modos de llamada** (v2). `session.start` lleva `mode`: `free` (plática libre, con `topic` opcional) o `roleplay` (con `scenario_id`). `Session` guarda el modo y el escenario, así que una llamada reanudada sigue en el mismo. El prompt de Aria tiene una base común ([tutor.md](../apps/api/app/prompts/tutor.md): personalidad, forma de hablar, *recasting*, etiquetas de emoción, notas entre corchetes, perfil y resumen) y una parte por modo en [prompts/modes/](../apps/api/app/prompts/modes/). El análisis y el perfil corren igual en todos los modos.
- **Roleplay** ([roleplay.py](../apps/api/app/services/roleplay.py)). Cada escenario es un YAML en [app/scenarios/](../apps/api/app/scenarios/): papel de Aria y del aprendiz, lugar, primera línea, objetivos (en español para la pantalla, en inglés para los modelos, con 1 o 2 frases útiles traducidas) y complicaciones posibles (`twists`). `GET /api/scenarios` da a la app lo que muestra; lo que se le dice a Aria se queda en el servidor.
  - *Niveles* (v2, fase 3c). Toda escena se juega en A2, B1, B2 o C1, que el aprendiz elige con un control deslizante en la tarjeta de la escena (la app recuerda el último; la primera vez, B1). Cada objetivo del YAML dice desde qué nivel aparece (`from:`, A2 si no lo trae), así que cada nivel suma uno: 3 objetivos en A2, 4 en B1 (los de antes), 5 en B2 y 6 en C1; los de B2 y C1 piden explicar, negociar o convencer. `Scenario.at(level)` da la escena con los objetivos de ese nivel, y de ahí en adelante todo (seguimiento, complicación a la mitad, cierre, pistas, resumen) trabaja con esa vista. [levels.yaml](../apps/api/app/levels.yaml) dice, por nivel, cómo habla Aria y cuánto se resiste (va en `modes/roleplay.md`), cómo se describe al aprendiz en `tutor.md`, la velocidad de su voz relativa a `TTS_SPEED` (0.9 en A2) y a los cuántos segundos aparece la pista sola (6, 8, 10 y 15 s; antes era `ROLEPLAY_HINT_AFTER_S`). `session.start` lleva `level`, `Session.level` lo guarda (una llamada reanudada sigue en el mismo) y `GET /api/scenarios` da `{levels, scenarios}`. Las llamadas de roleplay de antes de los niveles cuentan como B1. La plática libre sigue para un aprendiz intermedio (B1).
  - *Primera línea.* Aria la dice tal cual está en el YAML, sin llamar al LLM, así que la escena empieza sin espera.
  - *Objetivos.* Después de cada respuesta del aprendiz, una llamada barata ([goals.md](../apps/api/app/prompts/goals.md), propósito `goals`, mismo modelo que el analizador) decide qué objetivos pendientes cumplió. Corre en paralelo con la respuesta de Aria, así que no suma latencia; la respuesta usa el estado anterior. Solo cuenta lo que el aprendiz hizo él mismo, en inglés; ante la duda, no se marca. El progreso se guarda en `Session.goals_met` y la app lo recibe como `goals.update`. El prompt de Aria lista cada objetivo como *done* o *pending*, para que dé oportunidades sin hacerlos por el aprendiz.
  - *Complicación y cierre.* Al cumplirse la mitad de los objetivos, redondeando hacia abajo (1 de 3, 2 de 4, 2 de 5, 3 de 6), la siguiente respuesta de Aria lleva una nota de un solo uso con un `twist` al azar (`Session.twist_used`). Al cumplirse todos, la nota le pide cerrar la escena como lo haría su personaje, y la app muestra *Scene complete*. Esa respuesta, y las que sigan, llegan con `tutor.turn_end.closing`. Cuando termina de sonar la despedida y pasan `ROLEPLAY_END_AFTER_S` (2 s) sin que el aprendiz hable, la app cuelga sola y muestra el resumen; mientras, el estado dice *Ending the call…*. Si el aprendiz se despide también, Aria le contesta y la cuenta empieza de nuevo.
  - *Pistas.* El botón *Hint* muestra una frase útil del siguiente objetivo pendiente con su traducción; cada toque, la siguiente. Si después de que Aria termina de hablar pasan `ROLEPLAY_HINT_AFTER_S` (8 s) en silencio, aparece una sola. La pista se quita con la siguiente respuesta de Aria.
  - *Resumen.* Además de lo de siempre, trae los objetivos cumplidos y pendientes, y las frases útiles que el aprendiz no dijo (comparadas palabra por palabra, sin mayúsculas ni puntuación).
  - *Evaluación* ([eval_roleplay.py](../apps/api/scripts/eval_roleplay.py)). Tres guiones por escena en [roleplay_scripts.yaml](../apps/api/eval/roleplay_scripts.yaml), para A2, B1 y C1; los de C1 se juegan también en B2, donde la línea del objetivo de C1 no debe marcar nada. Cada línea del aprendiz dice qué objetivos cumple, y algunas son trampas que no cumplen ninguno. El script juega cada guion como una llamada real, sin voz: el seguimiento corre en paralelo con la respuesta y las notas de complicación y cierre llegan en el mismo turno que en la app. Un objetivo cuenta como bien solo si se marcó en la línea esperada; marcarlo antes es un falso positivo. Luego un juez (propósito `eval_judge`, temperatura 0, [roleplay_judge.md](../apps/api/eval/roleplay_judge.md)) lee la conversación y revisa siete criterios: no sale del papel, no da lecciones de gramática, habla como su personaje, deja que el aprendiz cumpla los objetivos, habla para el nivel elegido, mete la complicación y cierra la escena. Cuenta también las palabras por oración de Aria en cada nivel y las etiquetas de emoción sin cara. No hay que correrla mientras Docker atiende una llamada: las dos escriben en `data/tutor.db` y SQLite compartido entre Windows y el contenedor puede fallar con *disk I/O error*. `--repeat N` repite el juego; las conversaciones se guardan en `data/eval/`, fuera de git.
- **Costo y presupuesto.** Cada llamada queda registrada (`LLMCall`: proveedor, modelo, tokens, latencia, costo estimado con [pricing.toml](../apps/api/app/pricing.toml)). Si una respuesta se corta, los tokens se estiman, porque también se cobran. Las llamadas de pago se detienen al llegar a `LLM_BUDGET_USD - LLM_BUDGET_MARGIN_USD`; el gasto actual está en `GET /api/budget`.

En Docker, los dos servicios tienen `restart: unless-stopped`, así que vuelven solos si Docker o la PC se reinician. `web` (nginx) sirve el frontend y redirige `/api` y `/ws` al servicio `api`, así que el navegador habla siempre con un solo origen. En desarrollo hace lo mismo el proxy de Vite.

La imagen de `web` guarda copias `.gz` de los archivos estáticos y nginx las sirve con `gzip_static`. El wasm del VAD baja de 14.8 MB a 3.8 MB, y todo el VAD de 17 MB a 5.7 MB. El service worker no precachea el VAD, para que instalar la app siga siendo ligero. Lo guarda la primera vez que una llamada lo pide (`CacheFirst`), en una caché cuyo nombre sale del hash de los archivos (`vad-<hash>`). Una versión nueva del VAD usa una caché nueva, y la app borra las viejas al cargar.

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
