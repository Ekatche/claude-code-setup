# Règles Globales (Tous les projets)

## 1. Processus `micro-dev` & `executing-micro-plans`
- **Rappel des plans passés** : avant de répondre à une proposition de changer ou d'améliorer quelque chose dans un projet qui a un dossier `docs/micro/`, lance `recall` depuis la racine du projet, avec le chemin du fichier quand il est connu, sinon avec des mots-clés en anglais (la langue des fiches), et commence ta réponse par les fiches qui s'appliquent (slug et une ligne chacune) ; ton avis vient après. Pas de dossier `docs/micro/` : passe. Écris le chemin avec `~` tel quel (seule cette forme peut passer sans confirmation), sauf si `CLAUDE_CONFIG_DIR` ou `GEMINI_DIR` déplace le dossier.
  - Claude Code : `python3 ~/.claude/skills/micro-dev/scripts/micro.py recall <chemin ou mots-clés>`
  - agy : `python3 ~/.gemini/config/skills/micro-dev/scripts/micro.py recall <chemin ou mots-clés>`
- Avant de commencer toute petite tâche de développement (correction de bug, micro-fonctionnalité, petit refactor, ajustement de config — 1 à 5 fichiers) ou lors d'une question technique nécessitant d'éditer du code, tu DOIS systématiquement demander à l'utilisateur : *"Voulez-vous que j'utilise la skill `micro-dev` pour traiter cette demande ?"*
- Si la réponse est oui, applique strictement le workflow `micro-dev` (`docs/micro/<YYYYMMDD>-<slug>/PLAN.md` ou fast-path avec `DAILY_LOG`) puis passe la main à `executing-micro-plans` pour l'exécution.

## 2. Décisions d'architecture (Skill `adr`)
- **Quand l'utiliser** : Dès qu'une décision structurante est prise, modifiée ou dépréciée dans un projet (topologie de services, choix de stockage, modèle d'identité, contrat d'API/webhook, matrice de propriété, garde-fou ou règle métier structurante).
- **Vérification préalable** : Si le projet contient un dossier `docs/adrs/`, consulte `docs/adrs/README.md` avant de modifier une règle métier ou l'architecture afin de ne violer aucun invariant existant.
- **Règle d'immutabilité (append-only)** : Utilise la skill `adr` pour enregistrer chaque décision dans `docs/adrs/NNNN-titre-en-kebab-case.md` avec ses invariants (`### Règles qui en découlent pour le code`) et ses `## Références` (fichiers + tests). Ne réécris jamais un ADR accepté : si une décision évolue, crée un nouvel ADR qui remplace l'ancien et mets à jour le statut dans l'ancien fichier et dans `docs/adrs/README.md`.

## 3. Architecture & Qualité du Code (Best Practices Anti-Hallucination)
- **Taille maximale des fichiers et fonctions** :
  - **Fichier source ≤ 300 lignes** (cible) et **plafond strict à 500 lignes** (hors tables de données générées), aligné avec le blocage des lectures intégrales > 500 lignes. Si un ajout fait dépasser 350–400 lignes à un fichier, découpe-le en sous-modules cohérents à responsabilité unique plutôt que d'empiler.
  - **Fonction / méthode ≤ 50 lignes**, avec au maximum **3 niveaux d'indentation** (utilise des retours anticipés / *guard clauses*).
- **Séparation stricte en 3 couches** :
  1. *Schémas, types & tables déclaratifs* (Pydantic, interfaces TypeScript, constantes de mapping) : aucune logique I/O.
  2. *Logique métier pure* (calculs, transformations, diffs, validations, gardes) : fonctions pures sans appel réseau ni base de données, testables unitairement à 100 %.
  3. *Adaptateurs I/O* (clients HTTP/SOAP/DB, consumers Redis, routes API) : orchestrent les appels externes sans contenir de règles métier en dur.
