#!/usr/bin/env python3
"""
incident-postmortem-generator: Generate blameless incident postmortems using AI.

Supports Claude (via Anthropic API) and local models (via Ollama).
Accepts YAML timelines, log files, metrics descriptions, or interactive input.
Outputs Markdown, HTML, or JSON.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from jinja2 import Environment, FileSystemLoader
from rich.console import Console
from rich.live import Live
from rich.prompt import Prompt
from rich.spinner import Spinner

console = Console()

SYSTEM_PROMPT_PATH = Path(__file__).parent / "system_prompt.md"
TEMPLATES_DIR = Path(__file__).parent / "templates"


# ---------------------------------------------------------------------------
# Input loading
# ---------------------------------------------------------------------------


def load_system_prompt() -> str:
    """Load the system prompt from system_prompt.md."""
    if not SYSTEM_PROMPT_PATH.exists():
        console.print(f"[red]system_prompt.md not found at {SYSTEM_PROMPT_PATH}[/red]")
        sys.exit(1)
    return SYSTEM_PROMPT_PATH.read_text(encoding="utf-8")


def load_timeline_yaml(path: str) -> dict[str, Any]:
    """Load and validate incident timeline from a YAML file."""
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise ValueError("YAML file must contain a top-level mapping")
    return data


def load_log_file(path: str, max_chars: int = 4000) -> str:
    """Load log file content, truncating to avoid token overflow."""
    with open(path, encoding="utf-8", errors="replace") as f:
        content = f.read()
    if len(content) > max_chars:
        half = max_chars // 2
        content = (
            content[:half]
            + f"\n\n... [truncated {len(content) - max_chars} characters] ...\n\n"
            + content[-half:]
        )
    return content


# ---------------------------------------------------------------------------
# Interactive mode
# ---------------------------------------------------------------------------


def interactive_mode() -> dict[str, str]:
    """Prompt the user for incident details and return the answers."""
    console.print("\n[bold cyan]📋 Incident Postmortem Generator — Interactive Mode[/bold cyan]\n")
    console.print("Answer the following questions. Press Enter to skip optional fields.\n")

    questions: list[tuple[str, str]] = [
        ("description", "What happened? (brief description)"),
        ("start_time", "When did it start? (e.g., 2024-01-15 14:30 UTC)"),
        ("end_time", "When was it resolved?"),
        ("severity", "What was the severity? (P0/P1/P2/P3)"),
        ("users_affected", "How many users were affected?"),
        ("services", "What services were impacted? (comma-separated)"),
        ("detection", "How was it detected? (monitoring alert, user report, etc.)"),
        ("root_cause", "What was the root cause? (your hypothesis)"),
        ("contributing_factors", "What contributing factors made it worse?"),
        ("action_items", "What actions are you planning to prevent recurrence?"),
    ]

    answers: dict[str, str] = {}
    for key, question in questions:
        answer = Prompt.ask(f"[yellow]{question}[/yellow]", default="")
        if answer:
            answers[key] = answer

    return answers


# ---------------------------------------------------------------------------
# Context building
# ---------------------------------------------------------------------------


def build_context(
    timeline_data: dict[str, Any] | None = None,
    log_content: str | None = None,
    metrics_desc: str | None = None,
    interactive_answers: dict[str, str] | None = None,
    title: str | None = None,
) -> str:
    """Assemble all available incident data into a single context string for the LLM."""
    parts: list[str] = []

    if title:
        parts.append(f"## Incident Title\n{title}\n")

    if timeline_data:
        incident = timeline_data.get("incident", {})
        if incident:
            parts.append("## Incident Overview")
            for k, v in incident.items():
                if isinstance(v, list):
                    parts.append(f"**{k.replace('_', ' ').title()}**: {', '.join(str(i) for i in v)}")
                else:
                    parts.append(f"**{k.replace('_', ' ').title()}**: {v}")
            parts.append("")

        timeline_events = timeline_data.get("timeline", [])
        if timeline_events:
            parts.append("## Incident Timeline")
            for event in timeline_events:
                actor = event.get("actor", "")
                actor_str = f" [{actor}]" if actor else ""
                parts.append(f"- {event.get('time', '')}: {event.get('event', '')}{actor_str}")
            parts.append("")

        impact = timeline_data.get("impact", {})
        if impact:
            parts.append("## Impact Data")
            for k, v in impact.items():
                parts.append(f"**{k.replace('_', ' ').title()}**: {v}")
            parts.append("")

        root_cause_hyp = timeline_data.get("root_cause_hypothesis", "")
        if root_cause_hyp:
            parts.append(f"## Root Cause Hypothesis\n{root_cause_hyp}\n")

        contrib = timeline_data.get("contributing_factors", [])
        if contrib:
            parts.append("## Known Contributing Factors")
            for factor in contrib:
                parts.append(f"- {factor}")
            parts.append("")

    if interactive_answers:
        parts.append("## Incident Information (from incident responder)")
        label_map = {
            "description": "Description",
            "start_time": "Start Time",
            "end_time": "End Time",
            "severity": "Severity",
            "users_affected": "Users Affected",
            "services": "Services Impacted",
            "detection": "Detection Method",
            "root_cause": "Root Cause Hypothesis",
            "contributing_factors": "Contributing Factors",
            "action_items": "Planned Action Items",
        }
        for key, label in label_map.items():
            if key in interactive_answers:
                parts.append(f"**{label}**: {interactive_answers[key]}")
        parts.append("")

    if metrics_desc:
        parts.append(f"## Metrics Observations\n{metrics_desc}\n")

    if log_content:
        parts.append(f"## Relevant Log Excerpt\n```\n{log_content}\n```\n")

    return "\n".join(parts)


# ---------------------------------------------------------------------------
# LLM calls
# ---------------------------------------------------------------------------


def call_anthropic(system_prompt: str, user_content: str, model: str) -> str:
    """Call Anthropic Claude and return the response text."""
    import anthropic  # noqa: PLC0415

    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    message = client.messages.create(
        model=model,
        max_tokens=4096,
        system=system_prompt,
        messages=[{"role": "user", "content": user_content}],
    )
    return message.content[0].text


def call_ollama(system_prompt: str, user_content: str, model: str) -> str:
    """Call a local Ollama model and return the response text."""
    import ollama  # noqa: PLC0415

    response = ollama.chat(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ],
    )
    return response["message"]["content"]


def generate_postmortem(
    system_prompt: str,
    context: str,
    model: str | None = None,
) -> str:
    """Select provider and generate the postmortem, showing a Rich spinner."""
    if os.environ.get("ANTHROPIC_API_KEY"):
        provider = "anthropic"
        effective_model = model or "claude-opus-4-5"
    else:
        provider = "ollama"
        effective_model = model or "llama3.2"

    console.print(f"\n[dim]Provider: {provider}  Model: {effective_model}[/dim]\n")

    with Live(
        Spinner("dots", text="[cyan]Generating postmortem…[/cyan]"),
        console=console,
        refresh_per_second=10,
    ):
        if provider == "anthropic":
            return call_anthropic(system_prompt, context, effective_model)
        else:
            return call_ollama(system_prompt, context, effective_model)


# ---------------------------------------------------------------------------
# Response parsing
# ---------------------------------------------------------------------------


def parse_action_items(raw: str) -> list[dict[str, str]]:
    """
    Parse action items from raw section text.

    Handles two formats:
    1. Markdown table: | Description | Owner | Due Date | Priority |
    2. Pipe-separated lines: - **[P1] Description** | Owner: X | Due: YYYY-MM-DD | Priority: P1
    """
    items: list[dict[str, str]] = []

    # --- Try markdown table format ---
    table_items: list[dict[str, str]] = []
    for line in raw.split("\n"):
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if not cells or len(cells) < 2:
            continue
        # Skip header and separator rows
        first = cells[0].lower()
        if first in ("description", "action item", "") or re.match(r"^:?-+:?$", first):
            continue
        if all(re.match(r"^:?-+:?$", c) for c in cells if c):
            continue
        table_items.append(
            {
                "description": cells[0],
                "owner": cells[1] if len(cells) > 1 else "TBD",
                "due_date": cells[2] if len(cells) > 2 else "TBD",
                "priority": cells[3] if len(cells) > 3 else "Medium",
            }
        )
    if table_items:
        return table_items

    # --- Try pipe-separated bullet format ---
    for line in raw.split("\n"):
        line = line.strip().lstrip("-*• ").strip()
        if not line:
            continue
        if "|" in line:
            parts = [p.strip() for p in line.split("|")]
            description = re.sub(r"^\*?\*?\[P\d\]\*?\*?\s*", "", parts[0]).strip("* ")
            owner = "TBD"
            due_date = "TBD"
            priority = "Medium"
            for part in parts[1:]:
                lower = part.lower()
                if lower.startswith("owner:"):
                    owner = part.split(":", 1)[1].strip()
                elif lower.startswith("due:"):
                    due_date = part.split(":", 1)[1].strip()
                elif lower.startswith("priority:"):
                    priority = part.split(":", 1)[1].strip()
            if description:
                items.append(
                    {"description": description, "owner": owner, "due_date": due_date, "priority": priority}
                )
        else:
            cleaned = re.sub(r"^\*?\*?\[P\d\]\*?\*?\s*", "", line).strip("* ")
            if cleaned:
                items.append(
                    {"description": cleaned, "owner": "TBD", "due_date": "TBD", "priority": "Medium"}
                )

    return items


def parse_sections(raw_text: str) -> dict[str, Any]:
    """
    Parse the LLM response into a structured dict keyed by section name.

    Expects `## Section Name` headers as instructed in the system prompt.
    Falls back to bold-header detection if standard headers are absent.
    """
    sections: dict[str, Any] = {"raw": raw_text}

    text = raw_text.replace("\r\n", "\n").replace("\r", "\n")

    # Attempt split on ## headers first, then ** bold headers
    header_re = re.compile(r"^## (.+)$", re.MULTILINE)
    matches = list(header_re.finditer(text))

    if not matches:
        header_re = re.compile(r"^\*\*(.+?)\*\*\s*$", re.MULTILINE)
        matches = list(header_re.finditer(text))

    if not matches:
        return sections  # Return raw only; template will show fallback text

    section_map = {
        "executive summary": "executive_summary",
        "incident details": "incident_details",
        "impact assessment": "impact_assessment",
        "incident timeline": "timeline",
        "timeline": "timeline",
        "root cause analysis": "root_cause_analysis",
        "root cause": "root_cause_analysis",
        "contributing factors": "contributing_factors",
        "detection & response": "detection_response",
        "detection and response": "detection_response",
        "detection": "detection_response",
        "what went well": "what_went_well",
        "what could be improved": "what_could_improve",
        "areas for improvement": "what_could_improve",
        "action items": "action_items_raw",
        "lessons learned": "lessons_learned",
    }

    for i, match in enumerate(matches):
        header = match.group(1).strip()
        start = match.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        content = text[start:end].strip()

        for key_fragment, section_key in section_map.items():
            if key_fragment in header.lower():
                sections[section_key] = content
                break

    # Parse action items from the raw action items section
    raw_actions = sections.get("action_items_raw", "")
    sections["action_items"] = parse_action_items(raw_actions)

    return sections


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def render_markdown(sections: dict[str, Any], title: str, incident_id: str) -> str:
    """Render the postmortem as Markdown using the Jinja2 template."""
    env = Environment(loader=FileSystemLoader(str(TEMPLATES_DIR)), autoescape=False)
    template = env.get_template("postmortem.md.j2")
    return template.render(
        sections=sections,
        title=title,
        incident_id=incident_id,
        generated_at=datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"),
    )


def _escape_html(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _md_inline(text: str) -> str:
    """Apply inline Markdown transforms (bold, code) to a string."""
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    return text


def _md_to_html_body(md: str) -> str:
    """Convert a subset of Markdown to HTML body content."""
    lines = md.split("\n")
    out: list[str] = []
    in_list = False
    in_table = False
    pending_para: list[str] = []

    def flush_para() -> None:
        nonlocal pending_para
        if pending_para:
            out.append(f"<p>{_md_inline(' '.join(pending_para))}</p>")
            pending_para = []

    def close_contexts() -> None:
        nonlocal in_list, in_table
        flush_para()
        if in_list:
            out.append("</ul>")
            in_list = False
        if in_table:
            out.append("</tbody></table>")
            in_table = False

    for line in lines:
        # Horizontal rule
        if re.match(r"^-{3,}$", line.strip()):
            close_contexts()
            out.append("<hr>")
            continue

        # Headers
        h_match = re.match(r"^(#{1,3}) (.+)$", line)
        if h_match:
            close_contexts()
            level = len(h_match.group(1))
            text = _escape_html(h_match.group(2))
            out.append(f"<h{level}>{text}</h{level}>")
            continue

        # Table rows
        if line.strip().startswith("|"):
            flush_para()
            if in_list:
                out.append("</ul>")
                in_list = False
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if all(re.match(r"^:?-+:?$", c) for c in cells if c):
                continue  # Separator row
            if not in_table:
                out.append('<table><thead><tr>')
                out.extend(f"<th>{_md_inline(_escape_html(c))}</th>" for c in cells)
                out.append("</tr></thead><tbody>")
                in_table = True
            else:
                out.append("<tr>")
                out.extend(f"<td>{_md_inline(_escape_html(c))}</td>" for c in cells)
                out.append("</tr>")
            continue

        if in_table and not line.strip().startswith("|"):
            out.append("</tbody></table>")
            in_table = False

        # List items
        li_match = re.match(r"^[-*•] (.+)$", line)
        if li_match:
            flush_para()
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{_md_inline(_escape_html(li_match.group(1)))}</li>")
            continue

        # Numbered list items
        num_match = re.match(r"^\d+\. (.+)$", line)
        if num_match:
            flush_para()
            if in_list:
                out.append("</ul>")
                in_list = False
            out.append(f"<p><strong>{_md_inline(_escape_html(num_match.group(1)))}</strong></p>")
            continue

        # Blank line — flush paragraph
        if not line.strip():
            close_contexts()
            continue

        # Regular text — accumulate into paragraph
        pending_para.append(_escape_html(line.strip()))

    close_contexts()
    return "\n".join(out)


def render_html(sections: dict[str, Any], title: str, incident_id: str) -> str:
    """Render the postmortem as a styled standalone HTML document."""
    md_content = render_markdown(sections, title, incident_id)
    body_html = _md_to_html_body(md_content)
    generated_at = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{_escape_html(title)} — Postmortem</title>
  <style>
    body {{
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', sans-serif;
      max-width: 860px;
      margin: 0 auto;
      padding: 2rem 1.5rem 4rem;
      color: #1a202c;
      line-height: 1.7;
      background: #f7f8fa;
    }}
    .pm-header {{
      background: linear-gradient(135deg, #1a1a2e 0%, #16213e 100%);
      color: #fff;
      padding: 2rem 2.5rem;
      border-radius: 10px;
      margin-bottom: 2rem;
    }}
    .pm-header h1 {{ margin: 0; font-size: 1.6rem; line-height: 1.3; }}
    .pm-header .meta {{ opacity: 0.65; font-size: 0.875rem; margin-top: 0.5rem; }}
    .content {{ background: #fff; padding: 2rem 2.5rem; border-radius: 10px; box-shadow: 0 1px 4px rgba(0,0,0,.06); }}
    h2 {{
      color: #1a1a2e;
      border-bottom: 2px solid #e2e8f0;
      padding-bottom: 0.4rem;
      margin-top: 2.5rem;
      font-size: 1.2rem;
    }}
    h3 {{ color: #2d3748; font-size: 1rem; margin-top: 1.5rem; }}
    table {{ width: 100%; border-collapse: collapse; margin: 1rem 0; font-size: 0.9rem; }}
    th, td {{ padding: 0.65rem 1rem; border: 1px solid #e2e8f0; text-align: left; }}
    thead tr {{ background: #f0f4ff; }}
    tr:nth-child(even) td {{ background: #f8faff; }}
    ul {{ padding-left: 1.5rem; margin: 0.5rem 0; }}
    li {{ margin: 0.35rem 0; }}
    code {{ background: #edf2f7; padding: 0.15em 0.4em; border-radius: 4px; font-size: 0.875em; color: #c53030; }}
    strong {{ color: #2d3748; }}
    hr {{ border: none; border-top: 1px solid #e2e8f0; margin: 1.5rem 0; }}
    .footer {{ text-align: center; font-size: 0.8rem; color: #a0aec0; margin-top: 2.5rem; }}
    a {{ color: #4a6fa5; }}
  </style>
</head>
<body>
  <div class="pm-header">
    <h1>🔥 {_escape_html(title)}</h1>
    <div class="meta">Incident ID: {_escape_html(incident_id)} &nbsp;·&nbsp; {generated_at}</div>
  </div>
  <div class="content">
    {body_html}
  </div>
  <div class="footer">
    Generated by <a href="https://github.com/yourusername/incident-postmortem-generator">incident-postmortem-generator</a>
  </div>
</body>
</html>
"""


