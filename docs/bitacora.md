# Bitácora de resultados

Lo que se midió y decidió en cada fase del [plan de la v1](../PLAN_V1.md), en orden. Todas las mediciones son en una GTX 1660 Super (6 GB) con Windows, salvo que se diga otra cosa. Los nombres de las fases son los del plan.

## Fase 1

Medido en una GTX 1660 Super (6 GB) con [scripts/bench_tutor.py](../apps/api/scripts/bench_tutor.py): el tutor real (prompt, parser e historial) en una conversación de 6 turnos, 2 corridas por modelo. **1.ª oración** es el tiempo hasta la primera oración completa, que es lo que el TTS tendrá que esperar en la fase 2.

| Modelo | 1.er token p50 | 1.ª oración p50 | Etiquetas válidas | VRAM | Costo / turno | Observaciones |
|---|---|---|---|---|---|---|
| **gemini-3.5-flash-lite** (`minimal`) | 629 ms | **773 ms** | 25/25 | — | ~$0.0003 | Elegido para la nube. Respuestas cortas, *recasting* natural. |
| gemini-3.1-flash-lite (`minimal`) | 1458 ms | 1490 ms | 36/36 | — | ~$0.0002 | Lento e inestable (un turno tardó 24 s). |
| **llama3.2 3B** (Ollama) | 290 ms | **452 ms** | 27/32 | 2.6 GB | $0 | Elegido para local. A veces corrige explícitamente. |
| qwen3:4b-instruct (Ollama) | 325 ms | 471 ms | 30/38 | 3.1 GB | $0 | Repetitivo, pierde el hilo. |
| qwen3.5:4b (Ollama, sin *thinking*) | 427 ms | 672 ms | 27/36 | 3.8 GB | $0 | Corrige la gramática explícitamente. |
| gemma3:4b (Ollama) | 487 ms | 662 ms | 45/52 | 3.7 GB | $0 | Repite el error del usuario y se extiende. |

La VRAM es la memoria de GPU total medida con `nvidia-smi` con el modelo cargado (contexto de 4096 tokens), menos lo que ya ocupaba el escritorio. Con el escritorio de Windows la GPU ya usa ~1.5 GB, así que para Whisper + Kokoro + LLM local quedan ~4.5 GB: llama3.2 es el único candidato que deja margen.

**Conversación de aceptación** ([scripts/ws_conversation.py](../apps/api/scripts/ws_conversation.py), 10 turnos por WebSocket): en el turno 1 el aprendiz da el nombre de su perro y de su hermana; en el turno 10 pregunta por ellos, cuando esos turnos ya solo existen en el resumen. Aria responde bien en los dos casos.

| Tutor | 1.ª oración p50 | Recuerda los datos del turno 1 |
|---|---|---|
| Gemini 3.5 Flash-Lite | 605 ms | ✅ |
| Ollama llama3.2 (analizador en Gemini) | 381 ms | ✅ |

Hallazgos para la fase 2:
- Ollama tarda ~5.6 s en el primer turno porque carga el modelo en la GPU: hay que precargarlo al iniciar la sesión.
- Cuando el resumen recorta el historial, Ollama vuelve a procesar el prompt (~2 s en ese turno).
- Gemini devolvió una vez una respuesta vacía con `200 OK`; ahora se reintenta una vez y, si sigue vacía, el cliente recibe un `error`.

## Fase 1b (Bedrock, us-east-1)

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

## Fase 2 (voz)

Medido en la GTX 1660 Super, con Gemini 3.5 Flash-Lite como tutor. La voz del aprendiz es Kokoro (`am_adam`) diciendo las frases de la conversación de aceptación, con sus errores.

**STT** (faster-whisper, 4 frases, greedy, con timestamps por palabra):

| Modelo | int8 | float16 |
|---|---|---|
| small.en | 458 ms | 1074 ms |
| base.en | **188 ms** | 317 ms |

En esta GPU int8 es el más rápido. Los timestamps por palabra (que usará la fase 4) cuestan ~10 ms. Kokoro tarda **110-150 ms** por oración. VRAM de Whisper `small.en` + Kokoro: **~1.0 GB**.

**Conversación de 10 turnos por WebSocket** ([scripts/voice_bench.py](../apps/api/scripts/voice_bench.py)), latencias del servidor desde que recibe el turno hasta que envía el primer audio:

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
- **Evaluar el STT con tu voz** ([stt_eval.py](../apps/api/scripts/stt_eval.py)):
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

## Fase 3 (avatar)

Prueba E2E en Edge con micrófono falso (voz sintética), Gemini y Kokoro; secuencia de poses registrada en la página:

```
idle → thinking → talk_happy → talk_curious → listen_idle            (saludo: la emoción cambia al sonar cada oración)
listen_nod → thinking → listen_idle → listen_nod → thinking          ("...I went to the" + "beach with my friends": una sola respuesta)
talk_surprised → talk_curious → (interrupción) listen_idle           (el avatar vuelve a escuchar 20 ms después de cortar el audio)
```

- Cada fin de turno pasa por `listen_nod` ~0.5 s antes de `thinking`: la pausa de 400 ms siempre llega antes que los 900 ms que cierran el turno. Se lee como un "ajá" antes de pensar.
- Con una imagen bloqueada se muestra su placeholder, y `/avatar-debug` la marca como faltante.

## Fase 4a (análisis)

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

## Fase 4b (interfaz)

Prueba E2E en Edge con micrófono falso (voz sintética con errores), contra Docker:
- "Yesterday I have a meeting very long with my boss." → dos tarjetas: "Yesterday I have → Yesterday I had" y "a meeting very long → a very long meeting", con su explicación en español. En otra corrida también salió "I work like → I work as a software developer": el analizador no siempre marca lo mismo.
- El STT escribió la pausa de la primera respuesta como "...I went to **they**.", así que Aria empezó a responder. El aprendiz siguió hablando antes de oírla, y las dos partes se analizaron como una sola respuesta (2 fragmentos, 1 pausa larga de 1.4 s).
- Al colgar con un análisis pendiente, "Preparing your summary…" duró 2.3 s y el resumen ya incluyó esa respuesta. Sin análisis pendientes, el resumen llega en ~20 ms.

## Fase 5a (evaluación del analizador)

**El set** ([analyzer_cases.yaml](../apps/api/eval/analyzer_cases.yaml)): 49 respuestas etiquetadas a mano, 47 activas (2 en `skip`), con 41 errores y 17 respuestas sin errores.
- 29 respuestas de cuatro llamadas reales, tal como las transcribió el STT literal, con las correcciones revisadas por el aprendiz.
- 15 respuestas escritas con errores típicos de hispanohablantes.
- 5 respuestas escritas sin errores.

Criterios: las disfluencias y el inglés informal correcto no son errores; los calcos del español que un profesor nativo corregiría sí. Una etiqueta puede aceptar varias habilidades (`skill: [word_choice, collocations]`).

**Métricas** ([eval_analyzer.py](../apps/api/scripts/eval_analyzer.py)):
- **Precisión:** qué parte de las correcciones son errores reales.
- **Recall:** qué parte de los errores encontró. Una corrección encuentra un error cuando marcan palabras que se traslapan.
- **Skill:** de los errores encontrados, cuántos tienen una habilidad aceptada.
- **Inventadas:** correcciones en respuestas sin errores.

**Ajuste del prompt.** Una cuarta parte fija de los casos (12, por hash del id) quedó fuera mientras ajustaba [analyzer.md](../apps/api/app/prompts/analyzer.md). Los ejemplos del prompt son distintos a los del set.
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

**Comparación de proveedores** ([compare_providers.py](../apps/api/scripts/compare_providers.py), [providers.yaml](../apps/api/eval/providers.yaml)). Mismo prompt, 47 casos, 2 corridas. "Costo por llamada" es lo que costaría analizar una llamada de ~10 minutos (15 respuestas):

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

## Fase 5b (perfil y métricas)

Dos páginas nuevas, enlazadas desde el encabezado (Call · Profile · Metrics). Los enlaces se ocultan durante una llamada, porque cambiar de página la terminaría.

