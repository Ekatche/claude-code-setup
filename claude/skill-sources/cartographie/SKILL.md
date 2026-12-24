---
name: cartographie
description: Use when the user wants to map a project or understand how its pieces fit together — "cartographie", "cartographier ce projet", "schéma des flux", "qui parle à qui", "data flow", "sens du mapping", "règles de synchronisation", "quels champs sont mappés", onboarding on an integration, sync, ETL or multi-tool project, or documenting the architecture for a newcomer. Produces docs/CARTOGRAPHIE.md with the context (why the project exists, what its words mean), simple Mermaid visuals, the tools and their role, and per-flow synchronization rules and field mappings with their direction — and nothing else (no FAQ, glossary, recommendations or other annex content). Also exports the map to a PDF to send to a client or to another team ("version PDF de la cartographie", "à transmettre au client", "pour l'équipe"). Use it even when the user only says "explique-moi comment ce projet fonctionne" on a project with several systems. Portable across Claude Code and Antigravity (agy).
allowed-tools:
  - Read
  - Write
  - Edit
  - Glob
  - Bash
  - AskUserQuestion
---

# cartographie

Act as the engineer who draws the one page a newcomer needs before touching the project.

## What a map is

A map answers five questions, and only these:

0. **Why** does the project exist, and what do its words mean?
1. **Which tools** are involved, and what is each one for?
2. **Who talks to whom**, and in which direction?
3. **By which rules** does each flow run (when, on what, create / update / delete)?
4. **Which data** moves: source field, target field, matching key.

Everything else is not the map. A reader cannot tell structure from commentary when both sit
in the same document, so commentary stays out — even when it is true and useful.

## Output

One file: `docs/CARTOGRAPHIE.md`, in the language of the project's documentation (French by
default). If the file exists, update it in place and keep its structure.

Use exactly these sections, in this order:

```markdown
# Cartographie du projet

<Two lines: what the page shows, and the date of the state described.>

## Contexte
<3 to 6 lines: what the organisation does, the need each flow answers, what runs today and
what is being built.>

### Vocabulaire
| Terme | Ce que c'est ici |

## Vue d'ensemble
<One sentence, then ONE Mermaid diagram of all systems and flows.>

## Outils
| Outil | Rôle | Responsable |

## Flux 1 · <nom> : <source> → <cible>
<Script or component that runs it, one line.>

### Règles de synchronisation
| Règle | Valeur |

### Mapping
| Source <système> | Cible <système> | Clé de rapprochement | Champs écrits |

## Flux 2 · ...

## Sources
<Files and documents the map was built from.>
```

A section outside this list is added only when the user asks for it by name in their request
(for example "ajoute les contrôles"). Drop the `Responsable` column when the project has a
single owner.

### Context and vocabulary

A diagram shows arrows, not reasons. A reader who does not know why the project exists, or
what a "fiche" or an "encart" is, cannot read the flows. `Contexte` comes first for that
reader, in words a person outside the project understands:

- what the organisation does, in one sentence;
- the need each flow answers: who needs which data, where, and for what;
- what is in production and what is being built. For work in progress (a control, a
  migration, a test campaign), say what it is for.

Take these facts from the README, the specifications or the user. No history, no opinion.
When a document and the code disagree, describe what the code does and report the
disagreement in the reply.

`Vocabulaire` defines the words of the map itself: every business term, product name or
internal code that a diagram, a rule or a mapping uses and that a newcomer would not know.
One line per term: what it is in this project, and how it relates to another term when that
is the point ("un lot appartient à une propriété").

- Only terms the page uses, about 12 at most. A term absent from the page gets no row: this
  keeps the table from growing into a glossary of the whole domain.
- Tools are described in `Outils`, not here.
- A technical word gets a row only when a rule cannot be read without it.
- When the sources do not give the meaning of a term, do not guess it: leave it out of the
  table and ask the user in the reply.

### What stays out

FAQ, a glossary of the whole domain, history, changelog, recommendations, risks, open questions, next steps,
roadmap, test strategy, installation or run instructions, troubleshooting, conclusions.

These belong in the README, an ADR or a plan. If the exploration surfaces something the user
should know — a contradiction between two sources, a flow that looks broken, a rule nobody
documented — say it in the chat reply, not in the file.

## Process

### 1. Find the systems and the flows

Read before drawing: the project's convention files, the README files, `docs/adrs/README.md`
if present, the entry points, the scheduler or pipeline definitions, and the configuration
(names of environment variables only, never their values). When the user points to an
external source (a data model on a shared drive, a diagram in a chat tool), read it and list
it under `Sources`.

