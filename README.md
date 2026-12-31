# Tender Agent

A multi-agent LLM system that reads Turkish public tender notices, extracts their eligibility criteria with source quotes, checks those quotes, and ranks the tenders for each company. It never submits a bid: a person makes the final choice.

Course project for SENG 456 (Agent Orchestration and Multimodal Systems), OSTİM Technical University. Built by a team of 5. The interface and prompts are in Turkish.

## How it works

```
scan -> read (per notice) -> verify -> critique (per notice) -> orchestrate -> screen (company x notice) -> rank -> report (per company) -> person
             ^                                                     |
             +---------------- read again, 2 rounds at most -------+
```

| Step | Type | What it does |
|---|---|---|
| Scan | Code | Downloads tender notices from the Official Gazette and reads manually added files |
| Read | LLM, parallel | Turns each notice into structured criteria, each with a quote from the text |
| Verify | Code | Checks that every quote appears in the notice |
| Critique | LLM, parallel | Checks in a separate context whether the quote supports the criterion |
| Orchestrate | LLM + code limits | Decides whether a problematic notice is read again or accepted with a flag |
| Screen | LLM, parallel | Scores each notice from 0 to 100 against a company profile |
| Rank and report | Code + LLM | Sorts the tenders and writes a short briefing for each company |
| Choose | Person | The graph pauses until the user selects tenders |

## Design choices

- **Limits live in code, not in prompts.** Re-read rounds, parallel calls and graph steps are capped, and scoring rules are enforced after the model answers.
- **Failures stay visible.** If one LLM call fails, the run continues and the item is marked as an error.
- **Model output is checked.** Responses must match a Pydantic schema, and invented notice IDs are dropped.
- **Results are cached,** so an interrupted run continues without repeating finished LLM calls.

## Results

One run on 27 Official Gazette notices (9-11 December 2026) and 3 fictional companies, with an empty cache and up to 4 parallel calls:

| Setup | Time | Cost | Quotes found in the text | Screening decisions matching Opus |
|---|---|---|---|---|
| Claude Opus 5.5 | 139 s | $2.19 | 223/223 | 81/81 |
| Claude Sonnet 5.5 | 120 s | $1.12 | 157/158 | 80/81 |
| Claude Haiku 5.5 | 86 s | $0.06 | 107/114 | 77/81 |
| Opus reading + Haiku screening | 46 s* | $0.03* | 223/223 | 78/81 |

\* Screening and reports only. The Opus reading results were reused, so their time and cost are not included.

These numbers measure quote matching and agreement between models, not accuracy. The pairs in `prototip/olcum/etiketler.csv` have not been labeled by hand yet, so there is no precision or recall figure.

## Tech stack

Python 3.11+, LangGraph, Claude API (Anthropic SDK), Pydantic, Streamlit, httpx, BeautifulSoup, pypdf, uv

## Run locally

Requires [uv](https://docs.astral.sh/uv/) and an Anthropic API key. LLM runs cost money.

```bash
cd prototip

uv run python test_orkestre.py            # 8 tests, no LLM calls
uv run calistir.py --sadece-tara --gun 3  # list notices, no LLM calls

export LLM_BACKEND=api
export ANTHROPIC_API_KEY=your-key
uv run streamlit run app.py               # web interface
uv run calistir.py --gun 3                # command line
```

To add a notice yourself, put a `.txt`, `.md` or `.pdf` file in `prototip/ilanlar_elle/`.

## Scope and limitations

- The scanner covers the Official Gazette only. Notices from other sources are added by hand.
- It analyzes notices, not full tender specifications.
- The company profiles in `prototip/firmalar/` are fictional.
- The project does not bypass bot protection or imitate a browser.

## Team

Built together by a team of 5. Claude Code was used as a coding assistant during development; its project hooks are in `.claude/`.
