# AgentDesk architecture

AgentDesk is a local/demo-oriented support-operations reference implementation. The diagram distinguishes implemented components, deterministic demo adapters, configured external providers, and unimplemented extension points.

```mermaid
flowchart LR
    operator["Trusted operator browser<br/>React 19 + Vite<br/>shared bearer token"]
    webhook["External webhook caller<br/>HMAC-SHA256"]

    subgraph api["FastAPI API"]
        operator_routes["Operator REST + fetch-based SSE<br/>bearer-protected"]
        webhook_route["Webhook intake<br/>separate HMAC boundary"]
        replay_api["Replay API<br/>immediate-parent child reservation"]
    end

    subgraph pipeline["Explicit agent pipeline"]
        classify[Classify]
        plan[Plan]
        tool_observe["Tool / observe loop"]
        draft[Draft]
        validate["Validate / policy"]
        confidence[Confidence]
        route["Route<br/>auto-resolution state or human review"]

        classify --> plan --> tool_observe --> plan
        plan --> draft --> validate --> confidence --> route
    end

    subgraph tools["Tools and providers"]
        openai["OpenAI chat + embeddings<br/>external configured provider"]
        chroma["ChromaDB<br/>implemented KB vector index"]
        crm["CRM lookup<br/>deterministic demo adapter"]
        orders["Order lookup<br/>deterministic demo adapter"]
    end

    subgraph persistence["PostgreSQL 15 operational source of truth"]
        pg["Tickets · conversations · agent steps<br/>tool calls · policy violations · escalations<br/>KB metadata/chunks · replay lineage<br/>active-replay uniqueness constraint"]
    end

    subgraph events["Process-local events"]
        bus["In-process EventBus<br/>single-worker · non-durable"]
    end

    subgraph extensions["Not implemented / extension points"]
        live_crm[Live CRM]
        live_billing[Live billing]
        helpdesk[Helpdesk]
        delivery[Outbound response delivery]
    end

    operator -->|Bearer REST| operator_routes
    operator -->|Bearer fetch stream| operator_routes
    operator_routes --> pipeline
    webhook -->|Signed raw body| webhook_route --> pipeline
    operator_routes --> replay_api --> pipeline

    pipeline <--> pg
    replay_api -->|lineage + per-execution model| pg
    tool_observe --> openai
    tool_observe --> chroma
    tool_observe --> crm
    tool_observe --> orders
    chroma <--> openai
    chroma -. vector index paired with KB metadata .-> pg
    pipeline --> bus -->|SSE| operator

    crm -. replaceable boundary .-> live_crm
    orders -. replaceable boundary .-> live_billing
    route -. future connector .-> helpdesk
    route -. future connector .-> delivery

    classDef implemented fill:#e8f5e9,stroke:#2e7d32,color:#111;
    classDef demo fill:#fff3e0,stroke:#ef6c00,color:#111;
    classDef provider fill:#e3f2fd,stroke:#1565c0,color:#111;
    classDef missing fill:#f5f5f5,stroke:#757575,color:#333,stroke-dasharray: 5 5;

    class operator,operator_routes,webhook_route,replay_api,classify,plan,tool_observe,draft,validate,confidence,route,chroma,pg,bus implemented;
    class crm,orders demo;
    class webhook,openai provider;
    class live_crm,live_billing,helpdesk,delivery missing;
```

## Legend

- **Implemented:** application components present in this repository.
- **Deterministic demo adapter:** fictional in-repository fixture used to demonstrate tool dispatch without a live business system.
- **External configured provider:** outside service called only when credentials and connectivity are configured.
- **Not implemented / extension point:** boundary shown for clarity; no working connector is claimed.

## Trust and execution boundaries

The operator UI sends one shared bearer token with REST and fetch-based SSE requests. Vite embeds that value in the browser bundle, so this boundary is limited to a trusted local/operator context and is not multi-user authentication or RBAC. Webhook intake is independent and verifies an HMAC-SHA256 signature over the raw request body.

The backend executes agent and replay work in process. The event bus is an in-memory singleton intended for a single worker; events are neither durable nor shared across processes. Replay reservations and traces are durable in PostgreSQL, but stale running work after process loss requires operational recovery.

## Persistence and replay

PostgreSQL stores operational records and immediate-parent replay lineage. A partial unique index arbitrates competing active replay reservations for the same ticket. Optional model selection is stored on the replay conversation and passed to that execution without mutating global settings.

ChromaDB contains the vector index used for KB retrieval. PostgreSQL retains the KB document/chunk records; the two systems do not form a general distributed transaction.

## Delivery boundary

An `autonomous_send` decision means that AgentDesk routed a draft to its internal auto-resolution state. The repository does not transmit that draft to a customer, email provider, helpdesk, CRM, or billing platform.
