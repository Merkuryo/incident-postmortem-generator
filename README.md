# incident-postmortem-generator

AI-powered blameless incident postmortem generator for SRE and DevOps teams. Feed it a YAML timeline, log excerpts, or answer a few questions, and get a professionally structured, actionable postmortem in Markdown, HTML, or JSON — powered by Claude (Anthropic) or a local Ollama model.

---

## What Is a Postmortem?

A postmortem is a written record of an incident that captures what happened, why it happened, and what the team will do to prevent recurrence. A *blameless* postmortem focuses on systemic failures and process gaps, not individual mistakes — creating psychological safety that encourages honest reporting and faster learning.

---

## Features

- **Multiple input modes** — YAML timeline file, log file context, metrics description, or fully interactive Q&A
- **Dual LLM backend** — Claude (Anthropic API) when `ANTHROPIC_API_KEY` is set; Ollama (local) otherwise
- **Structured output** — every postmortem section is properly parsed and templated
- **Three output formats** — Markdown (default), styled HTML (standalone file), JSON (for integrations)
- **Rich CLI** — spinner during generation, coloured prompts, helpful error messages
- **Jinja2 templates** — fully customizable output template in `templates/postmortem.md.j2`

---

## LLM Options

| Provider | Model (default) | Requires |
|---|---|---|
| **Anthropic Claude** | `claude-opus-4-5` | `ANTHROPIC_API_KEY` env var |
| **Ollama (local)** | `llama3.2` | Ollama running on `localhost:11434` |

Claude produces higher quality, more technically detailed postmortems. Ollama is free, private, and works offline. Override either with `--model`.

---

## Installation

```bash
# Clone the repository
git clone https://github.com/yourusername/incident-postmortem-generator
cd incident-postmortem-generator

# Create virtual environment and install dependencies
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# (Optional) Set your Anthropic API key for Claude
export ANTHROPIC_API_KEY=sk-ant-...

# (Optional) Or start Ollama for local generation
ollama serve
ollama pull llama3.2
```

---

## Usage

### Interactive Mode (easiest)

Answer 10 structured questions about the incident:

```bash
python generate.py --interactive --title "Payment API Outage"
```

### From YAML Timeline File

```bash
python generate.py --timeline examples/sample_incident.yaml
```

### With Log File and Metrics Context

```bash
python generate.py \
  --timeline incident.yaml \
  --logs /var/log/payment-service.log \
  --metrics-screenshot "Error rate peaked at 47% at 15:15 UTC; DB connections maxed at 14:28"
```

### Output as HTML

```bash
python generate.py --timeline incident.yaml --format html --output postmortem.html
```

### Output as JSON (for integrations)

```bash
python generate.py --interactive --format json --output postmortem.json
```

### Override Model

```bash
# Use a faster/cheaper Claude model
python generate.py --timeline incident.yaml --model claude-haiku-3

# Use a specific Ollama model
python generate.py --timeline incident.yaml --model mistral
```

---

## Input Format — YAML Timeline Schema

```yaml
incident:
  title: "Short incident description"
  date: "YYYY-MM-DD"
  severity: P0 | P1 | P2 | P3
  duration: "Xh Ym"
  services_affected:
    - service-name-1
    - service-name-2

timeline:
  - time: "HH:MM UTC"
    event: "What happened"
    actor: "Who/what caused it (optional)"

impact:
  users_affected: 12500
  revenue_impact: "$45,000 estimated"
  slo_breach: true
  error_rate_peak: "47%"

root_cause_hypothesis: >
  Free-text description of your hypothesis about what caused the incident.

contributing_factors:
  - "Factor that made it worse or possible"
  - "Another factor"
```

See [`examples/sample_incident.yaml`](examples/sample_incident.yaml) for a complete example.

---

## Output Formats

| Format | Description | Use case |
|---|---|---|
| `md` | GitHub Flavored Markdown | Confluence, Notion, GitHub wikis |
| `html` | Styled standalone HTML | Email, internal portals, PDF export |
| `json` | Structured JSON object | Ticket creation (Jira, Linear), APIs |

---

## Example Output Snippet

```markdown
## Executive Summary

On January 15, 2024, a database connection leak introduced in payment-service v2.3.1
caused the PostgreSQL connection pool to exhaust over 45 minutes, resulting in a 47%
API error rate affecting approximately 12,500 users for 55 minutes.

## Action Items

| Description | Owner | Due Date | Priority |
|---|---|---|---|
| Add DB pool utilization alert > 80% | Maria Torres (DBA) | 2024-01-18 | P0 |
| Fix connection leak in v2.3.2 | Bob Chen | 2024-01-18 | P0 |
| Add static analysis for resource leaks | Platform team | 2024-01-22 | P1 |
```

See [`examples/sample_postmortem.md`](examples/sample_postmortem.md) for the full example output.

---

## Project Structure

```
incident-postmortem-generator/
├── generate.py              # Main CLI entrypoint
├── system_prompt.md         # LLM system prompt (edit to customize output style)
├── requirements.txt
├── templates/
│   └── postmortem.md.j2    # Jinja2 Markdown template (fully customizable)
└── examples/
    ├── sample_incident.yaml # Example YAML timeline input
    └── sample_postmortem.md # Pre-generated example output
```
