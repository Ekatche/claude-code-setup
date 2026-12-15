---
name: sync-new-specialist
description: Use when creating a new specialized sync agent (ERP, CRM, SaaS connector, or transport protocol such as Sage X3, Odoo, Cegid, SOAP, webhooks) — guides scoping (global vs project-local, software vs protocol), official doc research, language-agnostic drafting from template, wiring into the setup repo, symlink creation, and scrub/test verification. Portable across Claude Code and Antigravity (agy).
allowed-tools:
  - Read
  - Write
  - Edit
  - Glob
  - Bash
  - WebFetch
  - AskUserQuestion
---

# Sync New Specialist — Créer un nouvel agent de synchronisation

Mode opératoire standardisé pour ajouter un agent spécialiste (ERP, CRM, SaaS ou protocole de transport) réutilisable dans n'importe quel langage et sans fuite de données privées.

## Étape 1 — Qualifier le périmètre et la portée

Avant d'écrire quoi que ce soit, répondre à 3 questions :
1. **Nature du spécialiste** (ne jamais mélanger les deux dans un même agent) :
   - **Logiciel / ERP / CRM / SaaS** : `<logiciel>-specialist` (ex. `sagex3-specialist`, `odoo-specialist`, `cegid-specialist`, `salesforce-specialist`).
   - **Protocole / transport** : `<protocole>-specialist` (ex. `soap-specialist`, `webhook-specialist`, `graphql-specialist`).
2. **Portée** :
   - **Global** (réutilisable sur plusieurs projets) → dans le dépôt de setup IA. Résoudre son chemin dynamiquement :
     ```bash
     # Remonte depuis le lien de cette skill (Claude Code, puis agy) : ne dépend d'aucun agent.
     SETUP_REPO="${CLAUDE_SETUP_REPO:-}"
     for link in "$HOME/.claude/skills/sync-new-specialist" "$HOME/.gemini/config/skills/sync-new-specialist"; do
       [ -z "$SETUP_REPO" ] && [ -L "$link" ] && SETUP_REPO="$(cd -P "$link/../../.." && pwd)"
     done
     [ -d "$SETUP_REPO/claude/agents" ] || { echo "Dépôt de setup introuvable : exporter CLAUDE_SETUP_REPO" >&2; exit 1; }
     ```
   - **Local au projet** (règles propriétaires d'un seul client) → `.claude/agents/<nom>.md` dans le projet courant uniquement.
3. **Non-redondance** : vérifier les agents existants dans `$HOME/.claude/agents/` pour éviter tout doublon avec `hubspot-specialist`, `sftp-file-specialist`, `sylob-specialist`, `odoo-specialist` ou `sync-*`.

## Étape 2 — Collecter des faits vérifiés (zéro donnée client)

1. Consulter la documentation officielle (Context7 pour SDK/clients, `mgrep --web`, `WebFetch` sur la doc officielle) pour relever :
   - Mode d'intégration & auth (REST, SOAP, GraphQL, EDI/SFTP, OAuth, API key)
   - Quotas, rate limits, taille de batch, pagination, timeouts typiques
   - Objets principaux, clés d'idempotence et contraintes d'unicité
   - Codes d'erreur fréquents et format des dates/encodages
   - Connecteurs natifs existants vers les CRM/ERP usuels (éditeur du logiciel, marketplace de l'autre système, applications tierces) : qui le construit, abonnement requis, versions et hébergements, objets et sens, limites documentées. Noter l'URL et la date de consultation. Une absence se prouve aussi : dire où et comment on a cherché.
2. Si tu pars d'un projet existant : n'extraire que les **patterns génériques du logiciel**.
   - **Interdit** en global : noms de clients, chemins `/Users/...` ou `/home/...`, URLs internes, préfixes SFTP privés, propriétés métier spécifiques à un seul client, emails réels ou secrets.

## Étape 3 — Rédiger l'agent depuis `references/agent-template.md`

Copier la structure de `references/agent-template.md` et l'adapter :
- **Frontmatter YAML plat obligatoire** : `name:`, `description:`, `tools:` et `model:` chacun sur **une seule ligne** (pas de bloc YAML multiligne `>-`), avec `name` identique au nom de fichier sans `.md`.
- **Modèle** : `sonnet` pour les spécialistes logiciel/protocole (`opus` réservé à l'architecture/revue transverse).
- **Séparation des périmètres** : renvoyer HubSpot à `hubspot-specialist`, SFTP/fichiers à `sftp-file-specialist`, architecture/tests/revue à `sync-architect`, `sync-test-engineer`, `sync-code-reviewer`.
- **Étape 0 obligatoire** : imposer la lecture de `AGENTS.md` / `CLAUDE.md`, `docs/adrs/` et du manifeste du projet avant d'écrire du code.
- **Agnostique en langage** : décrire les règles et invariants conceptuellement, jamais liés à un seul framework. Rester concis (≤ 250 lignes).
- Conserver la section `## Connecteur natif ou synchro sur mesure` (grille commune + faits datés du logiciel) pour tout spécialiste logiciel.
- Conserver le bloc `## Outils et contexte (contrat de cette machine)` pour tout agent global.

## Étape 4 — Câbler dans le dépôt de setup (si agent global)

1. Écrire `"$SETUP_REPO/claude/agents/<nom>-specialist.md"`.
2. Incrémenter `EXPECTED` de `+1` dans `"$SETUP_REPO/tests/test-agents.py"`.
3. Créer le lien symbolique (sans écraser un fichier réel non-symlink) :
   ```bash
   dst="$HOME/.claude/agents/<nom>-specialist.md"
   [ -e "$dst" ] && [ ! -L "$dst" ] && { echo "Refus : fichier réel existant à $dst" >&2; exit 1; }
   ln -sfn "$SETUP_REPO/claude/agents/<nom>-specialist.md" "$dst"
   ```
4. Mentionner l'agent dans `"$SETUP_REPO/README.md"` s'il y a une liste explicite.

## Étape 5 — Référencer dans le projet consommateur (optionnel)

Si pertinent, ajouter une ligne dans le tableau *Agents disponibles — qui invoquer quand* du `AGENTS.md` du projet qui l'utilise.

## Étape 6 — Vérifier avant clôture

Pour un agent global, exécuter dans `"$SETUP_REPO"` :
1. `./scrub-check.sh claude/agents/<nom>-specialist.md tests/test-agents.py README.md` → `0` violation (vérifier que `scrub-patterns.local` est actif).
2. `python3 tests/test-agents.py` → `PASS`.
3. Vérifier que le symlink `$HOME/.claude/agents/<nom>-specialist.md` pointe vers un fichier existant.

**Ne jamais committer ni pousser sans validation explicite de l'utilisateur.**
