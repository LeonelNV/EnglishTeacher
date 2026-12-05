# Plan v1 — Tutor de inglés por voz con avatar

> Documento para el agente de código. Describe **qué** construir en la v1, las decisiones ya tomadas y los criterios para dar cada fase por terminada. Si algo no está definido aquí, pregunta antes de inventar alcance.

## 1. Objetivo

App web donde el usuario (hispanohablante, nivel intermedio) **habla en inglés por voz, como en una llamada**, con un personaje 2D. El personaje conversa de forma natural y cambia de expresión y pose según lo que dice y según si está escuchando. En paralelo, un analizador detecta los errores del usuario y actualiza un **perfil de aprendizaje** por área, que guía las siguientes conversaciones.

Es un proyecto de portafolio: el código, la arquitectura y las métricas (latencia sobre todo) tienen que poder mostrarse.

## 2. Alcance

### Dentro de la v1
- Conversación por voz en tiempo casi real (meta: **< 1.5 s p50** desde que el usuario termina de hablar hasta que empieza a sonar la respuesta).
- Interrupción (barge-in): si el usuario habla mientras el personaje habla, el audio del personaje se detiene.
- Avatar de imágenes estáticas por estado (expresión + pose), **sin lip-sync**.
- Análisis asíncrono de errores: gramática, vocabulario y fluidez.
- Perfil de aprendizaje persistente con puntaje por habilidad.
- Resumen al terminar la sesión.
- Registro de métricas de latencia y una vista simple para consultarlas.
- Corre en local (PC con GTX 1660 6 GB) con Docker Compose.

### Fuera de la v1 (no implementar)
- Lip-sync / visemas.
- Modelo propio de pronunciación (wav2vec2 + GOP) → v2.
- Reacciones del avatar al *contenido* de lo que el usuario dice mientras habla → v2.
- Autenticación multiusuario (v1 = un solo usuario local; dejar `user_id` en el modelo de datos para después).
- Canal de WhatsApp.
- Despliegue en la nube (solo dejar el proyecto listo para contenedor).
- Enfoque en iPhone / PWA → v2.

## 3. Stack

| Capa | Tecnología |
|---|---|
| Frontend | React + Vite + TypeScript, Tailwind CSS |
| VAD (detección de voz) | `@ricky0123/vad-web` (Silero VAD en el navegador) |
| Backend | Python 3.11, FastAPI, WebSockets, Uvicorn |
| Voz a texto (STT) | `faster-whisper` local (modelo y `compute_type` configurables; por defecto `small.en`, `int8`). Interfaz intercambiable para usar una API en la nube. |
| LLM | Interfaz agnóstica de proveedor con tres implementaciones: `openai_compatible` (OpenAI, Gemini, Ollama local, Bedrock vía endpoint compatible), `anthropic` y `bedrock` (Converse API vía boto3). Proveedor, modelo y `base_url` por variables de entorno, **por separado para el tutor y el analizador**. Ver sección 7.1. |
| Texto a voz (TTS) | Kokoro (paquete `kokoro`, voz configurable por entorno) |
| Base de datos | SQLite + SQLModel (esquema compatible con Postgres) |
| Tests | pytest (backend), Vitest (frontend, lo mínimo) |
| Empaquetado | Docker Compose (servicios `web` y `api`; GPU opcional para `api`) |

## 4. Arquitectura

```
Navegador
  ├─ Micrófono → VAD (Silero) → envía audio del turno completo
  ├─ Reproductor de audio (cola de fragmentos por oración)
  ├─ Avatar: máquina de estados → imagen + animación CSS
  └─ Panel de correcciones + vista de perfil + vista de métricas
        │  WebSocket /ws/session
Backend FastAPI
  ├─ SessionManager (un estado por conversación)
  ├─ STT  (faster-whisper)            → texto + timestamps por palabra
  ├─ Tutor LLM (streaming)            → oraciones con etiqueta de emoción
  │     └─ TTS Kokoro por oración     → audio al cliente en cuanto está listo
  ├─ Analyzer LLM (tarea asíncrona)   → errores JSON → DB → cliente
  ├─ FluencyMetrics (sin LLM)         → ppm, pausas, muletillas
  ├─ ProfileService                   → actualiza puntajes por habilidad
  └─ Metrics                          → latencias por turno
```

**Principio clave:** la conversación nunca espera al analizador. El tutor responde de inmediato; el análisis corre en paralelo y llega al panel lateral cuando termina.

## 5. Estructura del repositorio