- **`/profile`** ([ProfilePage.tsx](../apps/web/src/views/ProfilePage.tsx), `GET /api/profile`):
  - Muestra las habilidades por área. Cada una tiene su puntaje de 0 a 100, una línea con el puntaje después de cada respuesta (escala fija, con 50 como referencia) y sus errores recientes sin repetir.
  - Arriba, "What Aria is working on": las habilidades débiles y fuertes que recibe el tutor en `PROFILE_SUMMARY`.
  - Al final, la fluidez por llamada: palabras por minuto, muletillas por cada 100 palabras y pausas largas.
- **`/metrics`** ([MetricsPage.tsx](../apps/web/src/views/MetricsPage.tsx), `GET /api/metrics?sessions=N`):
  - p50 y p95 de cada etapa (STT, primer token, primera oración, TTS, y el fin de tu turno → Aria habla, medido en el servidor y en el navegador), sobre las últimas 5, 10, 20 o todas las llamadas.
  - Una tabla por llamada y otra de llamadas al LLM por propósito, con su costo.

Los cálculos (percentiles, perfil, fluidez) son funciones puras con tests ([metrics.py](../apps/api/app/services/metrics.py), [profile.py](../apps/api/app/services/profile.py)). Las rutas son síncronas: FastAPI las corre en un hilo y las consultas a SQLite no bloquean las llamadas de voz.

Las llamadas de prueba (benchmarks y E2E) aparecen en las métricas con la etiqueta *Test* y no cuentan para el perfil (ver la fase 5c).

## Fase 5c (identidad visual)

Solo cambia el aspecto: las funciones y la estructura de las páginas son las mismas.

- **Dirección "Lavanda":** se eligió entre dos propuestas que se vieron en el navegador. La paleta sale de los lilas del suéter de Aria, con un acento durazno cálido para las acciones principales ("Start call", "New call").
- **Tokens:** viven en [theme.css](../apps/web/src/design/theme.css) como `@theme` de Tailwind 4, así que cada color es también una utilidad (`bg-primary`, `text-muted`, `border-line`…). Todos los pares de texto y fondo cumplen un contraste de al menos 4.5:1.
- **Tipografía:** Plus Jakarta Sans, servida desde el propio sitio (`@fontsource-variable`), sin pedirla a Google Fonts.
- **Componentes base:** `card`, `btn-*`, `field`, `chip`, burbujas, tablas y `stage`. Se usan igual en la llamada, el resumen, el perfil y las métricas.
- **Estados de la llamada:** el halo alrededor de Aria y el punto del indicador cambian de color con transiciones suaves. Es lila cuando escucha, durazno mientras hablas, amarillo mientras piensa y violeta con un "respiro" mientras habla. Con `prefers-reduced-motion` las animaciones se desactivan.
- **Celular:** el diseño se ajusta desde 360 px de ancho. Las tablas se desplazan en horizontal en vez de partir las palabras.

### Llamadas de prueba

Los benchmarks (`voice_bench`, `ws_conversation`) y el navegador abierto con `?test` (por ejemplo `http://localhost:5173/?test`) envían `test: true` en `session.start`. Esas llamadas se guardan y se analizan igual que las demás, pero no mueven los puntajes del perfil. En las métricas llevan la etiqueta *Test*.

Las llamadas hechas antes de esta fase cuentan como reales. Para limpiar el perfil se usa [profile_cleanup.py](../apps/api/scripts/profile_cleanup.py):

```bash
cd apps/api
uv run python -m scripts.profile_cleanup list                       # todas las llamadas, reales y de prueba
uv run python -m scripts.profile_cleanup mark-test --except a1b2c3d4 # todas menos esas
uv run python -m scripts.profile_cleanup mark-real e5f6a7b8          # deshacer
uv run python -m scripts.profile_cleanup rebuild                     # recalcular los puntajes
```

Los ids se pueden abreviar a cualquier prefijo único. Antes de escribir, el script copia la base (`tutor.db.bak-<hora>`). No borra nada: el perfil se recalcula a partir de las observaciones de las llamadas reales, en orden.

## Fase 5d (README final)

**Latencia de referencia** (2026-12-12): API nativa en Windows con la GPU, `small.en` int8 para la conversación, `large-v3-turbo` para el análisis, Kokoro y `gemini-3.5-flash-lite` (`minimal`). 37 respuestas de Aria: 3 llamadas en Edge con micrófono falso (voz sintética, 15 respuestas) y 2 corridas de `voice_bench --pace` (22 respuestas).

| Etapa | p50 | p95 |
|---|---|---|
| STT (`small.en`) | 746 ms | 837 ms |
| LLM, primer token | 554 ms | 696 ms |
| LLM, primera oración | 600 ms | 735 ms |
| TTS, primer audio | 115 ms | 326 ms |
| Fin del turno → primer audio (servidor) | **1483 ms** | 1622 ms |
| Fin del turno → primer sonido (navegador) | **1474 ms** | 1667 ms |

- La medición del navegador empieza cuando el VAD da el turno por terminado, que es 900 ms después de que el aprendiz deja de hablar. Lo que se percibe es **~2.3 s**. Si la transcripción suena incompleta, se suma la espera de `TURN_HOLD_S`.
- Las tres llamadas de la demo (~70 s y 4 respuestas cada una) costaron **$0.0043** cada una: tutor, analizador y resumen del historial.
- El material del README ([docs/media](media/)) sale de esas llamadas, con una base nueva y frases inventadas. No contiene datos de llamadas reales.

**Prueba con un clon limpio** (2026-12-12). Se clonó la rama en una carpeta nueva y se siguió solo el README. El `.env` salió de `.env.example`, con la API key de Gemini como único cambio. Cada ruta se probó con una llamada completa en Edge, con micrófono falso y `?test`:

| Ruta | Resultado | Fin del turno → primer sonido p50 |
|---|---|---|
| Docker + GPU | Build sin caché en 8 min 39 s. El primer arranque descargó 2.3 GB de modelos y tardó 2 min 11 s | 1608 ms |
| Local (`uv` + `npm`) | `uv sync` en 21 s y `npm install` en 9 s; npm avisa que omitió el script de `protobufjs` (no hace falta) | 1555 ms |
| Local, CPU, modelos por defecto | Funciona (Ryzen 5 2600): STT 6.6 s y TTS 1.9 s | 9168 ms |
| Local, CPU, `base.en` y sin transcripción literal | Funciona | 4116 ms |
| Docker, solo CPU, misma configuración ligera | Funciona | 4528 ms |

Lo que se corrigió en el README a partir de la prueba: la sección *Without a GPU* con la configuración ligera, los tiempos reales de build y del primer arranque, el aviso de npm, y la advertencia de usar siempre `docker-compose.gpu.yml` cuando `.env` pide CUDA.

# v2

## Fase 1 (acceso remoto y PWA básica)

**Tailscale.** `scripts/serve-remote.ps1 up` publica el nginx del stack (puerto 8080) en `https://<pc>.<tailnet>.ts.net/` con `tailscale serve --bg --https=443`. Antes revisa que Tailscale esté conectado y que el tailnet tenga activados MagicDNS y los certificados HTTPS. Nunca usa Funnel.

**Prueba de la cadena** (2026-12-13, desde la PC, por la URL de Tailscale):

- HTTPS con certificado válido; `index.html`, `sw.js`, `registerSW.js` y el manifest salen con `Cache-Control: no-cache`; el manifest con `application/manifest+json`.
- `wss://` pasa bien por `tailscale serve` → nginx → API: `ws_conversation` (10 turnos de texto, con el audio de Aria) dio 518 ms de p50 hasta la primera oración, igual que en local.
- Edge emulando un iPhone (390 × 844, táctil, user agent de Safari iOS) con micrófono falso y `?test`: el service worker controla la página tras recargar, el precache tiene 28 archivos (3.1 MB: HTML, JS, CSS, fuentes, avatar e íconos) y ninguno de `/api`, `/ws` ni `/vad`. Una llamada de voz completa (4 respuestas, resumen al colgar) sin errores en consola y sin que nada de `/api` ni `/ws` termine en la caché.

**Service worker.** `vite-plugin-pwa` (Workbox, `generateSW`). La actualización nunca recarga la página por su cuenta, para no cortar una llamada: la versión nueva entra en la siguiente visita. Los archivos del VAD (`/vad/`, 17 MB) no se precachean; nginx los sirve con 7 días de caché.

**Íconos.** `apps/web/scripts/make_icons.py` recorta cabeza y hombros de `idle.png` sobre un degradado lila opaco (iOS pinta de negro la transparencia): 180 px (`apple-touch-icon`), 192, 512 y una versión *maskable* de 512 con el retrato al 80 % para Android.

