# Plan v2 — Modos de llamada + PWA para iPhone

> Documento para el agente de código. Continúa sobre la v1 ya publicada (`PLAN_V1.md`). Describe **qué** construir en la v2, las decisiones ya tomadas y los criterios para dar cada fase por terminada. Si algo no está definido aquí, pregunta antes de inventar alcance.

## 1. Objetivo

Pasar de "platicar con Aria" a "aprender con Aria", y poder hacerlo desde el iPhone:

1. **Tres modos de llamada:** plática libre (lo que ya existe), roleplay de situaciones reales y lecciones armadas con los errores del propio usuario.
2. **PWA usable en iPhone**, conectada al backend que sigue corriendo en la PC del usuario, accesible en la red local y desde fuera de casa sin desplegar en la nube.

## 2. Alcance

### Dentro de la v2
- Campo `mode` en la sesión y un enrutador de prompts por modo.
- Modo **roleplay** con escenarios definidos en archivos y objetivos por escenario.
- Modo **lecciones**: calentamiento, explicación, ejercicios hablados y cierre, con repaso espaciado por habilidad.
- Interfaz mobile-first en todas las pantallas.
- PWA instalable en iPhone (agregar a pantalla de inicio).
- Acceso remoto seguro a la PC vía Tailscale, con HTTPS válido (necesario para el micrófono en Safari).
- Robustez de audio en iOS: desbloqueo del audio, bloqueo de pantalla, reconexión.

### Fuera de la v2 (no implementar) → v3 o después
- Modelo de pronunciación (wav2vec2 + GOP).
- Destilación del analizador con LoRA.
- Despliegue en AWS.
- Avatar que reacciona al contenido mientras el usuario habla.
- Knowledge Tracing para el puntaje del perfil (la v2 solo agrega el calendario de repaso, ver 6.4).
- Canal de WhatsApp.
- Multiusuario / autenticación (el acceso remoto queda restringido a la red privada de Tailscale).
- Modo offline (el service worker solo cachea el shell de la app).

## 3. Acceso desde el iPhone

### 3.1 Requisito clave
Safari solo permite el micrófono (`getUserMedia`) en un **contexto seguro**: HTTPS o `localhost`. Abrir `http://192.168.x.x:8080` desde el iPhone **no funciona** para la llamada.

### 3.2 Solución elegida: Tailscale
- El usuario instala Tailscale en la PC (Windows) y en el iPhone, con la misma cuenta.
- En la PC, `tailscale serve` publica el nginx del stack (puerto 8080) por HTTPS dentro de la red privada (tailnet), con un certificado válido del dominio `*.ts.net`.
- Funciona igual en la red local y fuera de casa (datos móviles). Solo los dispositivos del usuario pueden entrar.
- **No** usar Tailscale Funnel ni Cloudflare Tunnel público: no hay autenticación en la app.
- Entregables:
  - Sección del README "Usarlo desde el celular", con pasos para Windows y iPhone.
  - Script `scripts/serve-remote.ps1` (o instrucciones exactas) para levantar/bajar el `serve`.
  - Verificar que el WebSocket (`wss://`) pasa bien por `tailscale serve` → nginx → API.
- Alternativa documentada pero no implementada: solo red local con certificado de `mkcert` (requiere instalar y confiar en la CA en el iPhone; más engorroso).

### 3.3 Limitaciones a documentar
- La PC debe estar prendida, con Docker corriendo y conectada a Tailscale.
- La latencia extra de la red se registra en las métricas existentes (`end_to_first_audio_ms`) para comparar PC local vs. celular en casa vs. celular con datos.

## 4. PWA y experiencia móvil

### 4.1 PWA
- `manifest.webmanifest`: nombre "Aria", `display: standalone`, colores de la identidad visual de la v1, íconos generados a partir del avatar de Aria (180×180 para `apple-touch-icon`, 192 y 512).
- Meta tags de iOS: `apple-mobile-web-app-capable`, título, color de barra de estado.
- Service worker mínimo: cachea solo el shell (HTML, JS, CSS, imágenes del avatar). Nunca cachea `/api` ni `/ws`.
- Respetar las safe areas del iPhone (`env(safe-area-inset-*)`), sobre todo con notch y la barra de inicio.

### 4.2 Interfaz mobile-first
- Todas las pantallas (inicio, llamada, resumen, perfil, métricas, y las nuevas de modos) diseñadas primero para ~390 px de ancho, luego escritorio.
- Pantalla de llamada en móvil: avatar arriba, controles grandes abajo al alcance del pulgar, panel de correcciones como hoja deslizable (bottom sheet) en lugar de panel lateral.
- Botones de al menos 44×44 px.