```
/
├─ apps/
│  ├─ web/                  # React + Vite
│  │  ├─ src/
│  │  │  ├─ audio/          # captura, VAD, cola de reproducción
│  │  │  ├─ avatar/         # máquina de estados + componente
│  │  │  ├─ ws/             # cliente WebSocket tipado
│  │  │  ├─ components/     # panel de correcciones, perfil, métricas
│  │  │  └─ pages/
│  │  └─ public/avatar/     # imágenes del personaje (las entrega el usuario)
│  └─ api/                  # FastAPI
│     ├─ app/
│     │  ├─ main.py
│     │  ├─ ws/session.py
│     │  ├─ providers/      # stt.py, llm.py, tts.py (interfaces + implementaciones)
│     │  ├─ services/       # tutor.py, analyzer.py, fluency.py, profile.py, metrics.py
│     │  ├─ prompts/        # tutor.md, analyzer.md, summary.md
│     │  ├─ models.py       # SQLModel
│     │  └─ config.py       # pydantic-settings
│     └─ tests/
├─ docker-compose.yml
├─ .env.example
└─ README.md
```

## 6. Protocolo WebSocket

Todos los mensajes de control son JSON con un campo `type`. El audio viaja en frames binarios.

**Cliente → servidor**
| type | Datos | Cuándo |
|---|---|---|
| `session.start` | `{ topic?: string }` | Al iniciar la llamada |
| `user.speech_start` | — | El VAD detecta voz (sirve para el barge-in) |
| *(binario)* | PCM16 mono 16 kHz | Audio del turno completo, enviado al detectar fin de voz |
| `user.speech_end` | `{ client_ts }` | Inmediatamente después del audio |
| `session.end` | — | Al colgar |

**Servidor → cliente**
| type | Datos |
|---|---|
| `transcript.user` | `{ turn_id, text }` |
| `tutor.sentence` | `{ turn_id, idx, text, emotion }` — llega antes que su audio |
| *(binario)* | Audio de la oración `idx` (WAV/PCM; el encabezado lleva `turn_id` + `idx`) |
| `tutor.turn_end` | `{ turn_id }` |
| `analysis.result` | `{ turn_id, errors: Error[], fluency: FluencyStats }` |
| `session.summary` | `{ strengths, focus_areas, errors_by_area, stats }` |
| `error` | `{ message }` |

Barge-in: al recibir `user.speech_start` mientras el tutor habla, el servidor cancela la generación de LLM y TTS en curso, y el cliente vacía su cola de audio. El texto que no alcanzó a sonar no se guarda en el historial.

## 7. Tutor (LLM conversacional)

- Prompt en `prompts/tutor.md`. Personalidad y nombre del personaje: placeholders `{{CHARACTER_NAME}}` y `{{CHARACTER_PERSONA}}`; el usuario los define.
- Reglas del prompt:
  - Responder en inglés natural y hablado: 1 a 3 oraciones por turno, sin listas ni markdown.
  - No corregir explícitamente en medio de la conversación (eso le toca al analizador). Como mucho, hacer *recasting* natural (repetir de forma correcta lo que el usuario dijo).
  - Hacer preguntas abiertas para que el usuario hable más que el tutor.
  - Ajustar el vocabulario al nivel del usuario.
  - Recibe un resumen del perfil (`{{PROFILE_SUMMARY}}`) y procura que la conversación provoque usar las habilidades débiles (por ejemplo, si falla en past simple, preguntar por cosas que pasaron).
- **Formato de salida:** cada oración empieza con una etiqueta de emoción. Ejemplo: `[happy] That sounds amazing! [curious] What did you do there?`
- Emociones permitidas (enum, compartido con el frontend): `neutral, happy, laughing, surprised, curious, thinking, explaining, encouraging, confused, sad`. Si una etiqueta es inválida o falta, se usa `neutral`.
- El parser de streaming corta en límites de oración (`.?!` + espacio, cuidando abreviaturas comunes) y envía cada oración al TTS en cuanto se completa.
- Historial: conservar los últimos N turnos (configurable) más un resumen acumulado de la sesión.

### 7.1 Proveedores de LLM

- Interfaz común en `app/providers/llm.py`:
  - `stream_chat(messages, model, **opts) -> AsyncIterator[str]`
  - `complete_json(messages, model, schema) -> dict`
- Implementaciones:
  - **`openai_compatible`**: usa el SDK de OpenAI con `base_url` configurable. Cubre:
    - OpenAI (`https://api.openai.com/v1`)
    - Gemini (endpoint compatible con OpenAI de Google)
    - Ollama local (`http://localhost:11434/v1`)
    - Bedrock vía su endpoint compatible con Chat Completions (solo para los modelos que ese endpoint soporte)
  - **`anthropic`**: SDK de Anthropic.
  - **`bedrock`**: `boto3` + Converse / ConverseStream. Funciona con cualquier modelo de Bedrock (Claude, Llama, Nova, etc.) usando credenciales de AWS del entorno.