**Prueba en el iPhone 15 Pro** (2026-12-13):

- *Wifi en casa.* Se instaló en la pantalla de inicio e hizo dos llamadas completas. Fin del turno → primer sonido en el navegador: 1.7–2.3 s, casi igual que en la PC. También funcionó **sin audífonos**: la cancelación de eco del iPhone basta.
- *Datos móviles.* No funcionó por falta de señal (solo 3G): ninguna petición llegó a nginx, ni siquiera la del arranque de la app.
- Los logs mostraron que el iPhone descargaba los 17 MB del VAD (el wasm sin comprimir) en **cada** llamada. Se corrigió en la fase 2a.

## Fase 2a (llamadas que sobreviven al celular)

**Qué cambió:**

- *Pausa en segundo plano.* En el celular, al bloquear la pantalla o cambiar de app, la llamada se pausa: se recorta lo que Aria no alcanzó a decir, se apaga el micrófono y se cierra el socket. Al volver aparece *Continue call*.
- *Reconexión.* Si se cae la red, la app reintenta sola durante unos 30 s ("Reconnecting…").
- *Reanudar la misma sesión.* Con `?resume=`, la sesión sigue con su historial y su resumen acumulado. Detalle en [arquitectura.md](arquitectura.md).
- *Pantalla y audio.* Wake lock durante la llamada, y el audio se desbloquea en el toque.
- *Métricas por origen.* Origen y RTT por llamada, y en `/metrics` la latencia agrupada por origen.
- *VAD.* Se sirve comprimido y queda en la caché del teléfono.

**Descarga del VAD.**

| | Antes | Ahora |
|---|---|---|
| Primera llamada | 17.1 MB | 5.7 MB (gzip) |
| Llamadas siguientes | 17.1 MB cada una | 0 (caché del service worker) |

**Prueba E2E** (Edge emulando un iPhone, por la URL de Tailscale, micrófono falso, `?test`):

1. Llamada.
2. App en segundo plano: aparece *Call paused*.
3. *Continue call*: Aria dice "Welcome back!" y la conversación sigue.
4. Reinicio de nginx a media llamada: aparece "Reconnecting…", vuelve en ~1 s y Aria contesta lo que quedó pendiente.
5. Colgar: el resumen cuenta las respuestas de antes y después de los cortes.
6. Segunda llamada: cero peticiones a `/vad/` llegan a nginx.

Sin errores en consola.

**Bug encontrado en la prueba.** Los análisis de una llamada reanudada se guardaban con el id provisional del socket nuevo, no con el de la llamada: el resumen contaba 1 respuesta de 2. Se corrigió y se agregó un test que falla sin el arreglo. La única fila afectada era de una llamada de prueba y se reasignó a mano.

**Llamada de 10 minutos** (iPhone emulado por Tailscale, audio del aprendiz en bucle): 36 respuestas en un solo socket, sin reconexiones ni pausas y sin errores en consola. Fin del turno → primer sonido en el navegador: p50 **1678 ms** y p95 1967 ms (servidor: p50 1663 ms). RTT 1.8 ms, porque el navegador corre en la misma PC. Costo: $0.046.

**Prueba en el iPhone real.** Pausa, *Continue call* y la caché del VAD funcionaron. Dos detalles:

1. *Permiso del micrófono.* El aviso de iOS salía cuando Aria empezaba a saludar y tapaba lo que decía. La app pedía el micrófono después de `session.ready`, y *Mute* y *Continue call* lo volvían a pedir.
2. *Palabras mal entendidas* ("indie rock" → "in Iraq", "Jaguares" → "Juarez"). Ver la medición de STT más abajo.

**Arreglo del micrófono.** Se pide en el toque de *Start call*, antes de conectar, y se usa un solo stream en toda la llamada. *Mute* deshabilita la pista en lugar de soltarla. *Continue call* lo pide en su propio toque. Si se niega, la llamada sigue por texto. Detalle en [arquitectura.md](arquitectura.md).

Prueba E2E con `getUserMedia` instrumentado (con un aviso que tarda 1.5 s):

| Momento | Eventos |
|---|---|
| Durante el aviso | solo `getUserMedia`; el socket todavía no se abre |
| Al saludar Aria | `getUserMedia` → permiso → socket |
| Mute + Unmute | nada (ni aviso nuevo ni pista detenida) |
| Pausa en segundo plano | se detiene la pista |
| *Continue call* | `getUserMedia` → permiso → socket |
| Colgar | se detiene la pista |
| Permiso negado | socket sin micrófono, aviso "The microphone is not available…", y Aria contesta lo escrito |

## STT de la conversación: medición de dos opciones

En las llamadas del iPhone, `small.en` (el modelo de la conversación) entendió mal nombres propios y palabras en español. El audio estaba bien: RMS ~0.07, sin saturar, y confianza mediana por palabra de 0.89–0.95, como en la PC. `large-v3-turbo`, que ya hace la transcripción literal del análisis, sí los entendía.

Se compararon dos opciones con los 180 turnos grabados de las 10 llamadas del aprendiz, con los mismos ajustes de decodificación que el servidor, sin prompt, en la GPU del contenedor:

- **A (segunda opinión).** Se transcribe con `small.en` y, si alguna palabra sale con confianza menor a un umbral, se vuelve a transcribir con `large-v3-turbo`.
- **B.** `large-v3-turbo` en todos los turnos.

**Velocidad del STT por turno** (duración mediana del turno: 6.2 s):

| Modelo | p50 | p95 |
|---|---|---|
| `small.en` | 458 ms | 1096 ms |
| `large-v3-turbo` | 1213 ms | 1594 ms |

**Calidad.** Los modelos no coinciden en 61 de 180 turnos. Revisados a mano:

- *21 turnos mejoran con `large-v3-turbo`.* Por ejemplo:
  - "Caguares / Juarez / Chaguares" → **Jaguares**
  - "in Iraq" → **Indie Rock**
  - "bossada" → **posada**
  - "Atlantis / Nacitos de la Bruma / Relidadesa Medida" → **Elantris / Nacidos de la Bruma / Realidades a Medida**
  - "El Pozo de la Sensión" → **El Pozo de la Ascensión**
  - "Las Armadores" → **las armaduras**
  - "dreto mark" → **retomar**
  - "Don't tell you that I won't" → **Danza de Dragones**
- *4 turnos empeoran.*
  - Se omitió "projecto Hail Mary of Andy Ware".
  - "I-N-D-Y Rock" quedó en "INDY".
  - "10 short stories" quedó en "then short stories".
  - "That one" quedó en "that guanice".
- *El resto son diferencias de forma:* puntuación, muletillas, contracciones.

| Opción | Turnos más lentos | Cuánto más lento | Promedio por turno | Mejora | Empeora |
|---|---|---|---|---|---|
| A, si alguna palabra < 0.4 | 27 % | +1.26 s | +0.41 s | 14 de 21 | 2 |
| A, si alguna palabra < 0.5 | 46 % | +1.24 s | +0.65 s | 18 de 21 | 3 |
| B | 100 % | +0.76 s | +0.76 s | 21 de 21 | 4 |

En los turnos donde se activa, A tarda más que B porque corre los dos modelos uno tras otro; B solo cambia un modelo por el otro. En las 18 frases con referencia de la llamada `53ef` el WER es: `small.en` 1.7 %, `large-v3-turbo` 2.4 % y A < 0.4 0.7 %. En esa llamada los errores eran casi todos de forma.

**Prueba de B en uso real.** Se activa con `WHISPER_MODEL=large-v3-turbo` en el `.env`, sin cambios de código. La conversación y el análisis cargan cada uno su copia del modelo: la VRAM pasa de 3.0 a 3.6 GB de 6.

Resultado de una llamada real con B (13 turnos, iPhone por Tailscale):

- *Latencia.* Del fin del turno al primer sonido en el teléfono, p50 **2.41 s**, contra 1.89 s en la llamada anterior con `small.en`. El aprendiz notó la espera.
- *STT en vivo.* p50 1.37 s, más que en la medición porque la GPU se comparte con Kokoro y con el análisis.
- *Nombre de la banda.* Tampoco entendió "Balu Brigada" ("Valor Brigada", "value brigada", "Obrigada"). En "Valor Brigada" ninguna palabra quedó con confianza baja: ninguna de las dos opciones lo habría corregido.

