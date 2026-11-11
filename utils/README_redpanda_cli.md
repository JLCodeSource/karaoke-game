# Redpanda message CLI

An interactive command-line tool for sending test messages to the Redpanda topics the pipeline uses. It is
handy for poking one service without running the rest: for example, send a `split` command and watch the
separator react.

## Usage

Run it from the repository root with the broker address in the environment:

```bash
export REDPANDA_BROKERS=localhost:19092
uv run --with kafka-python --with pydantic --with questionary python -m utils.redpanda_messages_cli
```

`questionary` is optional: without it the tool falls back to plain text prompts.

## Schemas

- **AudioProcessingCommand**: `song_id`, `command` (`split`, `convert`, `extract_melody`), `params` (JSON, for
  example `{"quality": "fast"}`), `user_id`, `request_id`
- **AudioListeningCommand**: playback commands (`play`, `shift`, `restart`)

Topics offered by default: `audio-commands`, plus a free-text option for any other topic. The services publish
progress on `separated-events`, `melody-events` and `lyrics-events`.

## Example

```
Choose a topic:   audio-commands
Choose a schema:  AudioProcessingCommand
Enter song_id:    3f6c1e0e-9a41-4b1c-8a60-2f4d8f0f3a11
Select command:   split
Enter params:     {"quality": "fast"}
Send this message? Y
```

The song id must belong to a song whose audio is already in the `karaoke-source` bucket (see
`docs/api.md` for the ingest endpoint).
