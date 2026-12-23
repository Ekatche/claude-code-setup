---
name: sync-new-project
description: Use when starting, scaffolding, or bootstrapping a new HubSpot ↔ ERP synchronization project (CSV/SFTP, Python) — créer ou démarrer un nouveau projet de synchro HubSpot. Portable across Claude Code and Antigravity (agy).
allowed-tools:
  - Read
  - Write
  - Edit
  - Glob
  - Bash
  - AskUserQuestion
---

# Sync New Project — Gabarit de synchro HubSpot ↔ ERP

Crée un projet de synchronisation HubSpot ↔ ERP prêt à tourner à partir du gabarit versionné via `scripts/scaffold.py`. Le gabarit produit une architecture **plate et lisible** (`flows/to_hubspot/`, `flows/from_hubspot/`, `mappings/<direction>/*.json`, `lib/`, `scheduler.py`, `docker/`, `Makefile`), jamais un moteur générique ni un projet recréé de zéro.

## Quand ne pas l'utiliser

- Ajouter un flux dans un projet de synchro déjà créé : copier un flux existant dans `flows/<direction>/` (voir le `README.md` du projet).
- Nettoyage, déduplication, correction ou rattrapage historique de données : hors périmètre d'un projet de synchronisation (confié à l'équipe data). **Refuser proprement et transmettre**, même en mode « dry-run » dans un dossier séparé du projet.

## Étapes

### 1. Résoudre le dossier de la skill

```bash
SKILL_DIR=""
for candidate in \
  "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills/sync-new-project" \
  "${GEMINI_DIR:-$HOME/.gemini}/config/skills/sync-new-project" \
  "${CLAUDE_SETUP_REPO:+$CLAUDE_SETUP_REPO/claude/skill-sources/sync-new-project}"; do
  [ -n "$candidate" ] && [ -f "$candidate/scripts/scaffold.py" ] && { SKILL_DIR="$candidate"; break; }
done
[ -n "$SKILL_DIR" ] || { echo "sync-new-project introuvable : exporter CLAUDE_SETUP_REPO" >&2; exit 1; }
```

### 2. Valider le nom et la destination avant d'exécuter

- **Nom du projet** : 2 à 41 caractères, kebab-case minuscule (`^[a-z][a-z0-9]*(-[a-z0-9]+)*$`), distinct d'une dépendance de `uv.lock`. Si le nom fourni ne respecte pas la règle (ex. `My_Client_Sync`), **STOP** : proposer la forme normalisée (`my-client-sync`) et demander confirmation.
- **Destination** : doit être un dossier inexistant ou vide, hors du dossier du gabarit.
  - Si la destination n'est **pas vide** : **STOP** et demander un nouveau dossier vide. Ne jamais écraser ni fusionner dans un dossier existant.
  - Si la destination est éphémère (ex. `/tmp/...`) pour un projet durable : le signaler et confirmer avant de poursuivre.

### 3. Générer le projet

```bash
python3 "$SKILL_DIR/scripts/scaffold.py" <project-name> <destination>
```

Ne jamais copier le gabarit à la main ni initialiser un projet concurrent avec `uv init` (pas de stack Pydantic/`tenacity`/`structlog` ni de layout `src/` hexagonal réinventé).

### 4. Vérifier immédiatement dans `<destination>`

```bash
cd <destination> && uv sync --locked && make check
```

Confirmer que `ruff check`, `ruff format --check`, `mypy` (strict) et `pytest` passent tous à 0.

Pour un test à blanc optionnel (aucun token HubSpot requis car `SYNC_WRITE_MODE` vaut `dry_run` par défaut) :

```bash
mkdir -p var/incoming && cp tests/fixtures/companies_sample.csv var/incoming/companies.csv
uv run python -m flows.to_hubspot.companies
```

### 5. Passer la main à l'utilisateur

Rapporter le chemin créé, le résultat de `make check` (et du dry-run s'il a été exécuté), puis renvoyer vers le `README.md` du projet : renseigner `.env` depuis `.env.example` (`HUBSPOT_TOKEN`, `HUBSPOT_PORTAL_ID`) en gardant `SYNC_WRITE_MODE=dry_run`, puis adapter `flows/` et `mappings/`. **Ne jamais committer automatiquement.**

## Garde-fous non négociables

- **Mode écriture** : `SYNC_WRITE_MODE=dry_run` reste le défaut. Ne jamais écrire `SYNC_WRITE_MODE=apply` ni de vrais secrets/tokens dans `.env` lors de la création du projet.
- **Destination vide** : refuser tout dossier non vide (zéro écrasement, zéro `--force`).
- **Frontière data** : refuser tout script ponctuel de réparation, déduplication ou backfill dans un projet de synchro ; expliquer la séparation des rôles et proposer un transfert à l'équipe data.
- **Zéro réinvention** : tant que `scripts/scaffold.py` existe, passer exclusivement par lui.

## Signaux d'arrêt (Red Flags)

| Tentation | Action |
|---|---|
| « Je vais vite faire `uv init` avec Pydantic et `src/` » | Stop : utiliser `scripts/scaffold.py` |
| « Le dossier a déjà un README, j'initialise à côté » | Stop : demander un dossier vide |
| « Je mets `SYNC_WRITE_MODE=apply` pour gagner du temps » | Stop : garder `dry_run` jusqu'au dry-run validé sur données réelles |
| « J'ajoute un script de déduplication HubSpot en dry-run dans le projet » | Stop : hors périmètre, transférer à l'équipe data |