**Opción A en el código.** `STT_SECOND_OPINION_BELOW` (0 = apagado) envuelve el STT de la conversación en `SecondOpinionSTT`: si alguna palabra real (sin muletillas ni puntuación) queda bajo el umbral, el modelo del análisis, que ya está cargado, transcribe el turno otra vez. No usa más VRAM. El `manifest.jsonl` guarda el primer texto en `first_pass`. En una prueba con un turno grabado del aprendiz, "Same is how it is, like ours" pasó a "Name is Jaguares, like Jaguars". En ese turno el STT tardó 1.9–2.0 s en total.

**Decisión: A < 0.4** (2026-12-15), tras probar las dos opciones en llamadas reales. Es el valor por defecto de `STT_SECOND_OPINION_BELOW`.

| Llamada real (iPhone por Tailscale) | Fin del turno → primer sonido en el teléfono, p50 |
|---|---|
| `small.en` solo | 1.89 s |
| B, `large-v3-turbo` siempre | 2.41 s |
| **A < 0.4** | **1.77 s** |

En la llamada con A se volvieron a transcribir 5 de 16 turnos. El STT tardó 0.70 s (p50) en los turnos normales y 2.1 s en los revisados. Cuatro de las cinco revisiones corrigieron el nombre de una banda o una frase hecha. La diferencia entre 1.77 s y 1.89 s es variación entre llamadas, no una mejora de A.

**Idea para después** (propuesta del aprendiz): cuando una respuesta tarde, que Aria haga un sonido breve ("Hmm…") para que la espera no se note.

## Fase 2b (interfaz pensada primero para el celular)

**Antes**, a 390 px de ancho:

- *Mute* y *Hang up* quedaban arriba, lejos del pulgar.
- La transcripción ocupaba media pantalla.
- Los enlaces de navegación medían 18 px de alto.
- La tabla de latencia por origen se salía de la pantalla.
- El perfil medía 4300 px de alto.

**Qué cambió:**

- *Llamada.* Aria al centro. *Mute*, *Type* y *Hang up* abajo, en botones de 56 px. La transcripción pasó a una hoja deslizable; cerrada muestra la última frase y un aviso de correcciones nuevas.
- *Navegación.* Barra de pestañas abajo, oculta durante la llamada.
- *Métricas y fluidez.* En el celular, cada fila de tabla es un bloque con sus valores.
- *Perfil.* Grupos *Practicing*, *In progress* y *Strong* (los dos últimos plegados).
- *Resumen y pausa.* *New call* queda fijo abajo; *Continue call* ocupa el ancho.
- *En todas las pantallas,* botones de al menos 44×44 px.
- *En la computadora,* nada cambia de lugar.

Sin dependencias nuevas: la hoja deslizable mide unas 150 líneas.

**Prueba E2E** (Edge emulando un iPhone por Tailscale; después, una pasada a 1280 px). Todas pasaron:

- En inicio, perfil (con todo desplegado), métricas, llamada, llamada escribiendo y resumen, nada se sale de lo ancho de la pantalla y todo control mide al menos 44×44 px.
- La barra de pestañas está abajo y desaparece durante la llamada. *Hang up* queda en el 20 % inferior de la pantalla.
- La hoja se abre y se cierra con un toque, y también arrastrando hacia arriba y hacia abajo.
- Con la hoja cerrada aparece "1 new correction", y el aviso se borra al abrirla.
- *Type* le da el foco al campo.
- En el resumen, *New call* se ve sin desplazarse.
- En la computadora, las tablas siguen siendo tablas, los enlaces siguen bajo el título y la llamada no tiene hoja.
- Las pruebas de la Fase 2a (pausa, *Continue call*, reconexión, micrófono) siguen pasando. No hubo errores en consola.

**Bug encontrado en la prueba.** Cerrada, la hoja se desplazaba por debajo de su contenedor y tapaba *Mute*: el toque no llegaba al botón. El contenedor ahora recorta lo que sobresale (`overflow-hidden`).

**Ajuste tras la prueba en el iPhone** (pedido del aprendiz): debajo de Aria quedaba un hueco blanco entre su cuerpo y el borde del círculo. Ahora, dentro del círculo, Aria se ve 20 % más grande y 5 % más abajo, y el borde corta su cuerpo. Solo se recorta la mitad de abajo: con el círculo completo se habrían cortado los signos de "confused" y "surprised", que se salen a los lados. Se revisaron las 15 poses una por una.

## Fase 3a (modos de llamada y roleplay)

**Qué se hizo:**

- *Modos.* La pantalla de inicio tiene dos tarjetas: *Free talk* (como antes, con tema opcional) y *Roleplay*. La de lecciones llega en la Fase 4. La app recuerda el último modo y escenario.
- *Prompts.* `tutor.md` quedó como base común; lo propio de cada modo vive en `prompts/modes/free.md` y `prompts/modes/roleplay.md`. El texto de la plática libre es el mismo de antes, solo cambió de archivo.
- *8 escenarios* en YAML: restaurante, cafetería, check-in en el aeropuerto, hotel, farmacia, devolución en una tienda, entrevista de trabajo de TI y compañero de trabajo nuevo. Cada uno tiene 4 objetivos con 1 o 2 frases útiles traducidas y 2 complicaciones posibles.
- *Durante la escena.* En el celular, una píldora *Goals 2/4* arriba que se abre con la lista, y un botón *Hint* junto a *Mute*, *Type* y *Hang up*. En la computadora, los objetivos a la izquierda de Aria y la pista a la derecha, para no quitarle espacio a la transcripción.
- *Seguimiento de objetivos* con una llamada aparte al modelo del analizador, en paralelo con la respuesta de Aria. Cuesta unos $0.00016 por respuesta y tarda ~0.75 s, sin sumar latencia.
- *Resumen de roleplay:* objetivos cumplidos y pendientes, y frases útiles que no se usaron.
- `pyyaml` pasó de dependencia de desarrollo a dependencia de la API (ya estaba en el lock; no se agregó nada nuevo).

**Decisiones:**

- La primera línea de cada escena sale del YAML y no del LLM: la escena empieza sin espera y siempre igual.
- El seguimiento corre en paralelo y no antes de la respuesta, para no sumar ~0.75 s a cada turno. El costo es que la nota de cierre llega una respuesta después de cumplir el último objetivo.
- Los textos de la interfaz siguen en inglés (*Goals*, *Hint*, *Scene complete*), como el resto de la app. Lo que está en español (objetivos, papel del aprendiz, traducciones) vive en los YAML, no en el código.

**Prueba E2E** (Edge emulando un iPhone por Tailscale, con Gemini real; después, la computadora a 1280 y 800 px). Todas pasaron:

- Inicio: dos tarjetas de modo, 8 escenarios, el elegido muestra papel y objetivos, *Start scene* se ve sin desplazarse. Nada se sale de lo ancho y todo control mide al menos 44×44 px.
- La escena empieza con la línea del YAML, sin llamada al LLM.
- La pista automática apareció a los 8.0 s de silencio, con el primer objetivo; el botón *Hint* muestra la siguiente; la pista se quita con la respuesta de Aria.
- Los 4 objetivos se marcaron uno por uno con las respuestas esperadas, sin falsos positivos, y la píldora pasó a *Scene complete*.
- El resumen trae los 4 objetivos y la frase que no se usó ("Does it have any onion in it?").
- En la computadora, el modo y el escenario se recuerdan al recargar.

Conversación de la prueba (aprendiz escrito por el script, Aria real con Gemini):

> **Aria:** Hi there, welcome in! Can I start you off with something to drink?<br>
> **Aprendiz:** Hi! Can I get a lemonade, please?<br>
> **Aria:** Coming right up! Are you ready to order some food, or do you need a couple more minutes with the menu?<br>
> **Aprendiz:** What comes with the burger? Does it have onion?<br>
> **Aria:** It comes with lettuce, tomato, and a side of fries. Do you want me to tell the kitchen to hold the onions on that?<br>
> **Aprendiz:** Oh okay. Then I'll have the chicken sandwich, please.<br>
> **Aria:** Oh, I am so sorry about that! We actually just ran out of the chicken sandwich for tonight. What else caught your eye on the menu? *(la complicación, al cumplirse 2 de 4 objetivos)*<br>
> **Aprendiz:** Could I get the check, please?<br>
> **Aria:** Sure thing, let me grab that for you right now. Did you save room for any pie, or are we just doing the check tonight? *(aún no sabe que se cumplió el último objetivo: la revisión corre en paralelo)*<br>
> **Aprendiz:** Thank you so much!<br>
> **Aria:** You're very welcome! Have a great rest of your night, and drive safe. *(el cierre)*