- El tutor y el analizador se configuran de forma independiente: pueden usar proveedores distintos (por ejemplo, tutor local en Ollama y analizador en la nube).
- `complete_json`: si el proveedor soporta salida estructurada o modo JSON, usarlo; si no, pedir JSON en el prompt, validar con Pydantic y reintentar una vez.
- Registrar por turno: proveedor, modelo, tokens de entrada y salida, y latencia, para poder comparar proveedores.
- Script `scripts/compare_providers.py` (fase 5): corre el set de evaluación del analizador con cada configuración listada en un YAML y genera una tabla de calidad (precisión/recall), latencia (p50) y costo estimado por sesión.
- Nota de VRAM: con Ollama en la misma GTX 1660 (6 GB) que Whisper y Kokoro, usar modelos de unos 3–4B parámetros cuantizados y documentar el uso de memoria.

## 8. Analizador de errores

- Corre como tarea asíncrona por cada turno del usuario, con el turno anterior del tutor como contexto.
- Prompt en `prompts/analyzer.md`. Debe devolver **JSON validado con Pydantic**:

```json
{
  "errors": [
    {
      "area": "grammar | vocabulary | fluency",
      "skill": "past_simple_irregular",
      "original": "I goed to the beach",
      "correction": "I went to the beach",
      "explanation_es": "‘go’ es irregular: el pasado es ‘went’.",
      "severity": 1
    }
  ],
  "well_used": ["present_perfect"]
}
```

- `severity`: 1 = menor, 2 = afecta la claridad, 3 = impide entender.
- `skill`: lista cerrada en `app/services/skills.py` (por ejemplo `articles`, `prepositions`, `past_simple_irregular`, `third_person_s`, `word_choice`, `false_friends`, `collocations`, …). Si el LLM devuelve una habilidad que no está en la lista, se mapea a `other_<area>` y se registra en el log para ampliar la lista después.
- `well_used`: habilidades usadas correctamente. Sirven para subir el puntaje y no solo castigar.
- No marcar como error lo que es simplemente informal pero correcto en inglés hablado.
- Si el JSON no es válido, reintentar una vez; si vuelve a fallar, registrar el error y seguir sin bloquear nada.

## 9. Métricas de fluidez (sin LLM)

Calcular a partir de los timestamps por palabra de Whisper:
- Palabras por minuto.
- Número y duración media de las pausas mayores a 500 ms dentro del turno.
- Muletillas (`um, uh, like, you know, eh, este`).
- Longitud media del turno del usuario (en palabras).

## 10. Perfil de aprendizaje

Modelos (SQLModel):
- `Session(id, user_id, started_at, ended_at, topic)`
- `Turn(id, session_id, idx, role, text, created_at)`
- `ErrorRecord(id, turn_id, area, skill, original, correction, explanation_es, severity)`
- `SkillState(user_id, skill, area, score, n_observations, updated_at)`
- `TurnMetrics(turn_id, stt_ms, llm_first_token_ms, tts_first_audio_ms, end_to_first_audio_ms)`
- `FluencyRecord(turn_id, wpm, long_pauses, avg_pause_ms, fillers, words)`

Actualización de puntaje (v1, simple y explicable):
- `score` entre 0 y 1, empieza en 0.5.
- Uso correcto: `score ← score + α·(1 − score)`.
- Error: `score ← score − α·severity/3·score`.
- `α` configurable (por defecto 0.15).
- Dejar el cálculo aislado en una función pura con tests, para poder cambiarlo después por Bayesian Knowledge Tracing.

`PROFILE_SUMMARY` para el tutor: las 3 habilidades más débiles con al menos 3 observaciones, más las 2 más fuertes.

## 11. Avatar (frontend)

- Los assets los entrega el usuario en `public/avatar/` con esta convención:
  - `talk_<emotion>.png` para cada emoción de la lista del punto 7.
  - `listen_idle.png`, `listen_nod.png`, `thinking.png`, `idle.png`.
  - Mismo tamaño de lienzo, fondo transparente.
- Mientras no existan, usar placeholders generados (un círculo con la emoción escrita), para no bloquear el desarrollo.
- Máquina de estados:

```
idle ──session.start──► listen_idle
listen_idle ──pausa del usuario > 400 ms mientras habla──► listen_nod ──(600 ms)──► listen_idle
listen_idle ──user.speech_end──► thinking
thinking ──tutor.sentence──► talk_<emotion>   (cambia en cada oración, sincronizado con el inicio de su audio)
talk_* ──tutor.turn_end y cola de audio vacía──► listen_idle
cualquier estado ──user.speech_start durante talk_*──► listen_idle (barge-in)
```

- Transiciones con un *crossfade* corto (~150 ms). Mientras habla, una animación CSS sutil de "rebote" con amplitud según el volumen del audio (AnalyserNode). Parpadeo opcional si el usuario entrega `blink.png`.

## 12. Interfaz