A flow is one direction between two systems. A two-way sync is two flows, because each
direction has its own rules.

### 2. Fill the rule sheet of each flow

Take every line from the code or from a document, never from a guess. When a rule cannot be
established, write `Non déterminé` in the cell: an honest blank is clearer than a plausible
invention.

| Règle | What to establish |
|---|---|
| Sens | Which system writes into which. State it as a sentence |
| Déclenchement | Schedule, event, or manual. With the frequency |
| Périmètre | Which records are in scope (filter, exclusions) |
| Clé | The field that matches a source record to a target record |
| Création | Are missing records created in the target? |
| Mise à jour | What is overwritten, and what is never touched |
| Suppression | What happens in the target when a record disappears at the source |
| Conflit | Which side wins when both changed (only if both sides can write) |

Add a line only for a rule that exists in this project (a freeze, a protected field, a
weekly full reload). Leave out lines that do not apply.

### 3. Write the mapping of each flow

- One row per object or table. Name the source system and the target system in the header,
  so the direction is readable without the title.
- Always give the matching key.
- Up to about 12 fields: list them. Beyond that: group them by purpose ("identité",
  "adresse", "dates") and name the file that holds the full list. A 200-row field dump is
  not a map.
- A field written by another tool than the flow (a text added by hand, by an AI job) gets
  its own row with who writes it: ownership is part of the mapping.

### 4. Draw simple visuals

The overview diagram is what most readers will look at. Keep it readable in ten seconds:

- `flowchart LR`, one node per **system** (a tool, a database, a site) — never a file, a
  function or a table. At most about 10 nodes.
- A `subgraph` only when one system holds zones the flows distinguish (schemas of a database).
- Every arrow carries a label: what flows, and how often. An unlabeled arrow says nothing.
- Number the flows in the labels (`1 · aller`) with the numbers of the flow sections.
- Solid arrow: in production. Dotted arrow (`-.->`): planned or being built. Say so in one
  line under the diagram.
- No colors, no styling, no icons. Put every label in double quotes; use `<br>` for a line
  break.

Add one more diagram inside a flow section only when a grouping or a transformation cannot
be said in a sentence (several source records merged into one target record). No sequence
diagrams, no class diagrams.

### 5. Write plainly

The reader is new to the project. Describe each tool by what it does here, in one line.
Short sentences, the project's own names for things, one name per thing. No abbreviations
the project does not use.

### 6. Check before handing over

- Run `python3 <skill dir>/scripts/check_map.py docs/CARTOGRAPHIE.md`. It checks the section
  list, that each flow has its rules and its mapping, and the Mermaid blocks (rendered when
  `npx` and a Chrome binary are available, counted otherwise). Fix what it reports. For a
  section the user asked for by name, add `--allow "<section title>"`.
- Every arrow of the overview has a flow section, and every flow section has an arrow.
- No secret, token, password or personal data anywhere in the file.

Then reply in the chat with the file path and, separately, anything found that does not
belong in the map.

## PDF copy for a client or another team

Make one only when the user asks for it. The Markdown file stays the source: the PDF is a
copy, made again after each change and never edited by hand. Run `check_map.py` first (step
6): a map that fails the check is fixed before it is exported.

```bash
uv run <skill dir>/scripts/export_pdf.py docs/CARTOGRAPHIE.md --title "Cartographie — <project name>"
```

- `--title`: the file's own title names no project, and a PDF travels without the repository
  around it. Take the project name from the README title; ask when it is not clear.
- `--omit "Sources"` when the reader cannot open what the section lists (repo files, internal
  channels). Repeat the flag for each section the user wants to keep for the team.
- `-o <path>` to write somewhere else than next to the Markdown file.

The script draws the diagrams, sets the whole document in landscape when a diagram is too
wide for a portrait page, drops the links to repo files and numbers the pages. It needs `uv`, `npx` and
Chrome, and says so when one is missing.

Then look at every page of the PDF as an image (read the PDF with the file-reading tool, or
turn its pages into images). A diagram too small to read or a table that
overflows is fixed in the Markdown (fewer nodes, shorter labels, fewer columns), then
exported again.

A PDF leaves the team, so reread it as its reader. In the reply, give the PDF path and list
what a reader outside the team would see and may not need: people's names, account
identifiers, internal host names, file paths. The user decides what to remove; do not send
the PDF yourself.

## Projects without a synchronization

The same page works for an application: the flows are the exchanges between its parts
(front → API, API → database, API → external service). Name the rules section
`### Règles du flux` and keep the same sheet: direction, trigger, scope, key, write behaviour.