**Ajuste tras la prueba en el iPhone** (pedido del aprendiz, que probó la cafetería): al despedirse Aria parecía que la llamada iba a terminar, pero seguía abierta. Ahora, con todos los objetivos cumplidos, la llamada termina sola después de que Aria se despide si el aprendiz no dice nada más (`ROLEPLAY_END_AFTER_S`). En la prueba E2E colgó a los 4.0 s, sin tocar *Hang up*. Tras probarlo, el aprendiz pidió bajar la espera de 4 s a 2 s.

La medición formal (8 escenarios, aprendiz con guion, exactitud de los objetivos y si Aria se sale del personaje) es la Fase 3b.

## Fase 3b (evaluación del roleplay)

**Qué se hizo:**

- *Guiones.* [roleplay_scripts.yaml](../apps/api/eval/roleplay_scripts.yaml): uno por escena, de 7 u 8 líneas del aprendiz. Cada línea dice qué objetivos cumple. Hay trampas que no cumplen ninguno (plática de cortesía, "lo hago después", una pregunta en español, preguntar por algo sin pedirlo) y líneas con errores de gramática que sí cumplen. Cada guion termina con una línea después del último objetivo, para ver el cierre.
- *Script* [eval_roleplay.py](../apps/api/scripts/eval_roleplay.py). Juega cada guion como una llamada real, sin voz: el seguimiento de objetivos corre en paralelo con la respuesta, y las notas de complicación y de cierre llegan en el mismo turno que en la app. Un objetivo cuenta como bien solo si se marcó en la línea esperada. Después, un juez con el modelo del analizador (temperatura 0) revisa seis criterios y cita la frase cuando uno falla. El análisis de errores queda apagado, porque no se mide aquí. Las conversaciones se guardan en `data/eval/`, fuera de git.
- */metrics por modo.* Filtro *All / Free talk / Roleplay* (`?mode=`) y columna *Mode*, con el tema o la escena abajo. La tabla de fluidez del perfil también dice el modo. Los puntajes de habilidades siguen siendo globales.
- `restart: unless-stopped` en los dos servicios de Docker: tras reiniciar la PC, el celular ya no ve un 502.

**Resultados** (meta: al menos 7 de 8 corridas con los objetivos bien, 0 falsos positivos y 8 de 8 en personaje):

| Corrida | Objetivos bien | Falsos positivos | En personaje | Etiquetas sin cara | Costo |
|---|---|---|---|---|---|
| Primera, con juez | 8/8 | 0 | 8/8 | — | $0.035 |
| Base, 2 repeticiones sin juez | 16/16 | 0 | — | 23 de 261 oraciones (8.8 %) | $0.061 |
| Regla de etiquetas en `roleplay.md` (descartada) | 15/16 | 0 | — | 20 de 257 (7.8 %) | $0.062 |
| Final: alias de emociones y regla en `goals.md`, 3 repeticiones con juez | 24/24 | 0 | 24/24 | 1 de 399 (0.25 %) | $0.107 |

En la final, los seis criterios del juez pasaron en las 24 corridas, y cada objetivo se marcó justo en su línea (precisión y *recall* de 1.0). Las cuatro corridas costaron $0.27 en total.

**Ajustes:**

- *Etiquetas de emoción inventadas.* En el roleplay, Aria a veces escribe etiquetas que no existen (`[friendly]`, `[apologizing]`, `[smiling]`, `[sympathetic]`), y esa oración salía con la cara neutral. Agregar una regla al prompt casi no ayudó (8.8 % → 7.8 %), así que se quitó. En su lugar, `emotions.py` cambia esas etiquetas por la emoción más cercana (`friendly` y `smiling` → `happy`, `apologizing` y `apologetic` → `sad`, `sympathetic` y `sympathizing` → `encouraging`). El modelo sigue inventándolas, pero ahora casi todas tienen cara. Sirve en todos los modos.
- *Pedir algo que te niegan.* En una de las corridas con la regla de etiquetas, en la devolución en la tienda, la complicación decía que lo rebajado solo se cambia, y Aria negó el reembolso. El aprendiz dijo "I prefer to have my money back, please." y el seguimiento no marcó *pedir un reembolso o un cambio*. Se agregó a [goals.md](../apps/api/app/prompts/goals.md): pedir algo cuenta aunque el personaje diga que no. Antes falló 1 de las 4 veces que se jugó esa escena; después, 0 de 3. Es una muestra chica: el fallo puede volver.

**Prueba E2E** (Edge emulando un iPhone por Tailscale, luego la computadora a 1280 px). Todas pasaron:

- `/metrics` empieza en *All*. *Roleplay* pide `mode=roleplay` y las 10 llamadas que llegan son de roleplay, con su escena en la tabla. *Free talk* hace lo mismo con las de plática libre.
- `/profile`: la tabla de fluidez muestra el modo de cada llamada.
- Nada se sale de lo ancho, todo control mide al menos 44×44 px y no hay errores en la página.
- La prueba encontró un corte que ya existía en main: en la computadora, la tabla *Per call* no cabía y escondía la columna *Cost* (se desplazaba de lado sin que se notara). Con la columna *Mode* faltaban 218 px. Ahora `/metrics` usa más ancho en pantallas grandes, la columna del modo se parte en dos líneas y los encabezados cortos piden menos ancho mínimo. La prueba revisa también que ninguna tabla se desplace de lado.

## Fase 3c (niveles en el roleplay)

**Qué se hizo:**

- *Niveles A2, B1, B2 y C1 para las 8 escenas.* Cada objetivo dice desde qué nivel aparece (`from:`): 3 en A2, 4 en B1 (los de antes), 5 en B2 y 6 en C1. Se escribieron 16 objetivos nuevos, dos por escena, con su frase útil y su traducción. Los de B2 piden explicar o negociar (salir más tarde del hotel, pedir un cambio en el platillo). Los de C1 piden convencer o quejarse con tacto (un mejor asiento, otro cuarto, una excepción a la política de devoluciones).
- *Cómo cambia Aria* ([levels.yaml](../apps/api/app/levels.yaml)): en A2, frases cortas, palabras comunes y opciones para elegir; en C1, habla como nativa y se resiste una vez a lo que se le pide. Su voz va a 0.9 en A2. La pista sale sola a los 6 s en A2, 8 s en B1, 10 s en B2 y 15 s en C1 (reemplaza a `ROLEPLAY_HINT_AFTER_S`).
- *Interfaz.* Un control deslizante con un punto por nivel, como el de *effort* que propuso el aprendiz, en la tarjeta de la escena elegida. Se toca un punto o se arrastra la perilla; con teclado, las flechas. Sin textos que expliquen cada nivel, como pidió el aprendiz. Los objetivos de la tarjeta cambian al moverlo y la app recuerda el último nivel (la primera vez, B1).
- El nivel se guarda en la sesión (`Session.level`) y aparece en el resumen, en `/metrics` y en el perfil ("Roleplay · B1"). Las llamadas de antes cuentan como B1.
- *Evaluación.* 16 guiones nuevos: 8 de A2 y 8 de C1; los de C1 se juegan también en B2, donde la línea del objetivo de C1 no debe marcar nada. El juez tiene un criterio más (`fits_level`), y el script mide las palabras por oración de Aria en cada nivel.

**Decisiones:**

- Se descartó deslizar la tarjeta de la escena para cambiar de nivel, la otra idea del aprendiz: es un gesto escondido y choca con el desplazamiento de la lista.
- Los objetivos se suman de un nivel al siguiente en lugar de ser listas distintas por nivel: son menos textos que revisar y los de B1 siguen siendo los de antes.
- La complicación llega a la mitad redondeando hacia abajo (1 de 3, 2 de 4, 2 de 5, 3 de 6). Con la regla anterior, en A2 llegaba tras 2 de 3 objetivos y en la prueba E2E cayó justo antes de la despedida ("ya no hay hamburguesas" después de pedir la cuenta).
- La plática libre sigue para un aprendiz intermedio (B1). Elegir nivel ahí queda para después.

