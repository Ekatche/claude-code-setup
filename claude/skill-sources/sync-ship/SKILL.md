---
name: sync-ship
description: Pre-commit verification pipeline for sync repositories in any language — runs typecheck, lint, tests, architectural code review, and drafts a Conventional Commit message without committing. Portable across Claude Code and Antigravity (agy).
allowed-tools:
  - Read
  - Glob
  - Bash
  - Task
---

# Sync Ship — Pre-Commit Quality Gate

Prépare les changements courants pour un commit propre et vérifié. Exécute les étapes **en séquence** et **STOP dès la première erreur**. Ne committe jamais automatiquement.

## Étape 1 — Détecter les checks du projet

Lire les manifestes et la config du dépôt (`AGENTS.md`, `CLAUDE.md`, `package.json`, `pyproject.toml`, `Makefile`, `Cargo.toml`, `go.mod`, `pom.xml`, `build.gradle`, `*.csproj`) pour identifier les commandes exactes de :
1. Vérification de types (ex. `pnpm typecheck`, `mypy`/`pyright`, `go vet`, `cargo check`, `dotnet build`)
2. Lint & formatage (ex. `pnpm lint`, `ruff check`, `golangci-lint`, `cargo clippy`)
3. Suite de tests (ex. `pnpm test`, `pytest`, `go test ./...`, `cargo test`)

## Étape 2 — Exécuter Typecheck → Lint → Tests (dans le tour même)

1. Lancer le **typecheck** → zéro erreur tolérée.
2. Lancer le **linter / formatter check** → zéro erreur ni contournement.
3. Lancer les **tests** → tous verts, zéro test désactivé sans justification, vérifier qu'aucune régression n'apparaît.

En cas d'échec à l'une des étapes : **STOP**, signaler l'erreur exacte et corriger avant de poursuivre.

## Étape 3 — Lister le périmètre modifié

```bash
git status --short
git diff --name-only HEAD
git diff --name-only --cached
```

Vérifier qu'aucun fichier sensible (`.env`, clé, export client non anonymisé) ni code mort n'est présent.

## Étape 4 — Review architecturale (`sync-code-reviewer`)

Invoquer `sync-code-reviewer` (ou appliquer intégralement sa checklist) sur les fichiers modifiés identifiés à l'étape 3 :
- Isolation des couches hexagonales & respect des `docs/adrs/`
- SOLID & typage strict aux frontières
- Résilience (circuit breaker, retry, `Retry-After`, atomic write, idempotence)
- Sécurité & observabilité (zéro PII/secret dans les logs, `event` + `runId`)
- Tests mis à jour pour chaque comportement modifié

## Étape 5 — Résultat et proposition de commit

- Si le verdict est **`❌ REFACTOR REQUIS`** :
  - Lister les points bloquants et fixes nécessaires.
  - **Ne pas** proposer de message de commit ni stager de fichiers.

- Si le verdict est **`✅ APPROUVÉ`** ou **`⚠️ CHANGEMENTS MINEURS`** :
  - Rappeler les éventuels `⚠️` mineurs s'il y en a.
  - Proposer un message **Conventional Commits**, à l'impératif, concis, **dans la langue des commits existants du dépôt** (`git log --oneline -10` ; anglais si l'historique ne tranche pas) :

```text
<type>(<scope>): <description concise à l'impératif>
```

Types : `feat` | `fix` | `refactor` | `test` | `docs` | `chore`
Scopes usuels : `domain`, `application`, `infrastructure`, `entrypoints`, `tests`, `config`

**Attendre la validation explicite de l'utilisateur avant tout `git commit`.**