- **Pantalla de llamada:** avatar grande al centro; botón para iniciar o colgar; indicador de estado (escuchando / pensando / hablando); transcripción opcional (se puede ocultar); panel lateral con correcciones que van llegando (original tachado → corrección + explicación en español).
- **Resumen de sesión:** al colgar, mostrar fortalezas, áreas de enfoque, errores por área y estadísticas de fluidez.
- **Perfil:** tabla o gráfica de habilidades con su puntaje y tendencia.
- **Métricas:** p50/p95 de cada latencia en las últimas N sesiones.

## 13. Configuración (`.env.example`)

```
# Tutor
TUTOR_PROVIDER=openai_compatible # openai_compatible | anthropic | bedrock
TUTOR_MODEL=
TUTOR_BASE_URL=                  # solo para openai_compatible (OpenAI, Gemini, Ollama, Bedrock)
TUTOR_API_KEY=
# Analizador
ANALYZER_PROVIDER=openai_compatible
ANALYZER_MODEL=
ANALYZER_BASE_URL=
ANALYZER_API_KEY=
# Bedrock (si se usa el proveedor bedrock)
AWS_REGION=us-east-1
AWS_PROFILE=
STT_PROVIDER=local               # local | openai
WHISPER_MODEL=small.en
WHISPER_DEVICE=cuda              # cuda | cpu
WHISPER_COMPUTE_TYPE=int8
TTS_VOICE=af_heart
CHARACTER_NAME=
CHARACTER_PERSONA=
HISTORY_TURNS=12
PROFILE_ALPHA=0.15
DATABASE_URL=sqlite:///./data/tutor.db
```

## 14. Fases y criterios de aceptación

Trabajar por fases, en orden. Al terminar cada una: tests pasando, README actualizado y un commit con mensaje descriptivo.

### Fase 0 — Esqueleto
- Monorepo con `apps/web` y `apps/api`, Docker Compose, `.env.example`, linters (ruff, eslint, prettier) y CI básico de GitHub Actions (lint + tests).
- ✅ `docker compose up` levanta ambos servicios; el frontend se conecta al WebSocket y recibe un eco.

### Fase 1 — Conversación en texto
- Interfaz de chat de texto provisional; el tutor responde por streaming con etiquetas de emoción parseadas.
- Abstracción de proveedores de LLM (sección 7.1): implementar primero `openai_compatible`, después `anthropic` y `bedrock`.
- ✅ Una conversación de 10 turnos funciona, con el historial correcto, con al menos dos proveedores distintos cambiando solo el `.env`; tests del parser de oraciones y emociones.

### Fase 2 — Voz
- Captura de micrófono + VAD en el navegador; STT con faster-whisper; TTS con Kokoro por oración; cola de reproducción en el cliente; barge-in.
- Registro de `TurnMetrics`.
- ✅ Conversación completa por voz; latencia de inicio de audio < 1.5 s p50 en la GTX 1660 (si no se logra, documentar dónde se va el tiempo y qué se probó); el barge-in detiene el audio en < 300 ms.

### Fase 3 — Avatar
- Componente con la máquina de estados del punto 11, usando placeholders.
- ✅ Los estados cambian correctamente durante una conversación real; existe una página `/avatar-debug` para forzar cada estado manualmente.

### Fase 4 — Análisis y perfil
- Analizador asíncrono, métricas de fluidez, modelos de datos, actualización de puntajes, `PROFILE_SUMMARY` inyectado al tutor, panel de correcciones en vivo y resumen de sesión.
- ✅ Los errores llegan al panel sin aumentar la latencia de la conversación; el perfil persiste entre sesiones; tests de la función de puntaje y de la validación del JSON.

### Fase 5 — Pulido
- Vista de perfil y vista de métricas.
- Script `scripts/eval_analyzer.py`: corre el analizador sobre un conjunto de frases etiquetadas (`eval/analyzer_cases.jsonl`, lo arma el usuario) y reporta precisión y recall por área.
- Script `scripts/compare_providers.py` (sección 7.1) con la tabla comparativa en el README.
- README final: demo, diagrama de arquitectura, cómo correrlo, tabla de latencias y resultados de la evaluación.
- ✅ Un usuario nuevo puede clonar el repo y correrlo siguiendo solo el README.

## 15. Convenciones

- Código e identificadores en inglés; textos dirigidos al usuario sobre errores, en español.
- Tipado estricto: TypeScript `strict`, type hints en Python y mypy sobre `app/`.
- Proveedores siempre detrás de interfaces; nada de llamadas directas a un SDK desde los servicios.
- Prompts en archivos `.md`, nunca como strings incrustados en el código.
- No guardar el audio del usuario en disco por defecto (flag `SAVE_AUDIO=false`; en la v2 se necesitará para pronunciación).
- Logs estructurados (JSON) con `session_id` y `turn_id`.