### 4.3 Audio en iOS
- El `AudioContext` y la reproducción se desbloquean en el toque del botón "Iniciar llamada" (iOS bloquea el audio que no viene de un gesto del usuario).
- `getUserMedia` con `echoCancellation`, `noiseSuppression` y `autoGainControl` activados. Probar si con eso Aria ya no se escucha a sí misma por la bocina del iPhone; documentar el resultado. Mantener el aviso de usar audífonos si sigue fallando.
- Bloqueo de pantalla y app en segundo plano: escuchar `visibilitychange`. Al ocultarse, pausar la llamada limpiamente (cancelar la generación en curso, cerrar el micrófono). Al volver, ofrecer "Continuar llamada" con el mismo historial.
- Usar Screen Wake Lock (`navigator.wakeLock`) durante la llamada si el navegador lo soporta, para que la pantalla no se apague sola.
- Reconexión automática del WebSocket con reintentos y estado visible ("Reconectando…").
- Verificar que el VAD (Silero en WASM) corre fluido en el iPhone; si el CPU se satura, documentar y ajustar.

## 5. Modos de llamada — base común

- `session.start` agrega `mode: "free" | "roleplay" | "lesson"` y, según el modo, `topic`, `scenario_id` o nada (la lección elige su tema sola).
- Prompts en `prompts/modes/`: `free.md` (el actual), `roleplay.md`, `lesson_*.md`. El prompt base de personalidad de Aria se comparte entre modos.
- El analizador y el perfil siguen corriendo en **todos** los modos.
- `Session` guarda `mode` y metadatos del modo. El perfil y las métricas se pueden filtrar por modo.
- Pantalla de inicio: selector de modo con tres tarjetas (Plática libre, Roleplay, Lección) y, según el modo, el campo de tema o la lista de escenarios.
- El resumen de sesión tiene una parte común (estadísticas y errores) y una parte específica del modo.

## 6. Modo lecciones

### 6.1 Idea central
Las lecciones se arman con **los errores reales del usuario**: Aria elige 1 o 2 habilidades débiles del perfil, las explica usando ejemplos de llamadas anteriores, pone ejercicios hablados y mide si mejoró. Las habilidades se repasan con un calendario espaciado.

### 6.2 Selección de la habilidad objetivo
- Candidatas: habilidades con al menos 3 observaciones, ordenadas por (1) repaso vencido según el calendario de 6.4, (2) puntaje más bajo.
- Se eligen 1 o 2 habilidades por lección (configurable).
- Si no hay suficientes datos (usuario nuevo), la lección se basa en una lista inicial de errores típicos de hispanohablantes y lo avisa.
- Para cada habilidad, se toman hasta 3 errores reales del usuario de `ErrorRecord` como ejemplos.

### 6.3 Fases de la lección
Máquina de estados en el backend; el frontend muestra la fase actual.

1. **Calentamiento** (~3 min, configurable): conversación libre sobre un tema que Aria elige para provocar el uso de la habilidad objetivo (por ejemplo, para past simple: "¿qué hiciste el fin de semana?"). Se cuenta como uso real: el analizador registra aciertos y errores.
2. **Explicación**: Aria explica la habilidad en inglés sencillo, en 3 o 4 oraciones habladas, usando los ejemplos reales del usuario ("Last week you said *I goed*…"). En pantalla aparece una tarjeta con la explicación en español, la regla y los ejemplos (error → corrección).
3. **Práctica**: de 3 a 5 ejercicios hablados. Tipos:
   - *Transformar*: "Say this sentence in the past: *I go to the beach*".
   - *Responder usando la estructura*: "Tell me what you did yesterday".
   - *Corregir*: Aria dice una frase con el error típico del usuario y le pide arreglarla.

   Un evaluador LLM con salida JSON validada califica cada respuesta: `correct | partially_correct | incorrect`, el uso de la habilidad objetivo y una retroalimentación breve. Aria da la retroalimentación hablada y, si falló, ofrece un intento más.
4. **Cierre**: Aria resume en una o dos oraciones y se muestra el resumen de la lección: habilidades trabajadas, ejercicios correctos/total, antes y después del puntaje de la habilidad, y la fecha del próximo repaso.

El usuario puede saltar el calentamiento o terminar en cualquier momento.

### 6.4 Calendario de repaso (Leitner simple)
- Nuevo modelo `SkillReview(user_id, skill, box, next_due, last_result)`.
- Cajas con intervalos de 1, 3, 7, 14 y 30 días.
- Si la lección sale bien (≥ 80 % de ejercicios correctos y sin errores de esa habilidad en el calentamiento), la habilidad sube de caja; si sale mal, vuelve a la caja 1.
- Un error de esa habilidad en cualquier modo durante una llamada normal también la regresa a la caja 1.
- Lógica en una función pura con tests (como la del puntaje en la v1).