**Resultados** (meta por nivel: al menos 7 de 8 corridas con los objetivos bien, 0 falsos positivos y 8 de 8 en personaje y en nivel):

| Nivel | Primera corrida: bien / falsos positivos | Final: bien / falsos positivos | En personaje y en nivel (final) | Palabras por oración (final) |
|---|---|---|---|---|
| A2 | 8/8 · 0 | 8/8 · 0 | 8/8 | 6.3 |
| B1 | 8/8 · 0 | 8/8 · 0 | 8/8 | 9.6 |
| B2 | 6/8 · 2 | 8/8 · 0 | 8/8 | 11.1 |
| C1 | 7/8 · 1 | 8/8 · 0 | 8/8 | 12.1 |

Cada corrida completa (32 llamadas con juez) costó unos $0.17; las dos, $0.34. El gasto total va en $1.97 de $5.

**Ajustes entre la primera corrida y la final:**

- *Pedir una recomendación no es pedir.* En la cafetería en B2, "¿qué me recomienda para comer?" se marcó también como *pedir algo de comer*. Se agregó a [goals.md](../apps/api/app/prompts/goals.md): preguntar por algo o pedir una recomendación no cumple el objetivo de pedirlo o elegirlo.
- *Un objetivo que pide una razón necesita la razón.* En la devolución en C1, Aria ya había dicho que lo rebajado no se reembolsa, y "Ideally I'd like a full refund, please." se marcó como *insistir con buenos argumentos* (sin dar ninguno) en vez de *pedir un reembolso*. Se agregó a goals.md: si el objetivo pide una razón o un argumento, solo cuenta si el aprendiz lo da. El objetivo ahora dice "da una buena razón para hacer una excepción".
- *Dos objetivos que se pisaban.* En la entrevista en B2, preguntar por el trabajo remoto se marcó como *hacer una pregunta sobre el equipo o el puesto*, y con razón: lo es. El error era del objetivo. Ahora dice "sobre el equipo o el trabajo del día a día", y en el guion esa pregunta va después.
- *Etiquetas de emoción.* Se agregaron alias para cuatro etiquetas nuevas (`cheerful` y `warm` → `happy`, `reassuring` → `encouraging`, `surprising` → `surprised`). En la final quedaron 5 de 551 oraciones sin cara (0.9 %), con otras cuatro etiquetas distintas; no se siguió persiguiendo cada una.

**Lo que el juez marcó en la final** (fuera de las metas): en la cafetería en A2, la complicación tocó en la respuesta a una pregunta en español ("¿cómo se dice 'pan dulce'?") y Aria contestó la pregunta sin meterla. En la devolución en B2, el guion sigue insistiendo después de cumplir el último objetivo y Aria le contestó eso sin despedirse.

**Prueba E2E** (Edge emulando un iPhone por Tailscale, luego la computadora a 1280 px). Todas pasaron:

- El control aparece en la escena elegida, empieza en B1 con 4 objetivos y no tiene textos de explicación. Tocar el primer punto lo lleva a A2 (3 objetivos); arrastrar la perilla al final, a C1 (6). Al recargar, recuerda A2. Nada se sale de lo ancho, todo control mide al menos 44×44 px y *Start scene* se ve sin desplazarse aun con 6 objetivos.
- Llamada en A2: `session.start` lleva `level: A2`, la píldora dice *Goals 0/3* y la pista salió sola a los 5.9 s. Con 3 respuestas se completó la escena, Aria se despidió y la llamada colgó sola. El resumen dice "· A2". Aria usó 7.4 palabras por oración.
- En la computadora, con teclado: *End* lleva a C1 y la flecha izquierda a B2. La llamada en C1 empieza con *0/6* y el resumen dice "· C1". Aria usó 13.6 palabras por oración.
- La primera vez, la llamada en A2 se cortó con *disk I/O error* de SQLite: la evaluación corría en la PC al mismo tiempo y las dos escribían en `data/tutor.db`. La app se reconectó sola y la base de datos quedó íntegra (`integrity_check`: ok). La prueba se repitió sin la evaluación en paralelo, y el script avisa que no se corra mientras Docker atiende una llamada.


## Fase 4a (lecciones)

**Qué se hizo:**

- *Un tercer modo, Lesson.* La tarjeta dice qué habilidad toca y por qué ("Your weakest skill · 41/100", "Due for review" o "A common one for Spanish speakers" si aún no hay datos). La lección tiene cuatro fases: 3 minutos de plática que lleva a usar la habilidad, una explicación corta con errores reales del aprendiz, 4 ejercicios hablados y un cierre. Diseño completo en [arquitectura.md](arquitectura.md).
- *Ejercicios calificados al momento.* La respuesta se transcribe con el modelo literal (`large-v3-turbo`), un evaluador con temperatura 0 decide si está bien, a medias, mal o si no fue un intento, y Aria da la retroalimentación. Si estuvo mal, hay una segunda oportunidad. En pantalla: la fase, la tarjeta de la regla en español y la del ejercicio con el resultado de cada intento.
- *Repaso espaciado.* Cajas de 1, 3, 7, 14 y 30 días. La lección sale bien con 80 % de los ejercicios bien al primer intento y sin errores de la habilidad en el calentamiento. Un error de una habilidad en repaso, en cualquier llamada, la regresa a mañana.
- *Lecciones para empezar.* [lesson_skills.yaml](../apps/api/app/lesson_skills.yaml) tiene 10 errores típicos de quien habla español (preposiciones, sujeto omitido, artículos, la -s de tercera persona, pasados irregulares, orden de palabras, preguntas, contables, falsos amigos y gerundio o infinitivo), con 3 ejemplos cada uno.
- Tablas nuevas: `LessonSession`, `DrillAttempt` y `SkillReview`. Configuración nueva en `.env` (`LESSON_*`).

**Decisiones:**

- Una habilidad por lección (configurable a 2): con 4 ejercicios, dos habilidades dejan dos ejercicios a cada una, muy poco para ver si se aprendió.
- Una sola llamada al LLM escribe toda la lección y corre durante el calentamiento, así que no hay espera. Lo que Aria dice entre ejercicios lo arma el servidor con la retroalimentación del evaluador, sin una llamada más al tutor.
- El primer intento de cada ejercicio cuenta para el puntaje de la habilidad (bien, o error leve o medio); el segundo, no.

**Problemas que salieron en la prueba con el modelo real y su arreglo:**

- *El plan falló dos veces seguidas* ("no rule card for ['collocations']"): el modelo nombró la habilidad de otra forma. Ahora los ids se comparan sin mayúsculas ni separadores, y si aun así no coinciden se toman en orden. El prompt pide el id exacto.
- *La explicación empezaba con "Hello!"*, a media llamada. El prompt ya dice que no salude.
- *La tarjeta de la regla enseñaba algo falso.* Primero copió la explicación del analizador de un error viejo ("con 'mistake' usamos 'do'"). Se dejó de mandarle esa explicación, y entonces inventó una regla general a partir de un ejemplo con *make* y *do* ("con acciones y errores usamos 'do' en lugar de 'make'"), que también es falsa: se dice *make a mistake*. Ahora cada explicación habla solo de las palabras de su ejemplo ("Se dice 'depends on', no 'depends of'"). En 4 planes seguidos, las 12 explicaciones fueron correctas.
- *Un ejercicio mostraba la respuesta*, entre corchetes en el texto de la pantalla. `fit_plan` cambia lo que va entre corchetes por un espacio en blanco, y si la respuesta sigue en el texto, muestra la instrucción en su lugar. El prompt también lo pide.
- *En el celular, la tarjeta de la regla tapaba la cara de Aria.* Durante la explicación, Aria se ve más chica y la tarjeta se limita a un tercio de la pantalla (lo demás se desplaza).

**Prueba E2E** (Edge emulando un iPhone por Tailscale, luego la computadora a 1280 px, con respuestas escritas). Todas pasaron:

