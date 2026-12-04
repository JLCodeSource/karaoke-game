# Dead code

A dead-code scan of the Python services, `shared/`, `utils/`, `scripts/` and the player, run on 2026-12-04 against
`dev` at `3086a69` (bead `karaoke-quality-dead-code`). This file covers what was removed, what was left and why, and
what is still uncertain.

## How to run it

```bash
# Python. FastAPI routes, MCP tools and validators are registered by decorators, which vulture cannot follow.
# The symlinked shared/ copies inside each service are left out so shared/ is counted once.
uvx vulture@2.14 karaoke_app notes_service separation_service mcp_service shared utils scripts \
  --exclude '*/tests/*,*/.venv/*,*/migrations/*,*/shared/testing/*,karaoke_app/shared,notes_service/shared,separation_service/shared' \
  --ignore-decorators '@router.*,@app.*,@mcp.*,@*.websocket,@field_validator,@model_validator,@override,@abstractmethod' \
  --ignore-names 'model_config,dialect,impl,cache_ok,process_bind_param,process_result_value' \
  --min-confidence 60
```

- Every name vulture reports then gets a `git grep -w` across the whole repo, tests and docs included. A name found
  only in its own tests is a candidate.
- **TypeScript:** knip 5.70.2 in `frontend/`. The player has no knip setup, so this ran from a throwaway config with
  these entries: the nine page modules the HTML loads (`js/app.ts`, `js/entry.ts`, `js/*-page.ts`), `services/*.ts`
  (the AudioWorklets), `tests/*.test.ts` and `e2e/*.mjs`. The project is `js/**/*.ts` and `services/**/*.ts`.
  - Run knip on a clean tree. After `npm test`, tsc's `.js` output sits beside each `.ts`, knip resolves imports to
    it, and every `.ts` then looks unused.

## What vulture reports and why most of it is not dead

The first run, without the decorator and name ignores, listed about 230 names. Almost all of them are in use:

- **Routes and MCP tools** (`@router.get`, `@app.post`, `@mcp.tool`, `@mcp.resource`, the phone room's WebSocket):
  about 110 functions. FastAPI and the MCP server call them.
- **Pydantic and dataclass fields, and TypedDict keys:** about 90 names (`melody_notes`, `qr_svg`, `excerpt_start`,
  and so on). They are serialised, not read by name.
- **Framework hooks:** SQLAlchemy `TypeDecorator` (`impl`, `cache_ok`, `process_bind_param`, the `dialect` argument),
  pydantic `model_config` and validators, and `uvicorn` settings.
- **Abstract interfaces:** the arguments of `BaseProducer.send` and friends.
- `FutureRecordMetadata` in `shared/utils/redpanda.py` is used in a string annotation.

## Removed

Each removal is one red/green/refactor cycle. The red test asserts that the name is gone, so it can't come back
unnoticed.

| What | Where | Why it was dead |
| --- | --- | --- |
| `separate_vocals`, `_convert_wav_to_mp3`, `_get_separator` (104 lines) and the tests that only exercised them (`test_separation.py` and about 300 more test lines) | `separation_service/separation_service.py` | Deprecated: each call warned. The service separates through `StemSeparator`, which also honours `FORCE_CPU_MODE`. Only their own tests called them. |
| `extract_melody` and `extract_melody_standalone` (48 lines) and their two tests | `notes_service/notes_service.py` | Only their own tests called them. `extract_melody` was also wrong: it passed its output path as the bucket and always returned `[]` (pf-4m2). |
| `get_cluster_info`, `get_topic_info`, `send_messages_batch`, `_describe_cluster`, `_cluster_metadata_fallback`, and the `ClusterInfo`, `BrokerInfo`, `TopicInfo` and `PartitionInfo` types (121 lines) | `shared/utils/redpanda.py` | Only their own tests called them. The cluster view reached into kafka-python's private `admin._manager`. Tests that used them only as a check now read partition counts with `describe_topics` and send with `send_message`. |
| Unused test fixtures: `temp_audio_file`, `sample_command`, `open_strings_midi` (separation); `notes_env_vars`, its five `env_*` fixtures, `temp_mp3_file` (notes) | the two services' `tests/conftest.py` | No test asks for them. |
| `export` on 23 constants and two functions (`drawTrail`, `chooseOctave`) | 13 modules in `frontend/js` | Nothing imports them, tests included. Each is used inside its own module, so they stay, unexported. |

knip finds **no unused files** and, after the change above, no unused exports in the player.

## Left in place: uncertain

These are reached only from tests today, but deleting them is a design call rather than a clean-up.

| What | Where | Why it is uncertain |
| --- | --- | --- |
| `poll_commands` | `notes_service/notes_command_consumer.py:71`, `separation_service/separation_command_consumer.py:39` | Both command handlers re-implement it inline (`poll_messages`, then parse each message). The better fix may be for the handlers to call it, not to delete it. Belongs with `karaoke-dedup-command-consumer`. |
| `SeparationEngine.loaded_model`, `SeparationEngine.last_run`, `StemSeparator.buckets_ready` | `separation_service/separation_engine.py:203`/`:213`, `separation_service/stem_separator.py:78` | Read-only state that tests inspect. Could serve a health or status endpoint later. |
| `RateLimiter.tracked` | `karaoke_app/rate_limit.py:42` | Tests read it to see what the limiter holds. |
| `MinioClient.stored_sha256` and `MinioClient.delete_bucket` | `shared/utils/minio.py:94`/`:56` | `delete_bucket` is used by test fixtures to clean up; `stored_sha256` only by its own test. Both are small, natural parts of a storage client. |
| `SchemaRegistry.schema_text` | `shared/utils/schema_registry.py:86` | Used by tests to check what was registered. |
| `message_with`, `message_text` | `shared/utils/redpanda.py` | Helpers for tests and tools that live in the production module. They could move to `shared/testing/`. |
| 97 exported TypeScript types used only in their own module | `frontend/js` (knip `--include types`) | Exported interfaces document a module's shape. Un-exporting them is churn without a payoff. |

`karaoke-dead-code-test-only-apis` (P3) asks for a decision on the Python rows.
