# EnglishTeacher

Tutor de inglés por voz con avatar 2D. El usuario conversa en inglés como en una llamada; el personaje responde en tiempo casi real y cambia de expresión según lo que dice. En paralelo, un analizador detecta errores de gramática, vocabulario y fluidez, y actualiza un perfil de aprendizaje que guía las siguientes conversaciones.

> **Estado:** Fase 0 (esqueleto). El frontend se conecta al backend por WebSocket y recibe un eco. Ver el [plan de la v1](PLAN_V1.md).

## Arquitectura

```
Navegador (React + Vite)  ──  WebSocket /ws/session  ──  FastAPI
  micrófono + VAD, cola de audio, avatar                  STT · tutor LLM · TTS · analizador · perfil
```

En Docker, `web` (nginx) sirve el frontend y redirige `/api` y `/ws` al servicio `api`, así que el navegador habla siempre con un solo origen. En desarrollo hace lo mismo el proxy de Vite.

## Estructura

```
apps/
  api/   FastAPI · Python 3.11 · uv · ruff · mypy · pytest
  web/   React · Vite · TypeScript strict · Tailwind · ESLint · Prettier · Vitest
docker-compose.yml
.env.example
```

## Cómo correrlo

### Con Docker

Requisitos: Docker (en Windows, Docker Desktop con WSL2).

```bash
cp .env.example .env      # opcional en la fase 0
docker compose up --build
```

Abre http://localhost:8080. El indicador debe decir `open` y los botones devuelven el eco del servidor.

### En local (desarrollo)

Requisitos: [uv](https://docs.astral.sh/uv/) y Node.js 26.

```bash
# Terminal 1 — API en http://localhost:8000
cd apps/api
uv sync
uv run uvicorn app.main:app --reload

# Terminal 2 — web en http://localhost:5173
cd apps/web
npm install
npm run dev
```

## Checks

Son los mismos que corre la CI (GitHub Actions) en cada PR.

```bash
# API
cd apps/api
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest

# Web
cd apps/web
npm run lint && npm run format:check && npm run typecheck && npm test && npm run build
```

## Configuración

Todas las variables están en [.env.example](.env.example). El tutor y el analizador se configuran por separado (proveedor, modelo, `base_url`, API key). La API lee `.env` desde la raíz del repo.

## Fases

- [x] **0 — Esqueleto:** monorepo, Docker Compose, linters, CI, eco por WebSocket.
- [ ] **1 — Conversación en texto:** proveedores de LLM y tutor con etiquetas de emoción.
- [ ] **2 — Voz:** VAD, STT (faster-whisper), TTS (Kokoro), barge-in y métricas de latencia.
- [ ] **3 — Avatar:** máquina de estados y página `/avatar-debug`.
- [ ] **4 — Análisis y perfil:** analizador asíncrono, fluidez, puntajes por habilidad y resumen.
- [ ] **5 — Pulido:** vistas de perfil y métricas, evaluación del analizador y comparación de proveedores.