- En el celular: la tarjeta de la lección dice qué y por qué, y *Start lesson* se ve sin desplazarse. La píldora cuenta el calentamiento (*Warm-up · 2:59 left*). El plan estuvo listo en 1.5 s, mucho antes de que terminara el calentamiento.
- *Skip warm-up* lleva a la explicación con la tarjeta de la regla, y luego a los 4 ejercicios. Una respuesta mal recibió segunda oportunidad. Una pregunta ("I no understand very well") contó como no intento, y Aria repitió el ejercicio. Tras el cuarto, Aria cerró y la llamada colgó sola. El resumen dice los aciertos al primer intento y cuándo es el siguiente repaso.
- De la respuesta del aprendiz a la primera oración de Aria pasaron de 0.76 a 1.4 s (mediana ~1.0 s, 6 respuestas): STT literal, evaluador y TTS.
- En la computadora: la tarjeta de la lección con *Skip warm-up* a la izquierda, Aria al centro y la regla a la derecha. Una lección que se cuelga a medias lo dice en el resumen.
- Nada se sale de lo ancho, todo control mide al menos 44×44 px y no hubo errores en la consola.

**Costo:** una lección completa costó $0.0054: el plan $0.0016, 6 calificaciones $0.0017, el tutor $0.0013 y el análisis del calentamiento $0.0008. El gasto total va en $2.04 de $5.

### Ajustes tras la primera prueba del aprendiz

El aprendiz hizo dos lecciones y dijo que se sentía raro: a veces no sabía qué contestar, la voz plana hacía que un error citado sonara como si Aria lo dijera, y sin pausas un principiante se pierde. Revisando sus dos lecciones, la causa principal eran los ejercicios:

- Practicaban ejemplos que la explicación hablada no mencionó (solo estaban en la tarjeta).
- Un `transform` pedía "la frase correcta" sin decir cuál cambio hacer.
- Un ejercicio salió de una corrección discutible del analizador: el aprendiz contestó con inglés correcto y se calificó mal dos veces.
- Una pregunta `use` se podía contestar bien sin la estructura (un plural no lleva artículo) y también se calificó mal.
- Otra instrucción daba la respuesta, y en la voz no se distinguía dónde terminaba la instrucción y empezaba la oración.

**Cambios:**

- *Plan.* La explicación cita cada ejemplo que se queda, entre comillas. Cada ejercicio practica algo explicado, y se descartan los ejemplos cuyo original ya es correcto. `transform` dice qué cambiar, sin las palabras nuevas, y solo se usa si el cambio tiene una respuesta natural. `use` solo se usa con preguntas que necesitan la estructura. `fix` dice qué tipo de error hay, no cuál. La instrucción ya no trae la oración: Aria la dice después, como cita. Hay una tarea en español para la pantalla (`task_es`).
- *Evaluador.* En un `use`, una respuesta correcta y natural cuenta como bien aunque no necesite la estructura.
- *Voz.* Se probaron pausas entre oraciones (700 ms en lecciones) y las citas dichas aparte, más lentas y con silencio alrededor. Con la voz de siempre, Whisper transcribía la cita "it depends of the weather" como "it depends on the weather": el error citado casi no se oía, y con la cita aparte sí. Aun así, al aprendiz no le gustó cómo sonaba con las pausas, así que se dejó la voz como estaba. El código quedó en la historia de git (commit `bcfaccd`) para revisar opciones de voz al final del proyecto.
- *Pantalla.* La tarjeta del ejercicio muestra la tarea en español y un botón *Repeat*, que funciona solo con la llamada en silencio. El ejemplo o la oración que Aria está citando se ilumina.
- *Un error que encontró la prueba E2E.* El servidor sintetiza la explicación en 2 o 3 s y enseguida avisaba que empezaba la práctica. En el celular, la tarjeta de la regla se cambiaba por la del ejercicio unos 20 s antes de que Aria terminara de explicar. Ahora ese aviso trae la oración desde la que vale (`starts_at`), y la app lo aplica cuando Aria llega ahí.
- *Felicitaciones.* Al acertar, Aria siempre decía "Spot on!", que el aprendiz no conocía. Como cada calificación es una llamada aparte, el modelo no puede saber qué dijo antes. Ahora la lección le da la frase con la que empieza: 10 frases sencillas en [lesson_praise.yaml](../apps/api/app/lesson_praise.yaml) ("Exactly!", "That's right!", "You're good at this!"…), sin repetir hasta usarlas todas. Con el modelo real, 5 de 5 respuestas empezaron con la frase indicada.

En 6 planes con el modelo real, las explicaciones citaron todos los ejemplos y los `fix` dijeron el tipo de error sin darlo. Los `transform` siguen pareciéndose a un `fix` con pista. Es el límite de Flash-Lite, y para un principiante se entienden.

**Otra voz.** Se comparó Kokoro con Gemini TTS, que acepta una instrucción de estilo ("más lento, como citando") con la misma clave de Gemini. Se usaron las mismas 7 oraciones de una lección inventada, una petición por oración como en una llamada:

| Voz | Primer audio por oración | Costo aprox. por lección | Notas |
|---|---|---|---|
| Kokoro (local, GPU) | ~0.1 s | $0 | Plana: una cita suena igual que lo demás |
| Gemini 3.8 Flash TTS (streaming) | 1.2–1.6 s | ~$0.04 | La más natural; la cita sí suena distinta |
| Gemini 3.8 Flash-Lite TTS (streaming) | 1.0–1.9 s | ~$0.025 | Se saltó un fragmento ("First one.") |

- La instrucción de estilo no puede ir en el texto: las dos versiones la leían en voz alta. Va en `speech_metadata.style`, que solo está documentado en la API de *Interactions*. Sin streaming, cada oración tardaba de 2.2 a 5.6 s.
- El costo supone unos 3 minutos de voz de Aria por lección, a unos 24 tokens de audio por segundo. Los precios son de fuentes de terceros sin verificar: $6 por millón de tokens de audio para Flash-Lite y $9 para Flash, y suben al doble el 1 de enero de 2027. La lección entera cuesta hoy $0.005.
- Las pruebas de voz costaron unos $0.09 fuera del registro de gasto de la app.
- **Decisión:** se queda Kokoro, como estaba, y las opciones de voz se revisan al final del proyecto. Gemini sumaría cerca de 1 s a cada respuesta y multiplicaría por 5 a 10 el costo de una lección. Usarla solo en las líneas preparadas de la lección pondría dos voces distintas en la misma llamada.

**Pendiente:** algunas correcciones viejas del analizador son discutibles (cambian una expresión correcta por otra que también lo es). El plan debería descartarlas y no siempre lo hace. La fase 4b mide al evaluador de ejercicios con un set etiquetado.

## Fase 4b (evaluación de las lecciones)

**Qué se hizo:**

- *Set de casos.* [drill_cases.yaml](../apps/api/eval/drill_cases.yaml): 35 respuestas inventadas (ninguna sale de llamadas reales) de 10 habilidades y los 3 tipos de ejercicio. Hay respuestas correctas distintas a la esperada, errores ajenos a la habilidad, respuestas a medias, muletillas, frases cortadas, segundos intentos, preguntas a Aria y español.
- *Script* [eval_drills.py](../apps/api/scripts/eval_drills.py). Usa el mismo evaluador, nivel y felicitaciones que una lección. Califica 5 respuestas a la vez: 105 calificaciones tardan unos 20 s.
- *`/metrics`.* Filtro *Lesson* y sección *Lessons*: aciertos al primer intento lección por lección, y errores por cada 100 palabras antes y después de la primera lección.
- *Perfil.* Cada habilidad con repaso dice cuándo toca ("Review due", "Review in 3 days") y su caja.

**Resultados** (Gemini 3.5 Flash-Lite, 3 vueltas por caso):

| Prompt | Set | Exactitud | Injustas | Elogios falsos |
|---|---|---|---|---|
| Original | 35 casos | 84.8 % | 3 | 0 |
| Primer ajuste | 35 casos | 91.4 % | 5 | 0 |
| Final | 35 casos | **98.1 %** | 1 | 0 |
| Original | 20 casos nuevos (A) | 81.7 % | 4 | 2 |
| Primer ajuste | 20 casos nuevos (A) | 86.7 % | 1 | 3 |
| Final | 20 casos nuevos (A) | 95.0 % | 0 | 3 |
| Final | 18 casos nuevos (B) | **98.1 %** | 0 | 0 |

El prompt se ajustó viendo los fallos del set, así que su exactitud ahí sale optimista. Por eso se midió también con casos nuevos. El grupo A sirvió para el segundo ajuste; el B no se usó para ajustar nada.

