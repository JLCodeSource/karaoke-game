# The MCP server: what an assistant can do, and with which key

The MCP server (`mcp_service/`, set-up in its [README](../../mcp_service/README.md)) lets an AI assistant use the game.
It is a client of the game's HTTP API. It never touches the database or the object store, so an assistant can only do
what the API lets the server's own key do. Within that, the server narrows things down.

## Two secrets, two jobs

| Secret | Who holds it | What it opens |
| --- | --- | --- |
| `KARAOKE_API_KEY` | the MCP server only (its container's environment, or the stdio client's configuration) | every **host-or-key** route of the API ([api-auth.md](api-auth.md)): ingest, reprocessing, lyrics and melody edits, import from the music folder, the phone rooms listing |
| `KARAOKE_MCP_TOKEN` | each MCP client on HTTP | the MCP endpoint, and through it **only the tools the server offers** (`KARAOKE_MCP_SCOPES`) |

The assistant never sees the API key. With the token it can call tools, but it can't send its own requests to the
API, so a read-only server stays read-only whatever the assistant asks for. Anyone who has the API key itself can do
everything in the first row, with or without MCP. Keep `.env` private.

On stdio nothing listens on the network: the client that starts the server is the only one that can use it, and no
token is involved. On HTTP the token is required. The server refuses to start without one, and compares tokens in
constant time. The server publishes no port, so Caddy's TLS is the only way in, and it carries the game's content
security policy and headers. Treat the token like a password: anyone on the LAN who has it gets the server's tools.

## What each tool can do

The tool's scope decides whether the server offers it at all (`KARAOKE_MCP_SCOPES`, comma separated). The route's own
guard decides whether the API accepts the call. A refusal comes back as the tool's error.

| Scope | Tool | What it can do | Route and guard |
| --- | --- | --- | --- |
| (always) | `search_songs`, `song_details`, `song_status`, `pipeline_status`, `get_queue` | Read the catalog, a song's lyrics and status, and the queue: what every screen at the party already shows | open GET routes |
| (always) | `list_phone_rooms` | See which phone rooms are open, how old they are and whether a phone is connected. No room's tokens or resume secret: it can't join or take over a room | `GET /api/v1/phone/rooms`: host-or-key (a read, so not audited) |
| (always) | resources `karaoke://songs`, `karaoke://queue`, `…/lyrics`, `…/notes` | The same data, as context | open GET routes |
| `queue` | `queue_song` | Add a song to the shared queue | `POST /api/v1/queue`: same-origin (a request not from a page passes), rate limit `RATE_LIMIT_QUEUE` |
| `queue` | `next_turn` | End the turn being sung and start the next. **Destructive**: whoever is singing is cut off | `POST /api/v1/queue/next`: same-origin, rate limit |
| `queue` | `move_turn`, `remove_turn` | Move or remove **a turn the server queued itself** since it started (it keeps the guest cookie the queue gives it, as a phone's browser does). The API key does not make it a host on the queue, so other people's turns answer 403 | `…/queue/{id}/move`, `DELETE …/queue/{id}`: same-origin, owner or host ([hosts.md](hosts.md#the-queue-guests-and-hosts)) |
| `admin` | `list_music_folder` | List the file names in the music folder | `GET /api/v1/music`: open |
| `admin` | `look_up_song` | Look a song up online (LRCLIB and MusicBrainz): this sends its title and artist off the machine | `POST /api/v1/music/enrich` ([outbound-fetches.md](outbound-fetches.md)) |
| `admin` | `import_songs` | Put files from the music folder into the catalog and queue their separation: GPU time and disk, but only files already in the folder | `POST /api/v1/music/import`: host-or-key, written to the host audit log |

So:

- **No scopes (the default):** the assistant can only read what the party can already see, and which phone rooms
  are open.
- **`queue`:** it can change the queue like a guest at the party, plus `next_turn`, which a guest can also do from any
  screen. Every queue change is rate limited like a phone's.
- **`admin`:** it can make the game fetch from the internet and spend GPU time on imports. Offer it only to an
  assistant you would trust with the host's import page.

No tool uploads, deletes or edits songs, and none touches accounts or sessions, or opens, joins or closes a phone room. A tool that did would
need the API key's other routes, and none is offered.

## What the server doesn't hide

- A tool error carries the route's own refusal text ("Song is not ready to sing", "No such turn"). Other failures
  carry only the HTTP status, never the API's URL or internal messages.
- Rate limits are counted per caller address. Every request through MCP comes from the MCP server, so all its
  assistants share one allowance.
- An import through MCP is logged under the API key in the host audit log ([hosts.md](hosts.md)), not under a person.