### 6.5 Datos nuevos
- `LessonSession(session_id, target_skills, phase_timings)`.
- `DrillAttempt(lesson_id, skill, drill_type, prompt, answer, result, feedback, attempt_n)`.
- `SkillReview` (6.4).

### 6.6 Métrica para el README
Tasa de aciertos en ejercicios por habilidad a lo largo del tiempo, y número de errores de esa habilidad por cada 100 palabras en llamadas libres antes y después de las lecciones. Es la evidencia de si las lecciones sirven.

## 7. Modo roleplay

### 7.1 Escenarios
- Un archivo YAML por escenario en `apps/api/app/scenarios/`:

```yaml
id: restaurant
title_es: Pedir comida en un restaurante
title_en: Ordering at a restaurant
level: A2           # A2 | B1 | B2
aria_role: "A friendly waitress at a casual diner in Chicago"
user_role: "A customer having dinner"
setting: "Friday night, the diner is busy"
opening_line: "[happy] Hi there, welcome in! Can I start you off with something to drink?"
goals:
  - id: order_drink
    es: Pide una bebida
  - id: ask_ingredient
    es: Pregunta por un ingrediente de un platillo
  - id: order_main
    es: Pide un platillo principal
  - id: ask_bill
    es: Pide la cuenta
twists:            # complicaciones opcionales que Aria puede introducir
  - "The dish the customer wants is sold out"
```

- Escenarios iniciales (8): restaurante, cafetería, check-in en el aeropuerto, hotel, farmacia, devolver algo en una tienda, entrevista de trabajo (TI) y conocer a un compañero de trabajo nuevo. El usuario los revisa y puede agregar más.

### 7.2 Comportamiento
- Aria actúa el papel sin salirse del personaje, sin explicaciones de gramática y con el *recasting* de siempre.
- Puede introducir uno de los `twists` a la mitad, para que la conversación no sea predecible.
- Seguimiento de objetivos: después de cada turno, una llamada barata (o parte del analizador) marca qué objetivos ya se cumplieron. En pantalla se muestran como una lista con palomitas.
- Cuando se cumplen todos los objetivos, Aria cierra la escena de forma natural.
- Si el usuario se atora (silencio largo o pide ayuda), aparece una pista en español con una frase útil.

### 7.3 Resumen específico
Objetivos cumplidos, frases útiles del escenario que el usuario no usó (con su traducción) y los errores de siempre.

## 8. Fases y criterios de aceptación

Trabajar por fases, en orden. Al terminar cada una: tests pasando, README actualizado, un PR y una prueba en el iPhone real (la hace el usuario).

### Fase 1 — Acceso remoto y PWA básica
- Tailscale + `tailscale serve`, manifest, íconos, meta tags de iOS y service worker del shell.
- ✅ Desde el iPhone (en casa y con datos móviles) se abre la app por HTTPS, se instala en la pantalla de inicio y una llamada de plática libre funciona de principio a fin.

### Fase 2 — Móvil e iOS
- Interfaz mobile-first, bottom sheet de correcciones, desbloqueo de audio, wake lock, manejo de segundo plano y reconexión.
- ✅ Llamada de 10 minutos en el iPhone sin cortes; bloquear y desbloquear la pantalla permite continuar; métricas de latencia separadas por origen (PC / LAN / remoto).

### Fase 3 — Base de modos + roleplay
- Campo `mode`, selector de modo, prompts por modo, escenarios, seguimiento de objetivos y resumen de roleplay.
- ✅ Los 8 escenarios funcionan; los objetivos se marcan correctamente en al menos 7 de 8 corridas de prueba; Aria no se sale del personaje.

### Fase 4 — Lecciones
- Selección de habilidad, máquina de fases, explicación con ejemplos reales, ejercicios, evaluador, calendario de repaso y resumen de lección.
- Set de evaluación del evaluador de ejercicios (`eval/drill_cases.yaml`, unos 30 casos que revisa el usuario) con su exactitud reportada.
- ✅ Una lección completa funciona en el iPhone; el calendario de repaso se actualiza; tests de la función Leitner; exactitud del evaluador ≥ 85 % en el set.

### Fase 5 — Pulido y publicación
- README v2: qué hay de nuevo, GIF de la app en el iPhone, tabla de latencia por origen, métricas de lecciones (6.6) y guía de Tailscale.
- ✅ Un usuario nuevo puede seguir el README para correrlo en su PC y usarlo desde su celular.

## 9. Convenciones
Las mismas de la v1 (sección 15 de `PLAN_V1.md`). Además:
- Toda la configuración nueva va al `.env` o a archivos YAML; nada de constantes mágicas en el código.
- Los textos en español para el usuario (explicaciones, pistas, objetivos) viven en los archivos de escenario y en los prompts, no en el código.
