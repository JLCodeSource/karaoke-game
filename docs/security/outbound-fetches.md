# Outbound fetches: audit

Bead `karaoke-security-outbound-fetches`, part of the security sweep (`karaoke-security-sweep`).
Goal: nothing a caller sends can make the server fetch from a host it didn't mean to, or fetch too much, too slowly or
through too many redirects. Every rule below has a test in `karaoke_app/tests/test_security_outbound.py`
(mock transport, invented hosts, no network).

## Every outbound HTTP call in `karaoke_app`

There are exactly two call sites, both in `lookups.py`, and both go through `safe_get`. Nothing else in `karaoke_app`
opens an HTTP connection: the other clients (MinIO, Redpanda, Postgres) are not HTTP fetches of caller-chosen URLs.

| Call | Host | Triggered by | URL parts from a caller | URL parts from a third party |
| --- | --- | --- | --- | --- |
| LRCLIB search (`find_lyrics`, `https://lrclib.net/api/search`) | `lrclib.net` | `POST /api/v1/songs` with no lyrics file (background); `POST /api/v1/songs/{id}/lrclib-words` (API key); `POST /api/v1/lyrics/backfill` (API key); `POST /api/v1/music/enrich` | query string only: `track_name`, `artist_name`, taken from the song's manifest or the music file's tags, URL-encoded by httpx | none |
| MusicBrainz recording search (`find_cover`, `https://musicbrainz.org/ws/2/recording`) | `musicbrainz.org` | `POST /api/v1/music/enrich` (a file with no cover art) | query string only: a quoted, escaped Lucene phrase of the file's title, artist and album | none |
| Cover Art Archive (`find_cover`, `https://coverartarchive.org/release/{release}/front-250`) | `coverartarchive.org`, then wherever it redirects (in practice `archive.org` and `*.archive.org`) | the same enrich call | `{release}` is a release id taken from the MusicBrainz **response**, not from the caller | the release id, and every redirect `Location` |
| AcoustID lookup (`find_fingerprint_candidates`, `https://api.acoustid.org/v2/lookup`) | `acoustid.org` | `GET /api/v1/music/files/{id}/names` (a host; only when an AcoustID key is set on the Admin page or in `ACOUSTID_KEY`) | query string only: the application key, the audio fingerprint made by `fpcalc` and its duration. Never the file, its path or its tags | none |
| MusicBrainz recording by id (`https://musicbrainz.org/ws/2/recording/{id}`) | `musicbrainz.org` | the same names call | `{id}` is a recording id taken from the AcoustID **response** and checked against `[A-Za-z0-9-]{1,64}` | none |
| "found art" (`GET /api/v1/music/found-art`) | none | the browser | none: it serves the bytes an earlier enrich call kept in memory, and fetches nothing | none |

No route accepts a URL. The host and path of every request are constants in `lookups.py`; callers only influence
the search text, and only third-party responses (a release id, a redirect) influence anything else.
`ENRICH_ONLINE=0` switches all of these off.

## Rules, as enforced by `safe_get`

| Rule | Value | Test |
| --- | --- | --- |
| Scheme | `https` only; no credentials in the URL (`user@host`); port 443 only | `test_a_url_off_the_allow_list_is_refused_before_any_request` |
| Hosts | allow-list `lrclib.net`, `musicbrainz.org`, `coverartarchive.org`, `archive.org`, `acoustid.org` and their subdomains. Matching is by whole label, so `lrclib.net.evil.example` and `notarchive.org` fail | same, and `test_allow_listed_hosts_are_fetched` |
| Private addresses | an allow-list of names cannot match an IP literal or `localhost`, so `127.0.0.0/8`, `10/8`, `172.16/12`, `192.168/16`, `169.254/16` (cloud metadata), `::1` and `fc00::/7` are refused as the first URL and as a redirect target | same, and `test_a_redirect_into_a_private_or_unlisted_host_is_not_followed` |
| Redirects | followed by `safe_get`, not by the HTTP client (clients are built with `follow_redirects=False`, and `safe_get` passes it per request). At most `MAX_REDIRECTS` = 3. Every hop is checked like the first URL **before** it is requested. Relative `Location` values are resolved first | `test_redirects_are_capped`, `test_a_chain_of_exactly_the_cap_still_arrives`, `test_a_redirect_to_another_allowed_host_is_followed` |
| Size | at most `MAX_BODY_BYTES` = 5 MiB, counted after decompression; a declared length over it is refused before reading, and a streamed body is cut at the cap without reading the rest | `test_a_body_over_the_cap_is_cut_off_without_reading_the_rest`, `test_a_declared_length_over_the_cap_is_refused_up_front`, `test_a_body_exactly_at_the_cap_is_read` |
| Time | each request has a 15 s timeout (connect/read), and one `safe_get` (all hops and the whole body) must finish within `DEADLINE_SECONDS` = 30 s, so a server dribbling bytes cannot hold a connection | `test_a_slow_body_is_cut_off_at_the_deadline` |
| Failure | a refused or cut-off fetch raises `OutboundBlocked` (an `httpx.HTTPError`), which the lookups already log and treat as "nothing found" | `test_a_lookup_whose_answer_is_over_the_cap_finds_nothing` |
| Rate | at most one MusicBrainz request a second (`RateLimiter`), and one retry after a short `Retry-After` | `test_lookups.py` |
| User-Agent | `karaoke-game/0.1 (self-hosted karaoke app)`: names the app, no email, account or host. `ENRICH_USER_AGENT` replaces it, for an operator who wants to give MusicBrainz a contact | `test_the_default_user_agent_names_the_app_and_carries_no_personal_details`, `test_every_request_sends_that_user_agent` |

## What was found and what changed

| # | Finding | Fix |
| --- | --- | --- |
| 1 | Both HTTP clients were built with `follow_redirects=True`, so a redirect from a cover-art host could send the server to any address, internal ones included. | Redirects handled in `safe_get`, capped, each hop checked against the allow-list. |
| 2 | Nothing checked the host of a request. | Allow-list in `safe_get`. |
| 3 | Nothing limited the size of an answer: `response.content` read it whole. | 5 MiB cap, streamed. |
| 4 | Only the 15 s per-read timeout applied, so a slow trickle could hold a lookup open for good. | 30 s overall deadline. |
| 5 | The default User-Agent carried the owner's GitHub account. | Generic default. |

## Not covered, and why

- **DNS rebinding.** A hostname on the list resolves through the system resolver, and the check is on the name, not the
  resolved address. The names are the three public services and `archive.org`; a rebinding attack would need control of
  those zones. Pinning resolved addresses would need a custom transport and is raised as a follow-up bead if wanted.
- **`karaoke_app/music_routes.py`'s enricher used a client built with `follow_redirects=True`.** `safe_get` overrides it
  per request, so it was safe, but the default said the opposite. The enricher now uses the same client as everything
  else (`deps.get_lookup_client`, `follow_redirects=False`), pinned by
  `test_the_music_routes_enricher_client_does_not_follow_redirects_by_itself`.
- Services other than `karaoke_app` (`separation_service`, `notes_service`) were not part of this audit; the only HTTP
  client outside `karaoke_app` is `shared/utils/schema_registry.py`, which talks to the Redpanda schema registry named in
  configuration, not to a caller-chosen URL.
