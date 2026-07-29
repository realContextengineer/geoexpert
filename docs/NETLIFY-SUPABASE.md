# GEO Expert: Netlify and Supabase

The public site is static on Netlify. Supabase is the private editorial control
plane. Hermes never receives Supabase, GitHub or Netlify credentials.

## Netlify build variables

Set these in Netlify's environment-variable settings:

- `SUPABASE_URL`
- `SUPABASE_PUBLISHABLE_KEY`

The build creates the ignored `studio/config.js`. The publishable key is safe in
browser code because all authority is enforced by Supabase Row Level Security.
Never add the service-role key or `HERMES_BRIDGE_TOKEN` to Netlify.

## Supabase Auth URLs

While developing locally, allow:

- `http://127.0.0.1:4319/studio/`
- `http://localhost:4319/studio/`

When the Netlify URL is known, set the Supabase Site URL to the final HTTPS site
and add both the Netlify preview URL and `/studio/` production callback to the
redirect allow-list. The Supabase OAuth Server is not required.

## Publication path

1. Studio or a trusted API queues a job in `agent_jobs`.
2. The private Mac bridge claims it through the `agent-control` Edge Function.
3. Hermes returns structured content only.
4. Supabase stores the draft and creates a publication request.
5. The owner approves it, unless the time-boxed override is active.
6. The local publisher renders only the fixed template and generated feed/index
   regions.
7. With `AEO_PUBLISH_PUSH=true`, the publisher commits and pushes allow-listed
   generated files; Netlify then deploys from Git.

The default is review-required. Emergency stop changes editorial authority to
`disabled`. Site-code authority is never part of the Hermes job.

## Local workers

The two macOS LaunchAgents in `ops/launchagents/` keep the private bridge and
fixed-template publisher alive. They run from the deployment checkout at
`~/Library/Application Support/AEOExpert/geoexpert`, not from Desktop; macOS
protects Desktop from unattended LaunchAgents. Their logs are under
`~/Library/Logs/AEOExpert/`. The publisher defaults to local rendering only.
Enable Git/Netlify release later by adding `AEO_PUBLISH_PUSH=true` and
`AEO_PUBLISH_BRANCH=main` to the publisher environment after the production
branch and domain are confirmed.
