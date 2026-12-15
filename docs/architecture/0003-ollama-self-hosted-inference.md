# ADR 0003: Ollama and self-hosted AI inference

## Context

Business documents and customer questions should not have to be sent to a
third-party model provider, and per-token costs should be avoidable.

## Decision

Run embedding and generation models locally through Ollama. Ollama is reachable
only by this service and is never exposed to the internet.

## Alternatives considered

- **Hosted model APIs:** better quality and no hardware, but data leaves our control
  and costs scale with use.
- **vLLM or Text Generation Inference:** higher throughput, but more demanding to
  set up and tied to suitable GPUs.
- **Loading models inside the API process:** couples model memory and crashes to the
  API and prevents separate scaling.

## Trade-offs

Privacy and predictable cost in exchange for hardware limits: latency, concurrency
and model quality depend on the machines available.

## Consequences

The service needs timeouts, back-pressure and honest readiness reporting once it
depends on Ollama. Additional machines may later serve inference. Each model has its
own license, which must be reviewed before it is recommended.

## Implementation status

The API includes an Ollama client for non-streaming chat. Supply the server
and model separately. [ADR 0009](0009-hosted-development.md) allows hosted
development and retains Ollama as a local option.
