# docs/

Reference documentation for the lm-based local LLM stack.

## Infrastructure

| Document | Contents |
|---|---|
| [architecture.html](architecture.html) | Full stack diagram: L0 ingress → L1 agent → L2 router → L3 local → L4 cloud |
| [local-llm-routing-architecture.md](local-llm-routing-architecture.md) | ClawRouter design, routing decisions, model tiers |
| [clawrouter-operations.md](clawrouter-operations.md) | Generating and validating `clawrouter.json`, provider status |
| [credentials.md](credentials.md) | API key env vars, direct vs. x402 proxy routing |
| [open-webui-local-server.md](open-webui-local-server.md) | Open WebUI setup, embedding backend config |
| [opencode-local-models.md](opencode-local-models.md) | OpenCode with dynamically discovered hot local models |
| [llama-cpp-latest-build.md](llama-cpp-latest-build.md) | Rebase and build latest llama.cpp with Metal and MTP support |
| [pi-local-model.md](pi-local-model.md) | Configure pi to use a local direct model (sampler proxy, thinking) |

## Serving Design

| Document | Contents |
|---|---|
| [serving/README.md](serving/README.md) | Index of the serving architecture planning docs |
| [serving/architecture-overview.md](serving/architecture-overview.md) | Target architecture for supervisor-managed multi-backend serving |
| [serving/edge-proxy-haproxy.md](serving/edge-proxy-haproxy.md) | HAProxy edge-proxy role in the serving stack |
| [serving/observability-architecture.md](serving/observability-architecture.md) | Vector + Prometheus observability design for serving |
| [serving/config-schema-v1.md](serving/config-schema-v1.md) | Initial serving policy and host capability schema design |
| [serving/lifecycle-sequences.md](serving/lifecycle-sequences.md) | Lifecycle flows for startup, apply, reload, drain, and stop |
| [serving/porting-map-v1.md](serving/porting-map-v1.md) | Migration map for moving control-plane responsibilities into Go |
| [serving/implementation-backlog-v1.md](serving/implementation-backlog-v1.md) | Concrete milestone and backlog plan for the serving migration |
| [serving/serve-manager-go-spec-v1.md](serving/serve-manager-go-spec-v1.md) | Concrete Go serve-manager specification for runtime management |
| [serving/supervisor-spec-v1.md](serving/supervisor-spec-v1.md) | Proposed operator surface and supervisor responsibilities |
| [serving/transitions-and-state.md](serving/transitions-and-state.md) | Generation lifecycle, runtime states, and transition model |
| [serving/host-topology.md](serving/host-topology.md) | Deployment model for Macs, H100 hosts, and future multi-host routing |
| [serving/hot-models.md](serving/hot-models.md) | How the stack decides which models are routable, and how clients discover them dynamically |
| [serving/tmux-service-setup.md](serving/tmux-service-setup.md) | tmux service sets behind `./up`: what starts, and how the lifecycle works |

## Models

| Document | Contents |
|---|---|
| [model-card-index.md](model-card-index.md) | Index of all sidecar-registered models |
| [qwen-run-stats.md](qwen-run-stats.md) | Observed runtime stats for Qwen models |
| [research/reports/](research/reports/) | Model-selection research: most capable model for a 128 GB Mac, best small PDF parser |
| [research/notes/](research/notes/) | Sources and benchmark notes behind those reports |
| [ouro-research.md](ouro-research.md) | FlashLoop investigation, Ouro inference options, and retained research alternatives |
| [flashloop-mlx.md](flashloop-mlx.md) | Experimental MLX cache implementation, parity checks, measurements, and remaining work |
| [qwen3-tts.md](qwen3-tts.md) | Qwen3-TTS speech models on Apple Silicon: slugs, voices, and the Pi speech tools |
| [qwen3-coder-next-q6k-local-model-card.md](qwen3-coder-next-q6k-local-model-card.md) | Local model card for the Qwen3-Coder-Next Q6_K artifact |

## Voice and Jobs

| Document | Contents |
|---|---|
| [job-service.md](job-service.md) | Durable local job queue: task lifecycle, progress contract, and the Pi tools |
| [voice-job-service.md](voice-job-service.md) | Managed voice job service: loopback HTTP API, SQLite index, and token |
| [voice-workbench.md](voice-workbench.md) | Pi video-to-voice workbench: pipeline, voices, and tool usage |

## llama-server

| Document | Contents |
|---|---|
| [llama-server-cache-architecture-explainer.md](llama-server-cache-architecture-explainer.md) | KV cache, prompt caching, context management |
| [llama-server-stats-faq.md](llama-server-stats-faq.md) | Stats endpoint fields, interpreting metrics |

## Embeddings and Retrieval — Foundations

| Document | Contents |
|---|---|
| [foundations-what-is-an-embedding.md](foundations-what-is-an-embedding.md) | What embeddings are, training objectives, vector spaces, bi-encoder vs cross-encoder, pooling |
| [tokenization.md](tokenization.md) | BPE, WordPiece, token vs character counts, model limits, practical counting |
| [chunking-strategies.md](chunking-strategies.md) | Fixed-size, sentence-boundary, semantic, structure-aware, parent-child, overlap tradeoffs |
| [rag-pipeline.md](rag-pipeline.md) | Complete indexing and query pipeline, context assembly, prompt construction, failure modes |

## Embeddings and Retrieval — Concepts

| Document | Contents |
|---|---|
| [embedding-model-selection.md](embedding-model-selection.md) | Model recommendation, RTEB re-evaluation, shortlist, summary table |
| [embedding-concepts.md](embedding-concepts.md) | MTEB / RTEB benchmark explainers, metrics (nDCG, MAP), query instructions, llama-embedding internals |
| [retrieval-concepts.md](retrieval-concepts.md) | Retrieval architectures (dense / sparse / ColBERT), ANN (HNSW / PQ / IVFFlat), ranking vs re-ranking, BM25, RRF, L2, elbow cutoff, SPO |
| [retrieval-backends.md](retrieval-backends.md) | memvid deep analysis, backend comparison (Qdrant / LanceDB / MongoDB / pgvector), decision guide |

## APIs

| Document | Contents |
|---|---|
| [openai-api-explainer.md](openai-api-explainer.md) | OpenAI-compatible endpoints: chat completions, embeddings, streaming, tools |

## Reference

| Document | Contents |
|---|---|
| [glossary.md](glossary.md) | Definitions for all terms used across the embedding and retrieval docs |
