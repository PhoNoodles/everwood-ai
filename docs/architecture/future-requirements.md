# Future requirements

These are long-term targets. Check [implementation status](README.md) for
which portions the current local MVP covers.

## Multi-tenancy

- One shared AI backend serves multiple businesses.
- Each business has its own knowledge bases.
- Document retrieval is scoped to a tenant.
- The database enforces tenant isolation.
- Authorization is decided on the server.
- Public and private document access are separate.
- No data leaks between tenants.
- Conversation history and usage limits are scoped to a tenant.

## Document ingestion

1. Accept an authorized upload.
2. Store the original in Supabase Storage.
3. Create a persistent processing job.
4. Extract the text.
5. Clean and normalize it.
6. Split it into chunks.
7. Generate embeddings with the selected provider under [ADR 0009](0009-hosted-development.md).
8. Store chunks and embeddings in pgvector.
9. Mark the document as processed.
10. Allow an authorized user to publish it to the chatbot.

Ingestion must support retries, idempotency, document versioning, cancellation and
recovery after a server restart.

## Question answering

1. Receive a customer question.
2. Resolve the chatbot and the business knowledge base it is authorized to use.
3. Embed the question.
4. Retrieve relevant chunks that the request is authorized to see.
5. Assess whether they are relevant enough.
6. Build a grounded prompt.
7. Generate an answer with the independently selected generation provider.
8. Stream it to the customer.
9. Cite sources where appropriate.
10. Refuse, or give a safe fallback, when the evidence is insufficient.

## Model portability and scaling

- Replaceable embedding and generation models
- Tracking of provider, model revision, output dimensions and preprocessing per vector
- Background re-embedding with validation, safe cutover and rollback
- Possible migration to a dedicated vector database
- Multiple inference workers, with health-based routing and automatic failover
- Independent scaling of ingestion and generation

## Integration

- Applications call this service over authenticated HTTPS, with service
  authentication. A Next.js backend connecting through Cloudflare Tunnel is one
  optional example.
- Failure of this service must not affect the calling application's other
  functions.
