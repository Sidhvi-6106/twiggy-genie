# Architecture

    Browser ──REST/SSE──> FastAPI ──> agent.py ──MCP over HTTP + user token──┐
    Claude / Cursor / Inspector ─────────────MCP over HTTP + user token──────┤
                                                                             v
                               REST routes ──> commerce.py + guardrails.py <── mcp_server.py
                                                      │
                                               SQLite / Postgres <── simulator.py

| File | What it does | Why it exists |
|---|---|---|
| `commerce.py` | search, cart, preview, order | One place for business rules, so REST and MCP cannot disagree |
| `guardrails.py` | diet, allergen, injection filtering | Safety in code; a prompt is only a request |
| `mcp_server.py` | eight typed tools, token auth | Lets any assistant order; user identity comes from the token |
| `agent.py` | LLM loop, yes/no gate | Genie; uses the same tools as outside assistants |
| `llm.py` | streaming chat client | Any OpenAI-compatible provider, no framework to learn |
| `simulator.py` | advances order status | Stands in for restaurants and riders |

## Why the confirmation id lives in code
A model can be wrong or tricked into skipping "ask first". `place_order` needs an id that only `preview_order`
creates. It is tied to one user, expires, works once, and is bound to a hash of the cart and address, so what gets
ordered is what was shown. A compare-and-set update stops two parallel calls from placing two orders.

**Its limit:** the id proves a preview happened, not that a human read it. An outside assistant could call both tools
back to back. Genie closes this: the model is never given `place_order`; code calls it only when the user's message
is a clear yes.

## Ask or act
The system prompt tells the model to act when there is a food, craving or limit to go on, and to ask one question
otherwise. This is the model's judgement. Safety never depends on it.

## Guardrails
- Diet and allergens are checked at search, add, preview and place (the profile or cart may have changed).
- Restrictions said in chat are picked up by code (`stated_restrictions`), saved, and only ever tighten rules.
  It handles common phrasings, not every sentence; the model is also asked to pass them as tool arguments.
- Above ₹2,000, `place_order` also needs `confirm_high_value`, and Genie asks for a second yes.
- Restaurant text is filtered for instruction-like sentences. The filter can be evaded, but the checks above
  still hold if it is.

## Known limits
No login rate limiting; public eval-token endpoint (the contract requires it); one chat per user; distance is
straight-line.

## Web app
Plain HTML, CSS and JavaScript in `static/`, with no build step. Chat goes through `/api/chat`; dish cards, cart
buttons and checkout call the REST API directly, so they work without the model. The same commerce rules
(diet, allergens, confirmation id) apply to both paths. Server text is inserted with `textContent`, never as HTML.