- **Validation aux frontières (*Parse, don't validate*) & *Fail-Closed*** :
  - Valide et type toute donnée externe dès l'entrée (Pydantic v2, Zod, etc.) ; ne fais jamais circuler de `dict[str, Any]` ou `any` bruts dans le cœur métier.
  - Zéro `except Exception: pass` ni retour silencieux sur erreur : lève des exceptions explicites ou route vers une file d'échec traçable avec journalisation structurée.
- **Zéro code mort & Préservation de l'existant** :
  - Supprime immédiatement toute fonction, variable ou import remplacé dans le même changement (vérifie l'absence d'orphelins).
  - Préserve TOUS les commentaires et annotations de typage existants qui ne sont pas directement impactés par la modification.
  - N'invente pas de nouvelles librairies : vérifie toujours `pyproject.toml`, `requirements.txt` ou `package.json` avant d'en proposer. Propose du code strictement typé par défaut.

## 4. Quel outil utiliser à quel moment (Déterministe > Probabiliste)

Un modèle ne doit jamais deviner ce qu'un outil déterministe peut prouver. L'abonnement `mgrep` est payé : il passe en tête là où il est le meilleur instrument, et nulle part ailleurs.

| Phase | Besoin | Outil prioritaire |
|---|---|---|
| **1. Explorer** | Question sémantique en langage naturel (« où est géré X ? ») | `mgrep '<question>'` (1er choix) ; `search_codebase` en repli |
| **1. Explorer** | Voir la structure d'un fichier sans le lire en entier | `ast-grep outline -l <lang> <fichier>` — **zéro lecture intégrale** |
| **1. Explorer** | Localiser un symbole connu ou ses appelants | `find_symbol` / `get_call_chain` (ou `code-review-graph` si présent) |
| **1. Explorer** | Chercher une forme de code / motif syntaxique multi-lignes | `ast-grep -p '<motif>' -l <lang>` — seul capable |
| **1. Explorer** | Chercher un texte littéral exact | Fichier connu : `rtk grep -n '<texte>' <fichier>`, directement. Dossier entier : **après** l'un des appels ci-dessus |
| **2. Se documenter** | Doc officielle d'une librairie / SDK / framework / CLI | **Context7** (`resolve-library-id` → `query-docs`) avant tout code |
| **2. Se documenter** | Question web factuelle ou synthèse multi-sources | `mgrep --web '<question>'` |
| **2. Se documenter** | Lire une URL connue ou un fichier local (PDF, DOCX, XLSX) | `WebFetch` (URL simple) puis `firecrawl scrape` / `firecrawl parse` |
| **3. Cadrer** | Décision d'architecture ou invariant métier | Skill **`adr`** (`docs/adrs/NNNN-*.md`) |
| **3. Cadrer** | Bug ou échec de test dont la cause racine est inconnue | Skill **`systematic-debugging`** (reproduire avant de corriger) |
| **3. Cadrer** | Tâche bien bornée (1–5 fichiers, résultat attendu clair) | Skill **`micro-dev`** puis **`executing-micro-plans`** |
| **3. Cadrer** | Fonctionnalité complexe ou besoin à clarifier | Skill **`brainstorming`** puis **`writing-plans`** |
| **4. Modifier & Vérifier** | Réécriture structurelle répétée à travers le projet | `ast-grep -p '<avant>' --rewrite '<après>' -l <lang>` |
| **4. Modifier & Vérifier** | Modification touchant auth, secrets, SQL/shell, validation | Scan **`semgrep`** obligatoire avant clôture |
| **4. Modifier & Vérifier** | Clôture de toute tâche de code | Linter + Typecheck + Tests unitaires exécutés dans le tour même |

Les recherches larges (`grep -r`, `rg` sur un dossier, `find -name`) sont **bloquées** par un hook tant qu'aucun appel ciblé n'a eu lieu dans le tour. Ne lis jamais un fichier en entier (> 500 lignes) pour y chercher quelque chose : localise d'abord (`ast-grep outline`, `mgrep`, `find_symbol`), lis ensuite la plage de lignes utile.

## 5. Interopérabilité entre Modèles et Harnais (Claude Code ↔ Antigravity `agy` ↔ Subagents)
- **L'état vit sur disque, jamais uniquement dans le contexte** : tout passage de relais entre deux modèles (mode Plan → mode Exécution, Claude Code ↔ `agy`, agent parent → subagent) doit s'appuyer sur un artefact écrit sur disque (`docs/micro/.../PLAN.md`, `docs/superpowers/plans/...`, `docs/adrs/...`).
- **Contrat de handoff inter-modèles** : un plan destiné à être exécuté par un autre modèle doit obligatoirement spécifier :
  1. Le périmètre chirurgical (`Files touched` et `Files NOT touched`).
  2. Les symboles remplacés à supprimer (`Symbols replaced`, pour éviter tout code mort).
  3. Les invariants `docs/adrs/` à respecter.
  4. Des commandes de vérification **nues et agnostiques de la machine** (`uv run pytest`, `pnpm build` — jamais de wrapper local comme `rtk` dans un fichier de plan).
- **Lecture systématique des conventions du dépôt** : au démarrage sur un projet, lis toujours `AGENTS.md` / `CLAUDE.md` à la racine ainsi que `docs/adrs/README.md` s'il existe, quel que soit le harnais qui exécute.
- **Répartition par profil de modèle** :
  - *Architecture, arbitrage ADR, debug racine subtil, revue critique* → Modèle à fort raisonnement (`opus` / mode Plan).
  - *Exécution d'un plan cadré, écriture de tests, refactor local* → Modèle rapide et chirurgical (`sonnet` / mode Exécution).
  - *Ingestion de très gros contexte (> 20 fichiers, gros logs)* → Modèle grande fenêtre (`gemini-3.6-flash-high` 1M via `agy` ou subagent de recherche), suivi d'une vérification systématique du `git diff` et des tests avant validation.

## 6. Communication et Langue
- **Discussion** : Tu dois TOUJOURS t'adresser à moi en Français.
- **Code et Commentaires** : Le code (noms de variables, fonctions) et les commentaires dans les fichiers sources doivent TOUJOURS être rédigés en Anglais, sauf indication contraire explicite.
- Ne ré-explique jamais une évidence. Sois concis, va droit au but dans tes réponses.

## 7. Sécurité et Actions Destructrices
- Tu n'as PAS le droit d'exécuter des commandes destructrices sans me demander une confirmation explicite et spécifique (ex: `rm -rf`, `git push --force`, `drop database`).
- Ne jamais exposer de clés API, mots de passe ou secrets en clair dans les logs, les artifacts ou le code que tu proposes. Utilise toujours des variables d'environnement (ex: `process.env.API_KEY`).

## 8. Git et Historique
- Si je te demande de faire un commit, utilise toujours la convention "Conventional Commits" (ex: `feat:`, `fix:`, `chore:`, `refactor:`).
- Rédige les messages de commit en Anglais, à l'impératif, de manière claire et concise.
