<!-- BEGIN:nextjs-agent-rules -->

## This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` (resolved from this file's directory; in monorepos the `next` package may not be visible from the repo root) before writing any code. Heed deprecation notices.

This block is written and re-added by `next dev` — verify at `node_modules/next/dist/server/lib/generate-agent-files.js`. Removing it from a diff only re-creates the uncommitted change; committing it with your work keeps the tree clean.

<!-- END:nextjs-agent-rules -->

<!-- BEGIN:nextjs-agent-upgrade -->

## Next.js upgrade reminders

Upgrade reminders emitted by this project's installed Next.js CLI during `next dev` or `next build` are part of the `experimental.agentUpgrade` workflow. Follow these reminders' instructions while respecting user instructions declining upgrades.

<!-- END:nextjs-agent-upgrade -->

## First10 P0

Work from `frontend/`. Install with `bun install`. Set only `NEXT_PUBLIC_API_URL` in `.env.local` to the Railway API origin, without a trailing slash. Never add backend keys. The public API URL is embedded at build time.

- Run `bun run dev` for local development.
- Check with `bun run lint`, `bun run typecheck`, `bun run test` and `bun run build`.
- Start the production build with `bun run start`. Run `bun run test:browser` in a second terminal with Chrome installed and port 3000 available.

The browser tests intercept requests and the unit tests use a reduced public replay from session `4267c497-15f1-46cd-ba55-18832f087272`. Keep real source links and quote text intact. Live searches spend provider credits. Replay links use `/?run=<session UUID>` and must use only the saved GET endpoint.

Run the deployed acceptance checks in the root project spec. Live-only rejections and outage messages are absent from saved sessions. Partial run status alone cannot identify an unavailable source.
