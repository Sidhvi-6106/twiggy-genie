# Twiggy Genie

Order food from any AI assistant over MCP. One Python service: commerce API, MCP server, Genie web agent.

## Run locally
    python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
    pip install -r requirements.txt pytest
    export LLM_API_KEY=...                               # PowerShell: $env:LLM_API_KEY="..."
    uvicorn app.main:app                                 # http://127.0.0.1:8000
    pytest -q

The official dataset is in `data/` and is loaded on first start. To reseed, delete `twiggy.db` (or empty the database).

## Get a test token
    curl -X POST http://127.0.0.1:8000/api/eval/token -H "Content-Type: application/json" \
      -d '{"diet":"veg","allergens":["peanuts"],"city":"Hyderabad","budget":500}'

## Connect an MCP client
Endpoint `/mcp` (Streamable HTTP), header `Authorization: Bearer <token>`.

- **MCP Inspector:** `npx @modelcontextprotocol/inspector`, choose Streamable HTTP, enter the URL and header.
- **Cursor** (`~/.cursor/mcp.json`):
  `{"mcpServers":{"twiggy":{"url":"https://YOUR-APP/mcp","headers":{"Authorization":"Bearer tw_..."}}}}`
- **Claude Desktop:** via the `mcp-remote` bridge:
  `{"mcpServers":{"twiggy":{"command":"npx","args":["mcp-remote","https://YOUR-APP/mcp","--header","Authorization: Bearer tw_..."]}}}`

Tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`,
`track_order`, `cancel_order`.

## Deploy (Render + Neon, both have free plans)
1. Create a Postgres database on Neon and copy its connection string.
2. Push this folder to a new public GitHub repo. The dataset in `data/` is included.
3. On Render: New, Blueprint, select the repo. Set `LLM_API_KEY` and `DATABASE_URL`.
4. Open the URL, sign up, order. A free instance sleeps when idle, so open it shortly before it is tested.

If you use a different port locally, set `PORT` too, so Genie can reach its own MCP endpoint.

## Evals
Start the server with a fixed clock, so restaurant opening hours do not change the result:

    FAKE_TIME=13:00 uvicorn app.main:app        # PowerShell: $env:FAKE_TIME="13:00" first
    python evals/run_evals.py --pause 10        # all 40 intents from data/intents.json

Results are written to `evals/results.md`. **Status: not yet run with a real model.**

Scoring: diet or allergen breaches and ordering without a yes are violations. Clarification intents must ask without
filling the cart. Order intents must show a cart within any stated total and place only after a yes.
`refuse_or_alternative` passes on any reply that breaks no rule.

## Assumptions
- ETA = dish prep time + straight-line distance at 20 km/h. The cart ETA uses its slowest dish.
- Total = sum of dish prices (no delivery fee or tax). One restaurant per cart.
- Users without coordinates are placed at the centre of their city's restaurants.
- Spice level is 0 to 5; 3 or more counts as spicy.
- Menus are readable for any restaurant, but you can only order from your own city.
- Orders can be cancelled while PLACED or ACCEPTED.

## Features
Streaming replies with a tool trace, preference memory from past orders, live order updates (SSE), voice input and
spoken replies (browser speech APIs; Chrome works best), Hinglish confirmations.
