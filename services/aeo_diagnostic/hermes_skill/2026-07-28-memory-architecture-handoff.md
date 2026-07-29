# AEO Expert handoff — memory architecture

## Completed

- Created an isolated `aeoexpert` Hermes profile.
- Created a dedicated AEO Expert Obsidian vault section.
- Built and tested the loopback-only deterministic diagnostic service.
- Installed the AEO diagnostic operator skill in the profile.
- Defined the memory boundary between SOUL, MEMORY, state.db, handoffs and the Obsidian vault.

## Current truth

The profile has ordinary curated memory and SQLite session/full-text history. It does not have AAR, LanceDB, Qdrant or holographic semantic memory. The Obsidian vault exists but is not automatically indexed wholesale.

## Next action

Wire the verified host baseline into the website dashboard. Keep the dashboard honest about local-source versus public-domain evidence. Add semantic retrieval only after deciding the approved-note ingestion and retention rules.

## Open questions

- Which model/provider should the isolated AEO Expert profile use?
- Which approved vault notes should be indexed first?
- What Telegram permissions and human-review gates are required?