def render_json(sections: dict[str, Any], title: str, incident_id: str) -> str:
    """Render the postmortem as a JSON object."""
    output = {
        "incident_id": incident_id,
        "title": title,
        "generated_at": datetime.utcnow().isoformat(),
        "sections": {
            "executive_summary": sections.get("executive_summary", ""),
            "incident_details": sections.get("incident_details", ""),
            "impact_assessment": sections.get("impact_assessment", ""),
            "timeline": sections.get("timeline", ""),
            "root_cause_analysis": sections.get("root_cause_analysis", ""),
            "contributing_factors": sections.get("contributing_factors", ""),
            "detection_response": sections.get("detection_response", ""),
            "what_went_well": sections.get("what_went_well", ""),
            "what_could_improve": sections.get("what_could_improve", ""),
            "action_items": sections.get("action_items", []),
            "lessons_learned": sections.get("lessons_learned", ""),
        },
    }
    return json.dumps(output, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate blameless incident postmortems using AI (Claude or Ollama)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Interactive mode
  python generate.py --interactive --title "API Outage Jan 15"

  # From YAML timeline file
  python generate.py --timeline examples/sample_incident.yaml

  # With logs and metrics context
  python generate.py --timeline incident.yaml \\
      --logs /var/log/app.log \\
      --metrics-screenshot "Error rate peaked at 47% at 14:32 UTC; DB connections maxed at 14:28"

  # Output as HTML
  python generate.py --timeline incident.yaml --format html --output report.html

  # Override model
  python generate.py --interactive --model claude-sonnet-4-5 --format json
        """,
    )
    parser.add_argument("--timeline", metavar="FILE", help="YAML file with incident timeline")
    parser.add_argument("--logs", metavar="FILE", help="Log file to include as context")
    parser.add_argument(
        "--metrics-screenshot",
        metavar="DESC",
        help="Text description of what metrics graphs showed",
    )
    parser.add_argument("--interactive", action="store_true", help="Prompt for incident details interactively")
    parser.add_argument("--output", metavar="FILE", help="Output file path (default: postmortem_TIMESTAMP.EXT)")
    parser.add_argument(
        "--format",
        choices=["md", "html", "json"],
        default="md",
        help="Output format: md (default), html, json",
    )
    parser.add_argument("--model", metavar="MODEL", help="Override the LLM model (e.g., claude-sonnet-4-5)")
    parser.add_argument("--title", metavar="TITLE", help="Incident title for the postmortem header")
    args = parser.parse_args()

    has_input = any([args.timeline, args.interactive, args.logs, args.metrics_screenshot])
    if not has_input:
        console.print(
            "[red]Error: provide at least one input: --timeline, --interactive, --logs, or --metrics-screenshot[/red]"
        )
        parser.print_help()
        sys.exit(1)

    # --- Load inputs ---
    timeline_data: dict[str, Any] | None = None
    if args.timeline:
        try:
            timeline_data = load_timeline_yaml(args.timeline)
        except (OSError, ValueError) as exc:
            console.print(f"[red]Failed to load timeline: {exc}[/red]")
            sys.exit(1)

    log_content: str | None = None
    if args.logs:
        try:
            log_content = load_log_file(args.logs)
        except OSError as exc:
            console.print(f"[red]Failed to load log file: {exc}[/red]")
            sys.exit(1)

    interactive_answers: dict[str, str] | None = None
    if args.interactive:
        interactive_answers = interactive_mode()

    # --- Resolve title ---
    title = args.title
    if not title and timeline_data:
        title = timeline_data.get("incident", {}).get("title", "")
    if not title and interactive_answers:
        desc = interactive_answers.get("description", "")
        title = f"Incident: {desc[:60]}" if desc else ""
    if not title:
        title = "Incident Postmortem"

    incident_id = f"INC-{datetime.utcnow().strftime('%Y%m%d-%H%M')}"

    # --- Build context ---
    context = build_context(
        timeline_data=timeline_data,
        log_content=log_content,
        metrics_desc=args.metrics_screenshot,
        interactive_answers=interactive_answers,
        title=title,
    )

    if not context.strip():
        console.print("[red]No context built from the provided inputs.[/red]")
        sys.exit(1)

    # --- Generate ---
    system_prompt = load_system_prompt()
    try:
        raw_response = generate_postmortem(system_prompt, context, model=args.model)
    except Exception as exc:  # noqa: BLE001
        console.print(f"[red]LLM generation failed: {exc}[/red]")
        sys.exit(1)

    # --- Parse & render ---
    sections = parse_sections(raw_response)
    fmt = args.format

    if fmt == "md":
        content = render_markdown(sections, title, incident_id)
    elif fmt == "html":
        content = render_html(sections, title, incident_id)
    else:
        content = render_json(sections, title, incident_id)

    # --- Write output ---
    ext = {"md": "md", "html": "html", "json": "json"}[fmt]
    timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    output_path = Path(args.output) if args.output else Path(f"postmortem_{timestamp}.{ext}")

    output_path.write_text(content, encoding="utf-8")
    console.print(f"\n[bold green]✅ Postmortem written to: {output_path}[/bold green]")
    console.print(f"[dim]Incident ID: {incident_id}  |  Format: {fmt}  |  Sections parsed: {len([k for k in sections if k != 'raw'])}[/dim]")


if __name__ == "__main__":
    main()
