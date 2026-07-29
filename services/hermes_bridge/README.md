# AEO Expert private bridge

This process is the only route between Supabase jobs and the isolated
`aeoexpert` Hermes profile. The public website never calls Hermes directly.

## Security boundary

- `HERMES_BRIDGE_TOKEN` belongs to this bridge process, not to Hermes. On this
  Mac it is stored in Keychain under account `aeoexpert` and service
  `HERMES_BRIDGE_TOKEN`.
- The Hermes subprocess receives no Supabase, GitHub or Netlify environment
  variables.
- Non-research jobs run with the `skills` toolset only. Research jobs receive
  `web,skills`; terminal, files, computer control, Git and deployment remain
  unavailable.
- Customer questions and Quick Skim outputs receive a 48-hour retention time in
  Supabase. Raw customer page HTML is never stored.

## Required environment

```sh
export HERMES_BRIDGE_TOKEN="set-with-supabase-secrets"
export SUPABASE_AGENT_CONTROL_URL="https://aoaxouldrgunihrmzrje.supabase.co/functions/v1/agent-control"
```

The environment export is optional on macOS when the Keychain item exists.
Grounded jobs fail closed if the isolated `aeo_expert_evidence` Qdrant
collection cannot be queried.

Run one queued job:

```sh
python3 services/hermes_bridge/bridge.py --once
```

Run continuously:

```sh
python3 services/hermes_bridge/bridge.py
```

Use a macOS LaunchAgent or a small private server process for continuous
operation. Never expose this process or the local Hermes gateway to the public
internet.
