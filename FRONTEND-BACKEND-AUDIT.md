# Deal-It UX and engineering audit

## Fixed in this patch

- New Chat now saves the current thread, creates a fresh chat ID, clears previous search results and assistant panels, resets pending UI state, scrolls to the start, and focuses the composer.
- Opening a saved chat restores its saved structured search result, allowing product cards, retailer links, sorting/filtering, offer clues, and follow-up controls to be rebuilt rather than restoring only plain message text.
- Search requests carry a client-side generation token and originating chat ID. A late response from an older chat is ignored instead of rendering into the newly active conversation.
- The floating Work Monitor starts minimised to reduce visual clutter; it remains available from its bubble.
- The deliverable ZIP excludes local secrets, virtual environments, SQLite runtime files, and logs.

## Frontend issues found

1. Chat history serialised only `.textContent` from message nodes. It discarded structured product result data and interactive controls, so restored conversations were incomplete.
2. New Search cleared the message transcript but left result panels, product arrays, offer panels, and follow-up controls visible. It therefore looked like the same search had merely scrolled or reset part of the page.
3. Search polling relied on shared global state. A previous request could finish after the user changed chats and mutate the active UI.
4. The diagnostic monitor opened on startup and competed with shopping content for attention.
5. The interface has several overlapping surfaces (welcome actions, result cards/list, store links, offers, follow-up actions, work monitor, history and theme settings). A more focused shopping flow should prioritise query, evidence-backed results, comparison and next action.
6. Browser localStorage is best-effort and has quota limits. Serialising many large result sets can fail; the current app has no cross-device or server-side chat persistence.

## Backend / product issues found

1. Search jobs are stored in a process-local dictionary and worker threads. A restart loses jobs; multiple worker processes do not share job state; there is no durable queue or cancellation mechanism.
2. Product search depends on third-party search providers and retailer page accessibility. Results can be sparse or stale; price, stock, seller, shipping and offer eligibility need source timestamps and explicit unknown states.
3. The app has no user/account layer and conversation history is browser-local. This is reasonable for a local single-user tool but not a hosted multi-user service.
4. The ZIP supplied for review included `.env`, `.venv`, SQLite runtime files and logs despite repository ignore rules. Secret-bearing environment files and machine-specific runtime data should not be distributed.
5. Automated tests cover several API/parser behaviours, but the test suite does not currently assert New Chat isolation or restoration of interactive result views. Browser regression tests should be added and run in an environment with Flask and a browser driver installed.
6. The default deployment binds to loopback, which is appropriate for a local tool. If deployed to a network, it needs authentication, CSRF protections for state-changing routes, rate limits, and a threat-model review before exposure.

## Remaining architectural recommendations

- Represent each conversation as ordered message records with typed content blocks (text, product result set, source list, comparison controls), rather than a transcript string.
- Move chats and search jobs into durable SQLite tables or a queue when multi-process or restart-safe behaviour is needed.
- Use a single canonical result component and remove duplicate result presentations. Put filters behind a compact disclosure and keep diagnostic details collapsed by default.
- Show freshness/source evidence for each price and distinguish verified seller listings from model-specific retailer search links.
- Add end-to-end tests for New Chat, switching chats during a running search, reopening prior results, and keyboard/mobile flows.
