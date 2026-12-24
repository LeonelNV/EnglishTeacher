# EnglishTeacher

A voice English tutor with a 2D avatar, on your computer or your phone. You talk to Aria in English as if on a phone call: free talk, a roleplay scene, or a lesson built from your own mistakes. She answers in near real time and her expression changes with what she says. In the background, an analyzer spots grammar, vocabulary and fluency mistakes, explains them in Spanish, and keeps a skill profile that steers the next conversations.

| Roleplay: order at a coffee shop | Lesson: your own mistakes, explained and practiced |
|:---:|:---:|
| <img src="docs/media/phone-roleplay.webp" width="280" alt="A roleplay on a phone: goals get checked off as the learner orders a coffee, and the scene is marked complete"> | <img src="docs/media/phone-lesson.webp" width="280" alt="A lesson on a phone: the rule card lights up each example as Aria explains it, then the learner fixes a sentence and gets it right"> |

<p align="center"><sub>Demo calls on an emulated iPhone, at 2× speed (no sound). The learner's voice is synthetic, and the learner and all their mistakes are invented.</sub></p>

**New in v2:** the [phone app](#using-it-from-your-phone) over a private HTTPS address, with calls that survive a locked screen or a lost connection; [roleplay](#features) with 8 scenes at 4 levels; [lessons](#features) with spoken exercises and spaced review; and [measurements](#results) of all of it.

## Features

- **Voice call in the browser.** Voice activity detection in the browser, speech to text (faster-whisper `small.en`, with a second pass by `large-v3-turbo` when it is unsure of a word, which catches names and Spanish words), a streaming LLM tutor, and text to speech one sentence at a time, with Kokoro (local and free) or a [Google Cloud voice](#a-more-natural-voice). You can interrupt Aria (barge-in) once she has greeted you, and she waits when your sentence sounds unfinished ("so right now I'm... uh...").
- **An avatar that reacts.** Aria listens, nods during your pauses, thinks, and talks with the emotion the tutor wrote for each sentence (`[happy]`, `[curious]`, `[surprised]`…).
- **Corrections without interrupting.** Each answer is transcribed again with a more literal Whisper model and analyzed in the background. The correction shows up under your message with a short explanation in Spanish. When you hang up, you get a summary of the call.
- **Roleplay.** Eight real-life scenes (a restaurant, airport check-in, a pharmacy, an IT job interview…), each with goals to reach, at the level you pick (A2 to C1): higher levels bring more and harder goals, and Aria talks and pushes back accordingly. Aria plays her role without stepping out of it, brings in a complication halfway through and closes the scene once every goal is met. A goal checklist fills in as you talk; if you get stuck, a hint shows a useful phrase with its Spanish translation.
- **Lessons from your own mistakes.** Aria picks the skill you most need: one due for review, or your weakest. After a 3-minute warm-up chat she explains it with errors you really made in earlier calls (and a rule card in Spanish), then gives you 4 spoken exercises: change a sentence, answer a question, fix a mistake. Each answer is graded on the spot, with a second try when it's wrong. The example or sentence Aria is quoting lights up on screen, and you can ask her to repeat it as many times as you need. A skill you pass comes back after 1, 3, 7, 14 and 30 days; a mistake with it in any call brings it back tomorrow.
- **A learning profile.** A score per skill (verb tenses, prepositions, word order…) moves up or down with every answer. Aria gets your weakest skills at the start of each call and works them into the conversation.
- **Measured, not guessed.** Latency for every stage of every turn, LLM cost per call with a hard spending cap, and evaluation sets for the analyzer, the roleplay scenes and the exercise grader.
- **Swappable LLM providers.** Gemini or any OpenAI-compatible API, Ollama (local), Amazon Bedrock, or Claude. The tutor and the analyzer are configured separately.

| Lesson summary | Learning profile | Metrics | Corrections on a phone |
|---|---|---|---|
| <img src="docs/media/summary.png" width="150" alt="Summary of a lesson: exercises right on the first try, the new score and the next review"> | <img src="docs/media/profile.png" width="220" alt="Skill scores with trends and the next review"> | <img src="docs/media/metrics.png" width="220" alt="Lesson progress and latency per stage"> | <img src="docs/media/phone-call.png" width="150" alt="The call on a phone: the transcript sheet with a correction, and the call buttons at the bottom"> |

## Architecture

```mermaid
flowchart LR
  Mic["Browser<br/>microphone + VAD"]
  subgraph API["API · FastAPI"]
    STT["STT<br/>faster-whisper small.en"] -- text --> Tutor["Tutor<br/>sentences + emotions"] -- "one sentence<br/>at a time" --> TTS["TTS<br/>Kokoro · Google Cloud"]
    Analysis["Background analysis<br/>Whisper large-v3-turbo<br/>+ analyzer LLM"] --> DB[("SQLite<br/>errors, skills,<br/>metrics, spend")]
  end
  Player["Browser<br/>audio + Aria's avatar"]
  UI["Browser<br/>corrections, summary,<br/>profile, metrics"]
  LLM{{"LLM provider<br/>Gemini · Ollama · Bedrock · Claude"}}

  Mic -- "your turn<br/>(WebSocket)" --> STT
  TTS -- "audio" --> Player
  STT -. "your answer" .-> Analysis
  Analysis -. "corrections" .-> UI
  DB -. "REST" .-> UI
  Tutor <--> LLM
  Analysis <--> LLM
```

- **Streaming by sentence.** The tutor writes `[happy] That sounds amazing! [curious] Where did you go?`. Each sentence is spoken as soon as it is complete, while the LLM is still writing the next one.
- **The analysis never slows the call.** It waits until the conversation leaves the GPU free, and it uses its own model and prompt. If it fails, the call goes on.
- **One origin.** In Docker, nginx serves the web app and forwards `/api` and `/ws` to the API; in development, the Vite proxy does the same.

The full design (barge-in, turn-taking, memory, scoring, spending cap) is in [docs/arquitectura.md](docs/arquitectura.md), in Spanish.

## Results

Measured on a GTX 1660 Super (6 GB) with Gemini 3.5 Flash-Lite. Every phase's measurements and decisions are in [docs/bitacora.md](docs/bitacora.md), in Spanish.

**Latency** over 37 answers from Aria (3 browser calls and 2 runs of `voice_bench`):

| Stage | p50 | p95 |
|---|---|---|
| Speech to text (`small.en`) | 746 ms | 837 ms |
| LLM, first token | 554 ms | 696 ms |
| LLM, first sentence | 600 ms | 735 ms |
| Text to speech, first audio | 115 ms | 326 ms |
| **End of your turn → Aria's first sound** (browser) | **1474 ms** | 1667 ms |

The browser timer starts when the VAD decides your turn is over, which takes 900 ms of silence. So from the moment you stop talking, Aria answers in about 2.3 s.

**Latency by where you call from**, from the end of your turn to Aria's first sound, in the browser:

| From | Kind of call | Answers | p50 | p95 | Network round trip |
|---|---|---|---|---|---|
| This PC (demo calls) | Roleplay | 10 | 1646 ms | 1741 ms | 2 ms |
| Tailscale (real calls) | Free talk and roleplay | 42 | 1788 ms | 2809 ms | 42 ms |
| This PC (demo call) | Lesson | 6 | 2594 ms | 2706 ms | 2 ms |
| Tailscale (real calls) | Lesson | 60 | 2326 ms | 3150 ms | 50 ms |

Calling through Tailscale adds little: most of the wait is speech recognition and the LLM. Real answers are also longer and less clear than the demo ones, so they sometimes need the second speech pass. Lessons take longer because each answer goes through the larger, more literal speech model before it is graded.

**Analyzer quality** on a hand-labeled set of 47 learner answers (41 mistakes, 17 answers without mistakes), mostly from real calls ([eval set](apps/api/eval/analyzer_cases.yaml), [script](apps/api/scripts/compare_providers.py)):

| Analyzer | Precision | Recall | Right skill | Invented corrections | p50 | Cost per 10-min call |
|---|---|---|---|---|---|---|
| **Gemini 3.5 Flash-Lite** (default) | 88% | 73% | 93% | 3 in 34 answers | 1.0 s | $0.011 |
| Amazon Nova Lite (Bedrock) | 41% | 78% | 34% | 46 in 34 answers | 1.2 s | $0.003 |
| gpt-oss-20b (Bedrock) | 60% | 43% | 54% | 6 in 34 answers | 2.0 s | $0.003 |
| qwen3:4b (Ollama, local) | 76% | 32% | 69% | 2 in 34 answers | 2.0 s | $0 |

Tuning the analyzer prompt raised recall from 68% to 77% (vocabulary from 40% to 60%) at the same precision. The cheaper models find mistakes too, but they invent so many corrections that showing them to a learner would do more harm than good.

**Roleplay quality** on scripted learners, every scene at every level (32 runs), with the same timing as a real call ([scripts](apps/api/eval/roleplay_scripts.yaml), [script](apps/api/scripts/eval_roleplay.py)). Each learner line says which goals it reaches; some lines are traps that reach none (small talk, "I'll do it later", a question in Spanish). A separate LLM judge reads each conversation and checks seven things: Aria never steps out of her role, gives no grammar lessons, talks like her character, lets the learner do the goals, talks for the chosen level, brings in the complication and closes the scene.

| Level | Goals | Runs with every goal on the right line | False positives | In character and at the level | Aria's words per sentence |
|---|---|---|---|---|---|
| A2 | 3 | 8 of 8 | 0 | 8 of 8 | 6.3 |
| B1 | 4 | 8 of 8 | 0 | 8 of 8 | 9.6 |
| B2 | 5 | 8 of 8 | 0 | 8 of 8 | 11.1 |
| C1 | 6 | 8 of 8 | 0 | 8 of 8 | 12.1 |

The 32 runs cost $0.17.

**Exercise grading** in lessons, on 35 invented answers written as speech recognition would transcribe them ([cases](apps/api/eval/drill_cases.yaml), [script](apps/api/scripts/eval_drills.py)): other wordings, unrelated slips, half-done answers, fillers and false starts, questions to the tutor and Spanish. Each answer was graded 3 times.

| Prompt | Cases | Exact grade | Right answers marked down | Wrong answers praised |
|---|---|---|---|---|
| First version | 35 × 3 | 84.8% | 3 of 42 | 0 of 63 |
| Tuned | 35 × 3 | 98.1% | 1 of 42 | 0 of 63 |
| Tuned, on 18 new cases never used for tuning | 18 × 3 | 98.1% | 0 of 24 | 0 of 30 |

Grading an answer costs about $0.0004. This measures the grader on text. In a real lesson, speech recognition comes first and can hide a small mistake: in a demo call, a synthetic voice said "It depends of the traffic", it was transcribed as "depends on", and the answer was graded as correct.

**Do the lessons help?** First results from one learner's real lessons: exercises right on the first try.

| Skill | First lesson | Second lesson |
|---|---|---|
| Collocations | 2 of 4 | 4 of 4 |
| Articles | 2 of 4 | – |
| Countable and uncountable | 1 of 2 (ended early) | – |

That is too little to draw a conclusion. The better test is whether the mistakes go down in normal calls, and `/metrics` tracks it: mistakes of a skill per 100 words before and after its first lesson. It shows a number only with 1,000 spoken words on each side, and there aren't enough after the lessons yet.

**Cost.** A one-minute demo call (4 answers) costs about $0.004 with Gemini: the tutor, the analyzer and the history summary. A whole lesson (plan, 4 graded exercises, the warm-up chat) costs about $0.005. Paid calls stop at a spending cap (`LLM_BUDGET_USD`, $5 by default).

## Running it

You need:
- A **Gemini API key** ([Google AI Studio](https://aistudio.google.com/apikey)), or another LLM provider (see below).
- **Chrome or Edge** on the computer, with **headphones**: from the computer's speakers, the microphone can hear Aria and cut her off. On a phone it works without them ([Using it from your phone](#using-it-from-your-phone)).
- An **NVIDIA GPU with about 2.5 GB of free VRAM** for real-time voice. Without one it runs on the CPU, more slowly ([settings for that](#without-a-gpu)).

1. Clone the repo and create your configuration:

   ```bash
   git clone https://github.com/LeonelNV/EnglishTeacher.git
   cd EnglishTeacher
   cp .env.example .env
   ```

   In `.env`, put your Gemini key in `TUTOR_API_KEY` and `ANALYZER_API_KEY`.

2. Start it in one of these ways:

   | Setup | What to run | Open |
   |---|---|---|
   | **Docker + NVIDIA GPU** (recommended) | `docker compose -f docker-compose.yml -f docker-compose.gpu.yml up --build` | http://localhost:8080 |
   | Docker, CPU only | Set the [CPU settings](#without-a-gpu) in `.env`, then `docker compose up --build` | http://localhost:8080 |
   | Local, for development | See below | http://localhost:5173 |

   Docker on Windows needs Docker Desktop with the WSL2 backend. On Linux, the GPU needs the NVIDIA Container Toolkit. The first build takes about 10 minutes, and the API image is about 11 GB because it includes PyTorch with CUDA. On its first start the API downloads the speech models (2.3 GB) to `apps/api/models/`, so the web page needs a couple of minutes before it loads.

   > With a GPU in `.env` (`WHISPER_DEVICE=cuda`, the default), always include `docker-compose.gpu.yml`. Without it the container cannot see the GPU and the API stops at startup with `CUDA driver version is insufficient for CUDA runtime version`.

   **Local** (needs [uv](https://docs.astral.sh/uv/) and Node.js 26):

   ```bash
   # Terminal 1: API on http://localhost:8000
   cd apps/api && uv sync --group speech && uv run --group speech uvicorn app.main:app --reload

   # Terminal 2: web app on http://localhost:5173
   cd apps/web && npm install && npm run dev
   ```

   npm may warn that it skipped some install scripts (`protobufjs`). The app doesn't need them.

3. Press **Start call** and say hello.

### Without a GPU

The speech models also run on the CPU. Lighter settings keep the wait reasonable. In `.env`:

```
WHISPER_DEVICE=cpu
TTS_DEVICE=cpu
WHISPER_MODEL=base.en
ANALYSIS_STT_MODEL=
```

With an empty `ANALYSIS_STT_MODEL`, the analyzer works on the conversation transcript instead of a second, more literal one, so it may miss some mistakes. On a Ryzen 5 2600, Aria answers about 4 s after your turn ends, compared with 1.5 s on a GPU. With the default models on the CPU it takes about 9 s.

Docker and the local API share the same SQLite file (`apps/api/data/tutor.db`), so the history, the profile and the spending ledger are the same in both. Without the `speech` group, or with `STT_PROVIDER=none` and `TTS_PROVIDER=none`, the app works as a text chat.

### LLM providers

The tutor and the analyzer are set separately with `TUTOR_*` and `ANALYZER_*` in `.env`:

| Provider | For | Settings |
|---|---|---|
| `openai_compatible` | Gemini (default), Ollama, OpenAI | `*_BASE_URL`, `*_API_KEY` |
| `anthropic` | Claude, with the official SDK | `*_API_KEY` (or `ANTHROPIC_API_KEY`) |
| `bedrock` | Any Bedrock model, with boto3 (Converse) | `AWS_REGION`, optional `AWS_PROFILE`; credentials from the environment |

To run the tutor on a local model with [Ollama](https://ollama.com):

```bash
ollama pull llama3.2
```

```
TUTOR_MODEL=llama3.2
TUTOR_BASE_URL=http://localhost:11434/v1
TUTOR_REASONING_EFFORT=
```

From Docker, use `http://host.docker.internal:11434/v1`. More details (reasoning effort per provider, Bedrock regions) are in [docs/arquitectura.md](docs/arquitectura.md).

### A more natural voice

Aria speaks with Kokoro by default: it runs on your GPU and costs nothing. She can also use a [Chirp 3: HD](https://cloud.google.com/text-to-speech/pricing) voice from Google Cloud, which sounds more natural and makes each answer start about 0.4 s later:

1. In a Google Cloud project with billing on, enable the [Cloud Text-to-Speech API](https://console.cloud.google.com/apis/library/texttospeech.googleapis.com) and create an API key restricted to it.
2. In `.env`:

   ```
   TTS_PROVIDER=google
   GOOGLE_TTS_API_KEY=your-key
   GOOGLE_TTS_VOICE=en-US-Chirp3-HD-Leda
   ```

Kokoro stays loaded as the backup: it speaks when Google fails or takes more than 3 seconds. The first million characters a month are free (hundreds of calls), and Kokoro takes over at 900,000 (`GOOGLE_TTS_MONTHLY_CHARS`). The app only counts its own characters, so set a budget alert if you use the API elsewhere. The metrics page shows each voice's times and the characters used. To go back, set `TTS_PROVIDER=kokoro`. What Aria says is sent to Google; your voice isn't.

### Test calls

Benchmarks and browser sessions opened with `?test` (for example `http://localhost:8080/?test`) are saved and analyzed, but they never change your profile; the metrics page tags them *Test*. To mark older calls as tests and rebuild the profile from the real ones, use `scripts/profile_cleanup.py` (`list`, `mark-test`, `mark-real`, `rebuild`; it backs up the database first).

### Using it from your phone

The backend keeps running on your PC; your phone opens it as a web app. Safari only lets a page use the microphone over **HTTPS**, so `http://<your-pc-ip>:8080` loads but can't start a call. [Tailscale](https://tailscale.com) solves that: it gives your PC a valid certificate for a private `*.ts.net` name that only your own devices can reach, at home, on any other Wi-Fi or on mobile data. Nothing is published on the internet: the app has no login, so don't use Tailscale Funnel or a public tunnel for it.

**Once:**

1. Install Tailscale on the PC ([Windows](https://tailscale.com/download/windows)) and on the phone (App Store or Google Play), and sign in to the **same account** on both.
2. In the [admin console, DNS page](https://login.tailscale.com/admin/dns), turn on **MagicDNS** and **HTTPS Certificates**.

**Each time** (the `serve` setting survives reboots until you turn it off):

1. Start the stack (`docker compose ... up -d`, as above).
2. On the PC, in PowerShell from the repo folder:

   ```powershell
   .\scripts\serve-remote.ps1 up       # prints https://<pc-name>.<tailnet>.ts.net/
   .\scripts\serve-remote.ps1 status   # URL and whether the app answers
   .\scripts\serve-remote.ps1 down     # stop publishing
   ```

   If PowerShell refuses to run scripts, use `powershell -ExecutionPolicy Bypass -File .\scripts\serve-remote.ps1 up`.
3. On the phone, with Tailscale connected, open that URL. On an **iPhone**, tap *Share → Add to Home Screen*: Aria opens full screen, like an app.

Good to know:

- The PC must be on, with Docker running and Tailscale connected. If the phone's network blocks Tailscale's direct connection, traffic goes through Tailscale's relays: it still works, with more delay.
- Headphones are optional on an iPhone: its echo cancellation keeps Aria from hearing herself on the speaker.
- Locking the screen or switching apps pauses the call; *Continue call* picks it up where it stopped. If the connection drops, the app reconnects by itself and Aria welcomes you back. A paused call can be continued for 30 minutes (`RESUME_WINDOW_S`).
- On a phone, the call buttons sit at the bottom and the transcript is a sheet you pull up from below. A badge on the sheet tells you when a new correction arrives.
- The screen stays on during a call, and the speech model (about 6 MB) is downloaded once and kept on the phone.
- The installed app keeps its screens offline, but a call always needs the PC.
- The metrics page splits latency by where you called from (this PC, local network, Tailscale), with the network round trip of each call.
- **Without Tailscale** (local network only): serve nginx over HTTPS with a certificate from [mkcert](https://github.com/FiloSottile/mkcert) and install and trust mkcert's root CA on the phone (*Settings → General → About → Certificate Trust Settings* on iOS). It works at home only and takes more steps, so it isn't scripted here.

## Project structure

```
apps/
  api/   FastAPI · Python 3.11 · uv · SQLModel · ruff · mypy · pytest
    app/providers/   LLM, STT (faster-whisper) and TTS (Kokoro, Google Cloud)
    app/services/    tutor, sentence parser, LLM client, pricing, analyzer, fluency, profile
    app/ws/          WebSocket session (voice pipeline, barge-in), analysis and protocol
    app/prompts/     prompts in Markdown (tutor and one per mode, history summary, analyzer, goals, lesson plan, exercise grading)
    app/scenarios/   roleplay scenes in YAML (roles, goals, useful phrases, twists)
    app/lesson_skills.yaml   starter lessons: typical errors of Spanish speakers, for a learner with no data yet
    scripts/         tutor and voice benchmarks, STT, analyzer, roleplay and exercise-grading evaluation, profile cleanup
    eval/            analyzer evaluation set, providers to compare, roleplay scripts and judge, graded exercise answers
  web/   React 19 · Vite · TypeScript strict · Tailwind 4 · ESLint · Prettier · Vitest
    src/audio/       VAD, sentence player, PCM
    src/avatar/      pose state machine
    src/call/        call page and VoiceCall
    src/analysis/    corrections and call summary
    src/views/       /profile and /metrics (SVG charts, no chart library)
    src/design/      design tokens and shared components
docs/                architecture, phase log and README media
scripts/             serve-remote.ps1 (HTTPS on your tailnet, for the phone)
docker-compose.yml   docker-compose.gpu.yml (GPU for Whisper and Kokoro)
```

## Checks

The same checks run in CI (GitHub Actions) on every pull request. Tests use fake LLM, STT and TTS providers: they make no real calls, cost nothing and don't need the `speech` group.

```bash
# API
cd apps/api
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest

# Web
cd apps/web
npm run lint && npm run format:check && npm run typecheck && npm test && npm run build
```

## Phases

Built in phases following the [v1 plan](PLAN_V1.md) (in Spanish), one reviewed pull request each.

- [x] **0. Skeleton:** monorepo, Docker Compose, linters, CI, WebSocket echo.
- [x] **1. Text conversation:** `openai_compatible` provider (Gemini, Ollama), tutor with emotions, memory, cost and budget.
- [x] **1b. `anthropic` and `bedrock` providers.**
- [x] **2. Voice:** VAD, STT (faster-whisper), TTS (Kokoro), barge-in and latency metrics.
- [x] **3. Avatar:** pose state machine and the `/avatar-debug` page.
- [x] **4. Analysis and profile:** background analyzer, fluency, skill scores and call summary.
- [x] **5. Polish:** analyzer evaluation and provider comparison, profile and metrics pages, visual identity, final README and a fresh-clone check.

The [v2 plan](PLAN_V2.md) (in Spanish) adds call modes and the phone app:

- [x] **1. Remote access and installable app:** Tailscale HTTPS, web app manifest, icons, service worker for the app shell.
- [x] **2a. Calls that survive the phone:** pause in the background and continue, automatic reconnection, screen wake lock, audio unlock, latency by origin, speech model cached and compressed.
- [x] **2b. Mobile-first layout:** call buttons in thumb reach, transcript and corrections in a bottom sheet, a tab bar, and tables that become cards on a phone.
- [x] **3a. Call modes and roleplay:** mode selector, prompts per mode, 8 scenes with goals, hints and a roleplay summary.
- [x] **3b. Roleplay evaluation:** scripted runs of the 8 scenes, goal-tracking accuracy, a judge for staying in character, metrics by mode.
- [x] **3c. Roleplay levels:** A2, B1, B2 and C1 for every scene (3 to 6 goals), Aria's language, pace and hints by level.
- [x] **4a. Lessons:** a skill picked from your profile, warm-up, explanation with your own mistakes, 4 spoken exercises graded on the spot, spaced review.
- [x] **4b. Lesson evaluation:** a labeled set of exercise answers, the grader's accuracy, lesson progress in `/metrics` and review dates in the profile.
- [x] **5. Polish and release:** this README, demo recordings, latency by origin, first lesson results, a fresh-clone check and a privacy review.
- [x] **After the release: a more natural voice.** Google Cloud Chirp 3: HD, with Kokoro as the backup and a monthly character limit.

## License

The code is released under the [MIT License](LICENSE). The artwork of Aria (`apps/web/public/avatar/`, and the app icons made from it in `apps/web/public/icons/`) is not covered by it: all rights reserved.
