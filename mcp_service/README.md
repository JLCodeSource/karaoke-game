# MCP server

An [MCP](https://modelcontextprotocol.io) server, built with FastMCP, that lets an AI assistant browse the karaoke game.
It is a thin client over the game's HTTP API: every tool is a request to that API, made with an API key, and the server
never touches the database. The API's own checks and rate limits apply to it like to any other client.

## Tools (read-only)

| Tool | HTTP API call | What it gives |
| --- | --- | --- |
| `search_songs` | `GET /api/v1/songs` | One page of the catalog (text search, `limit`, `offset`) and how many songs match |
| `song_details` | `GET /songs/{id}` | Title, artist, lyric lines as text, lyrics status, number of melody notes, vocals and cover |
| `song_status` | `GET /songs/{id}/status` | Where the song is in processing, stage by stage |
| `get_queue` | `GET /api/v1/queue` | The shared singing queue: the current turn and the waiting turns |

Failures come back as short tool errors (song not found, still processing, key refused, API unreachable) without the
API's internal URL or messages.

## Resources

An assistant can load these as context. All of them are JSON.

| Resource | HTTP API call | What it holds |
| --- | --- | --- |
| `karaoke://songs` | `GET /api/v1/songs?sort=title` (paged, 200 at a time) | Every song, by title, with the total |
| `karaoke://queue` | `GET /api/v1/queue` | The shared singing queue |
| `karaoke://songs/{song_id}/lyrics` | `GET /songs/{id}` | Lyric lines, timed on the recording's clock when they are timed |
| `karaoke://songs/{song_id}/notes` | `GET /api/v1/songs/{id}/melody` | The melody notes scored against (the corrected copy if there is one) |

A `song_id` that isn't a song id is refused before any request is made.

## Running it on stdio

| Variable | Default | Meaning |
| --- | --- | --- |
| `KARAOKE_API_KEY` | (required) | The API key the server sends as `X-API-Key` |
| `KARAOKE_API_URL` | `http://localhost:8000` | Where the game's HTTP API is |

```bash
cd mcp_service && uv sync && KARAOKE_API_KEY=... uv run python main.py
```

An MCP client starts it as a stdio server with that command (and those variables) in its configuration.

## Tests

`uv run pytest` runs FastMCP's in-memory client against the server, with a fake of the HTTP API
(`tests/fake_api.py`, on `httpx.MockTransport`). `scripts/test-changed.sh` runs them, with mypy and the coverage gate,
whenever `mcp_service/` changes.
