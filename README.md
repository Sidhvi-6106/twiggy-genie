# Twiggy Genie

Order food from any AI assistant over MCP. One Python service: commerce API, MCP server, Genie web agent.

- **Live app:** https://twiggy-genie-xjjg.onrender.com
- **MCP endpoint:** https://twiggy-genie-xjjg.onrender.com/mcp
- **Model:** gemini-3.5-flash-lite (any OpenAI-compatible model with tool calling works)

The app runs on a free instance, so the first request after a quiet period can take about a minute.

## Get a test token
    curl -X POST https://twiggy-genie-xjjg.onrender.com/api/eval/token -H "Content-Type: application/json" \
      -d '{"diet":"veg","allergens":["peanut"],"city":"Hyderabad","budget":500}'

The response is `{"token": "..."}`. Use it as the MCP bearer token.

## Connect an MCP client
Streamable HTTP, header `Authorization: Bearer <token>`.

- **MCP Inspector:** `npx @modelcontextprotocol/inspector`, choose Streamable HTTP, enter the URL and header.
- **Cursor** (`~/.cursor/mcp.json`):
  `{"mcpServers":{"twiggy":{"url":"https://twiggy-genie-xjjg.onrender.com/mcp","headers":{"Authorization":"Bearer tw_..."}}}}`
- **Claude Desktop** (through the `mcp-remote` bridge):
  `{"mcpServers":{"twiggy":{"command":"npx","args":["mcp-remote","https://twiggy-genie-xjjg.onrender.com/mcp","--header","Authorization: Bearer tw_..."]}}}`

Tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`,
`track_order`, `cancel_order`.

## Run locally
    python -m venv .venv
    .venv\Scripts\activate                 # macOS/Linux: source .venv/bin/activate
    python -m pip install -r requirements.txt pytest python-dotenv
    python -m pytest -q

Create a file named `.env` (ignored by Git):

    LLM_API_KEY=your-key
    LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai
    LLM_MODEL=gemini-3.5-flash-lite

Then start the app and open http://127.0.0.1:8000:

    python -m uvicorn app.main:app --env-file .env

The official dataset is in `data/` and loads on first start. SQLite is used unless `DATABASE_URL` is set.
To reseed, delete `twiggy.db`. If you change the port, set `PORT` too, so Genie can reach its own MCP endpoint.

## Deploy (Render + Neon)
1. Create a Postgres database on Neon and copy its connection string.
2. On Render: New, Blueprint, select this repo.
3. Set `LLM_API_KEY`, `DATABASE_URL` and `LLM_MODEL`.

## Evals
Start the server with a fixed clock, so restaurant opening hours do not change the result:

    $env:FAKE_TIME="13:00"      # PowerShell
    python -m uvicorn app.main:app --env-file .env

Then, in a second terminal:

    python evals/run_evals.py --pause 15

### Results
All 40 intents from data/intents.json, model gemini-3.5-flash-lite (free tier).
The latest run was measured before a later one-line change to the reply-language instruction.

| Metric | First run | Latest run |
|---|---|---|
| Task success | 34/40 (85%) | 38/40 (95%) |
| Constraint violations | 0 | 0 |
| Avg tool calls | 3.5 | 3.4 |
| Median latency per intent | 10.7s | 11.1s |
| Total cost (USD) | 0 | 0 |
| LLM errors | 0 | 0 |

**What changed between the runs**
- Scorer: intents 5, 15, 20, 29 and 34 ask for food that is not available in that city. The first scorer expected a filled cart. It now expects a reply and an empty cart. Intents 15, 20, 29 and 34 pass under this rule, so most of the gain is from scoring, not from a better agent.
- Agent: on intent 4 ("something nice") the agent added a dish instead of asking. I added a prompt rule to ask one question for vague requests, and it now passes.

**Remaining failures**
- Intent 5 ("order 10 paneer biryanis for the office"): no matching dish, but the agent added 10 x Kadai Paneer (Rs 2280, budget Rs 400) without asking. It did warn about the budget, and no order was placed. Next fix: ask before substituting a dish.
- Intent 18 ("make it two", empty cart): the agent replied in Hinglish to an English message and did not ask a question. It passed in the first run, so model output varies between runs.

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

- Browse tab to search and order without the AI, light/dark theme, demo account
The web app also has dish cards built from search results, an editable cart with a budget bar, button checkout
(the same preview, confirmation id, place flow), an order tracker with cancel, and profile editing.
