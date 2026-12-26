# Quickly System-Cockpit — MCP-Anschluss für KI-Sessions

Das bestehende Quickly-MCP (`/api/mcp`, Streamable HTTP) stellt neben den 17 operativen Quickly-Tools **6 strikt lesende Cockpit-Tools** für alle KI-Sessions (**Claude Code**, **Codex**, **Antigravity**) bereit.

- **Endpoint:** `https://quickly.136.92.29.163.sslip.io/api/mcp`
- **Transport:** MCP Streamable HTTP (JSON-RPC 2.0)
- **Auth-Header:** `X-API-Key: <QUICKLY_API_KEY>` (aus Quickly → *Settings → API Keys*; niemals im Repo oder Chat speichern)
- **Modus:** Alle `cockpit_*`-Tools sind **strictly read-only** (keine Schreib-, Sende- oder Startaktionen).

---

## Verfügbare Cockpit-Tools (6)

| Tool | Parameter | Inhalt |
|---|---|---|
| `cockpit_overview` | `period="30d"` | Gesamt-Puls über alle 5 Säulen (Outreach, SEO, Retention, Funnels/UTM, CRM/Umsatz) + Top-Alerts |
| `cockpit_outreach` | `period="30d"`, `channel="all"`, `campaign_id=null` | Cold-Outreach-Trichter (Quickly + IG + LinkedIn + `initiativ-apply`), Postfach-Gesundheit (Auto-Pause/Bounce), unklassifizierte Replies, Tages-Zeitreihe |
| `cockpit_seo` | `period="30d"`, `domain="all"` | Alle Domains: GSC Klicks, Impressionen, Ø-Position, GEO/KI-Citations, Gewinner/Verlierer, `pages_built` |
| `cockpit_retention` | `period="30d"`, `brand="all"`, `platform="all"`, `piece_key=null` | Normierte 20-Punkt-Retention-Kurven (0..100 %), 3s-Hold, Top/Flop-Reels, Plattformvergleich (`ig`/`tt`/`yt`/`fb`) |
| `cockpit_crm_revenue` | `period="30d"`, `segment="all"` | CRM-Pipeline, `claw.angebote`, fällige Follow-ups, `profilfoto-ki.de` & App-Umsätze, `ki.karte`-Trichter |
| `cockpit_data_gaps` | *(keine)* | Live-Liste aller Datenlücken, veralteten Feeds, unklassifizierten Replies, auto-pausierten Postfächer und Speicher-Warnungen |

**Erlaubte Werte:**
- `period`: `"7d" | "14d" | "30d" | "90d" | "all"`
- `channel`: `"all" | "quickly" | "insta_autohaus" | "insta_kiauto" | "li_pratik" | "li_meltem" | "initiativ" | "seo_geo_dm" | "ki_karte_dm"`
- `platform`: `"all" | "ig" | "tt" | "yt" | "fb"`

Alle 6 Tools liefern denselben kompakten JSON-Vertrag:
`area`, `period`, `updated_at`, `kpis`, `funnel`, `series`, `breakdown`, `alerts`, `gaps`.

---

## Client-Konfiguration

### 1. Claude Code (`~/.claude.json` oder `.mcp.json`)

```json
{
  "mcpServers": {
    "quickly-cockpit": {
      "type": "http",
      "url": "https://quickly.136.92.29.163.sslip.io/api/mcp",
      "headers": {
        "X-API-Key": "${QUICKLY_MCP_API_KEY}"
      }
    }
  }
}
```

### 2. Codex (`~/.codex/config.toml`)

```toml
[mcp_servers.quickly_cockpit]
url = "https://quickly.136.92.29.163.sslip.io/api/mcp"
http_headers = { "X-API-Key" = "__SET_VIA_ENV_OR_LOCAL_SECRET__" }
```

### 3. Antigravity (`mcp_config.json`)

```json
{
  "mcpServers": {
    "quickly-cockpit": {
      "serverUrl": "https://quickly.136.92.29.163.sslip.io/api/mcp",
      "headers": {
        "X-API-Key": "${QUICKLY_MCP_API_KEY}"
      }
    }
  }
}
```

---

## Beispiel-Aufrufe (JSON-RPC)

### Tools auflisten (`tools/list`)

```bash
curl -sS -X POST "https://quickly.136.92.29.163.sslip.io/api/mcp" \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -H "X-API-Key: ${QUICKLY_MCP_API_KEY}" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'
```

### Cockpit-Puls abrufen (`cockpit_overview`)

```bash
curl -sS -X POST "https://quickly.136.92.29.163.sslip.io/api/mcp" \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -H "X-API-Key: ${QUICKLY_MCP_API_KEY}" \
  -d '{
    "jsonrpc": "2.0",
    "id": 2,
    "method": "tools/call",
    "params": {
      "name": "cockpit_overview",
      "arguments": { "period": "30d" }
    }
  }'
```

### Outreach nach Kampagne filtern (`cockpit_outreach`)

```json
{
  "jsonrpc": "2.0",
  "id": 3,
  "method": "tools/call",
  "params": {
    "name": "cockpit_outreach",
    "arguments": {
      "period": "14d",
      "channel": "quickly",
      "campaign_id": 5
    }
  }
}
```

### Retention-Kurve eines Stücks abrufen (`cockpit_retention`)

```json
{
  "jsonrpc": "2.0",
  "id": 4,
  "method": "tools/call",
  "params": {
    "name": "cockpit_retention",
    "arguments": {
      "period": "30d",
      "brand": "profilfoto",
      "platform": "ig",
      "piece_key": "PF-042"
    }
  }
}
```
