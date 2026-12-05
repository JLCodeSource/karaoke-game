# MCP server

An [MCP](https://modelcontextprotocol.io) server, built with FastMCP, that lets an AI assistant browse the karaoke game.
It is a thin client over the game's HTTP API: every tool is a request to that API, made with an API key, and the server
never touches the database. The API's own checks and rate limits apply to it like to any other client.
To connect an assistant, see [Quick start](#quick-start).

## Read-only tools (every scope)

| Tool | HTTP API call | What it gives |
| --- | --- | --- |
| `search_songs` | `GET /api/v1/songs` | One page of the catalog (text search, `limit`, `offset`) and how many songs match |
| `song_details` | `GET /songs/{id}` | Title, artist, lyric lines as text, lyrics status, number of melody notes, vocals and cover |
| `song_status` | `GET /songs/{id}/status` | Where the song is in processing, stage by stage |
| `get_queue` | `GET /api/v1/queue` | The shared singing queue: the current turn and the waiting turns |
| `pipeline_status` | `GET /api/v1/songs?status=...` | How many songs are queued, processing, completed and failed |
| `list_phone_rooms` | `GET /api/v1/phone/rooms` | The open phone rooms: code, age, time left, and whether the player and a phone are connected. Never a token or resume secret |

Failures come back as short tool errors (song not found, still processing, key refused, API unreachable) without the
API's internal URL or messages.

## Action tools and scopes

The server sends the API key, which the game accepts on every managing route. So the server itself narrows what an
assistant may do. It offers only the action tools of the scopes named in `KARAOKE_MCP_SCOPES` (comma separated).
Unset, it is read-only. An unknown scope stops it at startup.

Every action calls the route that does it, so that route's own guards decide:
- the origin check and rate limits on the queue
- `require_host` on import, which writes every import to the host audit log

A route's refusal ("Song is not ready to sing", "No such turn") comes back as the tool's error.

| Scope | Tool | HTTP API call | MCP hints |
| --- | --- | --- | --- |
| `queue` | `queue_song` | `POST /api/v1/queue` | changes the game |
| `queue` | `next_turn` | `POST /api/v1/queue/next` | destructive: ends the turn being sung |
| `queue` | `move_turn` | `POST /api/v1/queue/{entry_id}/move` | changes the game |
| `queue` | `remove_turn` | `DELETE /api/v1/queue/{entry_id}` | destructive, idempotent |
| `admin` | `list_music_folder` | `GET /api/v1/music` | read-only |
| `admin` | `look_up_song` | `POST /api/v1/music/enrich` | idempotent, open world (asks LRCLIB and MusicBrainz) |
| `admin` | `import_songs` | `POST /api/v1/music/import` | idempotent (a file already imported is `already_there`) |

## Resources

An assistant can load these as context. All of them are JSON.

| Resource | HTTP API call | What it holds |
| --- | --- | --- |
| `karaoke://songs` | `GET /api/v1/songs?sort=title` (paged, 200 at a time) | Every song, by title, with the total |
| `karaoke://queue` | `GET /api/v1/queue` | The shared singing queue |
| `karaoke://songs/{song_id}/lyrics` | `GET /songs/{id}` | Lyric lines, timed on the recording's clock when they are timed |
| `karaoke://songs/{song_id}/notes` | `GET /api/v1/songs/{id}/melody` | The melody notes scored against (the corrected copy if there is one) |

A `song_id` that isn't a song id is refused before any request is made.

## Quick start

The server runs two ways. Pick one:

- **stdio:** your MCP client starts the server on the same machine. Nothing listens on the network.
- **HTTP:** the server runs as a compose service, and clients on the LAN reach it through Caddy at
  `https://<host>:HTTPS_PORT/mcp`.

Either way, first decide what the assistant may do (`KARAOKE_MCP_SCOPES`, below). Read
[the security note](../docs/security/mcp-server.md) before you add `admin`.

### Settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `KARAOKE_API_KEY` | (required) | The game's API key, which the server sends as `X-API-Key` |
| `KARAOKE_API_URL` | `http://localhost:8000` | Where the game's HTTP API is (compose sets `http://karaoke-app:5000`) |
| `KARAOKE_MCP_SCOPES` | (none: read-only) | The action scopes to offer: `queue`, `admin` or `queue,admin` |
| `KARAOKE_MCP_TRANSPORT` | `stdio` | `stdio`, or `http` (compose sets it) |
| `KARAOKE_MCP_TOKEN` | (required on HTTP) | The bearer token HTTP clients must send. Without it the HTTP server won't start |
| `KARAOKE_MCP_PORT` | `8000` | The HTTP port inside the container. Caddy is the only way in |

### stdio: an assistant on the game's machine

```bash
cd mcp_service && uv sync
```

Then add the server to your MCP client's configuration. Most clients take a block like this:

```json
{
  "mcpServers": {
    "karaoke": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/karaoke-game/mcp_service", "python", "main.py"],
      "env": { "KARAOKE_API_KEY": "<the key from .env>", "KARAOKE_MCP_SCOPES": "queue" }
    }
  }
}
```

Leave out `KARAOKE_MCP_SCOPES` for a read-only assistant. To try it by hand, run
`KARAOKE_API_KEY=... uv run python main.py` and send JSON-RPC on stdin.

### HTTP: an assistant elsewhere on the LAN

1. In `.env`, set `KARAOKE_MCP_TOKEN` (`openssl rand -hex 24`), and `KARAOKE_MCP_SCOPES` if you want actions.
   `KARAOKE_HOST` and the rest of the HTTPS setup are in [docs/https.md](../docs/https.md).
2. Start the stack with both profiles:

   ```bash
   docker compose --profile https --profile mcp up -d
   ```

   `mcp-service` publishes no port. Caddy sends `https://<host>:HTTPS_PORT/mcp` to it, under the same TLS, content
   security policy and headers as the game. `docker compose ps` shows the service as `healthy` once it answers.
3. Point the client at the URL with the token as a bearer token. For example, in Claude Code:

   ```bash
   claude mcp add --transport http karaoke https://192.0.2.50:8443/mcp --header "Authorization: Bearer <token>"
   ```

   Or in a client's JSON configuration:

   ```json
   { "mcpServers": { "karaoke": { "type": "http", "url": "https://192.0.2.50:8443/mcp",
       "headers": { "Authorization": "Bearer <token>" } } } }
   ```

   The client's machine must trust Caddy's certificate. With Caddy's own authority (`CADDY_TLS=internal`), install its
   root certificate as [docs/https.md](../docs/https.md) describes for phones.

The HTTP server is stateless and answers in plain JSON. Each request stands alone, so there is no session to keep.
A request without the token, or with a wrong one, gets `401`.

## Tests

`uv run pytest` runs FastMCP's in-memory client against the server, with a fake of the HTTP API
(`tests/fake_api.py`, on `httpx.MockTransport`). `scripts/test-changed.sh` runs them, with mypy and the coverage gate,
whenever `mcp_service/` changes.