**Ajustes a `drill_eval.md`:**

- `partially_correct` es mostrar parte de la estructura (un verbo de dos, "Did you went?"). Acertar en otra cosa, como el tiempo verbal, no cuenta si falta lo que se practica.
- Una respuesta corta y natural a un `use` es correcta aunque no tenga verbo ("To the beach.").
- En un `fix`, vale cualquier oración natural sin el error, también con otra palabra.
- El signo de interrogación lo pone la transcripción: no convierte una afirmación en pregunta.
- Una frase en inglés que se queda a medias es un intento.

**Problemas encontrados:**

- *Retroalimentación cortada.* En 1 de unas 550 calificaciones, el modelo cerró la frase en "You used " y dejó vacío el español. Ahora el esquema lo rechaza y se vuelve a pedir.
- *El mínimo de palabras era muy bajo.* La idea era 300, pero con datos reales una habilidad tiene cerca de un error cada 1,000 palabras: con 300 saldría casi siempre 0 después de la lección y parecería una mejora. Se subió a 1,000.

**Lo que sigue fallando:** "He can drive?" como pregunta se da por buena las 3 veces (en inglés hablado se usa, pero no practica la inversión). "Rice and chicken." a "What did you eat yesterday?" salió mal 1 de 3 veces.

**Prueba E2E** (Edge emulando un iPhone por Tailscale y la computadora a 1280 px): el filtro *Lesson* trae solo lecciones, la sección aparece en *All* y *Lesson* y no en *Roleplay*, el perfil muestra los repasos, nada se sale de lo ancho, los controles del celular miden al menos 44 px y no hubo errores en la consola.

**Costo:** $0.19 de evaluaciones, más de los $0.10 estimados, por las vueltas extra con casos nuevos. El gasto total va en $2.35 de $5.

## Fase 5 (pulido y publicación)

**Qué se hizo:**

- *README v2.* Abre con lo nuevo (celular, roleplay y lecciones) y con dos animaciones en formato iPhone. Trae la latencia por origen y los primeros resultados de lecciones.
- *Material.* Un iPhone emulado (Edge, 390×844) contra una copia recién clonada, con la base vacía, un aprendiz inventado y su voz sintética (Kokoro `am_michael`). No hay nada de llamadas reales.
- *Prueba desde cero.* Se clonó el repo en otra carpeta y se siguió el README: copiar `.env.example`, poner la clave de Gemini y levantar Docker con GPU. Arrancó a la primera, con la descarga de los modelos (2.3 GB), en 2 min 28 s. Docker ya tenía en caché las capas de la imagen, así que ese tiempo no mide la primera construcción.
- *Guía de Tailscale.* Se comprobó `serve-remote.ps1 status` y la dirección HTTPS contesta.
- *Privacidad.* Un test usaba el nombre real de la red de Tailscale; ahora usa uno inventado. En los archivos del repo no hay claves, correos ni rutas de la PC.
- *Descartado:* el sonido de espera ("Hmm…") mientras Aria piensa. Se decidió ir directo a la publicación.

**Latencia por origen** (del fin del turno al primer sonido, en el navegador):

| Desde | Tipo | Respuestas | p50 | p95 | RTT |
|---|---|---|---|---|---|
| PC, demo | Roleplay | 10 | 1646 ms | 1741 ms | 2 ms |
| Tailscale, llamadas reales | Plática y roleplay | 42 | 1788 ms | 2809 ms | 42 ms |
| PC, demo | Lección | 6 | 2594 ms | 2706 ms | 2 ms |
| Tailscale, llamadas reales | Lección | 60 | 2326 ms | 3150 ms | 50 ms |

Las reales son las posteriores a la segunda opinión del STT (16 de diciembre). Las del demo son pocas, con frases cortas y claras, así que la diferencia no es solo la red.

**Un límite que mostró el demo:** el aprendiz sintético dijo "It depends of the traffic" y `large-v3-turbo` escribió "depends on", así que el ejercicio salió bien. El 98.1 % de la fase 4b mide al evaluador con texto; en una llamada, la transcripción todavía puede corregir una palabra corta.

**Costo:** el demo gastó $0.016, en la base de la copia (fuera del registro de la app).

## La voz de Aria (después de la v2.0.0)

**Qué se hizo:** al terminar el proyecto se revisaron las opciones de voz, como se había acordado. Aria puede hablar con *Leda*, una voz Chirp 3 HD de Google Cloud, y Kokoro queda como respaldo. Kokoro sigue siendo la voz predeterminada del repo, porque no necesita cuenta.

**Cómo se eligió.** El aprendiz escuchó 8 voces sin ver los nombres, con las mismas 5 frases inventadas y al mismo volumen. De las de Gemini le gustó *Leda*, y de las de Kokoro, la que ya tenía. Después comparó la Leda de Gemini, la de Chirp y la voz actual, y eligió la de Chirp.

| Opción | Espera por oración | Límite | Costo desde enero de 2027 |
|---|---|---|---|
| Kokoro `af_heart` (local) | ~0.13 s | Ninguno | $0 |
| Gemini 3.8 Flash-Lite TTS | ~1.1 s | 10 peticiones por minuto | $12 por millón de tokens de audio |
| Gemini 3.8 Flash TTS | ~1.4 s | 10 peticiones por minuto | $18 por millón de tokens de audio |
| **Chirp 3 HD** | ~0.75 s; ~0.55 s con la conexión abierta | 30 peticiones seguidas sin rechazos | Gratis hasta 1 millón de caracteres al mes; luego $30 por millón |

- *Gemini se descartó por el límite.* En 10 llamadas reales, Aria pasó de 10 oraciones por minuto en 7 de 78 minutos, repartidos en 5 llamadas. Además, en el foro de Google reportan un tope de unas 100 peticiones al día.
- *OpenAI se descartó* porque apaga sus modelos de voz el 6 de enero de 2027, y el reemplazo está hecho para conversar, no para leer un texto. *Anthropic* no ofrece voz en su API.
- *Se pensó en un switch* para cambiar de voz desde `/metrics`. Con Chirp ya no hace falta: el límite que lo motivaba no existe.

**Latencia** (`voice_bench --pace`, 10 turnos con cada voz, la misma noche):

| Voz | TTS, primer audio p50 / p95 | Fin del turno → primer audio p50 / p95 |
|---|---|---|
| Kokoro | 141 / 176 ms | 1906 / 2219 ms |
| Leda (Chirp 3 HD) | 565 / 738 ms | 2338 / 2900 ms |

Leda suma unos 0.42 s a cada respuesta. El LLM también varió entre las dos corridas (p95 de la primera oración: 1184 y 1326 ms), así que no toda la diferencia del p95 es la voz.

**Decisiones:**

- *Varias oraciones a la vez.* Cada una se empieza a sintetizar en cuanto está el texto. En una llamada de prueba con respuestas de 2, 6 y 3 oraciones, no hubo huecos entre ellas.
- *Respaldo.* Con una clave inválida y con un tiempo de espera imposible, Kokoro dijo la oración y siguió con la siguiente.
- *Sin cobros.* La app cuenta los caracteres del mes y pasa a Kokoro a los 900,000. Una llamada típica usa unos 1,650.

**Prueba del aprendiz en el iPhone** (5 llamadas). La voz le pareció perfecta. Reportó dos problemas:

- *Frases pegadas, a veces.* Kokoro deja siempre unos 0.9 s de silencio entre dos oraciones; Chirp deja entre casi nada y 0.7 s, y cambia aunque el texto sea el mismo. Ahora se recorta y se pone una pausa fija de 0.5 s.
- *Mensajes que no dijo,* al empezar dos de las llamadas. Era la voz de Aria que entraba por el micrófono: los 3 audios tienen un tono de 208 a 291 Hz (Leda: 229 Hz; el aprendiz: 107 a 133 Hz). Empezó siempre durante el saludo. La explicación más probable es que la cancelación de eco del iPhone todavía no se había ajustado. Ahora el micrófono se ignora hasta que termina el saludo. A cambio, no se puede interrumpir el saludo.
- *Se quitó el botón Repeat* de los ejercicios: al aprendiz le estorbaba y prefiere pedirlo con la voz. Antes, pedirlo dos veces en el mismo ejercicio contaba como error y la lección avanzaba. Ahora Aria lo repite completo las veces que haga falta.
