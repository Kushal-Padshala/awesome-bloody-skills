# Blood MCP Server SDK

A complete, pure-Blood, zero-`unsafe`, zero-FFI **Model Context Protocol (MCP) Server SDK** built with strict capability isolation.

Supports both protocol eras out of the box:
- **Stateless `2026-07-28`**: `server/discover`, self-describing `params._meta` envelopes (`io.modelcontextprotocol/protocolVersion`, `clientCapabilities`, `logLevel`), `UnsupportedProtocolVersionError` (`-32003`), `Mcp-Method`/`Mcp-Name` routing headers, `subscriptions/listen`, Multi Round-Trip Requests (`input_required` + `requestState`/`inputResponses`), and the `io.modelcontextprotocol/tasks` extension (`tasks/get`, `tasks/update`, `tasks/cancel`).
- **Legacy stateful `2024-11-05` – `2025-11-25`**: `initialize`/`notifications/initialized`, `ping`, `logging/setLevel`, `resources/subscribe`/`unsubscribe`, `tasks/list`, `tasks/result`, Streamable HTTP sessions (`Mcp-Session-Id`), `Last-Event-ID` SSE resumability, and client-facing `roots/list`, `sampling/createMessage` (with `tools` & `toolChoice`), and `elicitation/create` (form + URL modes).

## Packages

| Package | Capabilities | Purpose |
| --- | --- | --- |
| [`pkg/mcp`](pkg/mcp) | `[]` | Pure sans-I/O protocol constants, error types, full schema types, RFC 6570 URI templates, strict JSON codecs, JSON Schema validator + builder, pagination cursors, state/task/subscription stores, `Catalog`, `Server<H>`, `StdioFramer`, SSE `EventStore`, and `StreamableHttp<H>`. |
| [`pkg/mcp_stdio`](pkg/mcp_stdio) | `[.Stdio]` | Live newline-delimited stdio server runner (`serve` / `serve_with_max_frame`). Diagnostics write strictly to stderr; handles broken pipes cleanly. |
| [`pkg/mcp_http`](pkg/mcp_http) | `[.Net]` | Minimal-capability HTTP/1.1 + SSE server adapter on `std.sys.Net` (no external HTTP/TLS deps). Run behind a TLS-terminating reverse proxy for HTTPS. |
| [`examples/echo_server`](examples/echo_server) | `[.Stdio]` | Reference MCP server binary demonstrating tools (`outputSchema` + `structuredContent`), static & template resources, prompts, completions, logging, and tasks. |

## Install

In any Blood project (`blood` `v0.0.19`+):

```sh
blood pkg add github:ratnam1510/awesome-bloody-skills@main --path pkg/mcp
blood pkg add github:ratnam1510/awesome-bloody-skills@main --path pkg/mcp_stdio
# optional HTTP/1.1 + SSE adapter:
blood pkg add github:ratnam1510/awesome-bloody-skills@main --path pkg/mcp_http
```

## Quick start

```blood
let catalog = mcp.Catalog.new()
    .add_tool(
        mcp.Tool.new("echo", "Echo text")
            .with_input_schema(
                mcp.SchemaBuilder.object()
                    .string_prop("message", "Text to echo", true)
                    .no_additional_properties()
                    .build(),
            ),
    )
    .add_resource(
        mcp.Resource.new("mem://info", "info"),
        mcp.ResourceContent.text("mem://info", "hello", .Some("text/plain")),
    )
```

Implement `mcp.Handler` (delegating to `catalog.*` as shown in [`examples/echo_server/main.blood`](examples/echo_server/main.blood)), then serve over stdio or HTTP:

```blood
let config = catalog.to_config(mcp.Implementation.new("my-mcp", "0.1.0"))
let server = mcp.Server.new(config, my_handler)
mcp_stdio.serve(mut server)?
```

## Verification

```sh
blood load .
blood test
blood check
blood lint
blood build echo_server.main -o /tmp/echo-mcp
```
