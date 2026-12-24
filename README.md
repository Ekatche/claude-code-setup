# claude-code-setup

Reconfigure à l'identique, sur une machine neuve, les deux harnais de
développement assistés par IA utilisés ici : **Claude Code** (`~/.claude/`)
et **Antigravity / agy** (`~/.gemini/`).

## Ce que ce repo contient

- `claude/` : `CLAUDE.md`, `RTK.md`, `CONTEXT.md`, les hooks Claude Code, les
  agents (dont les spécialistes sync CRM/ERP multi-langages `sync-*`,
  `hubspot-specialist`, `akuiteo-specialist`, `sftp-file-specialist`, `sylob-specialist`,
  `odoo-specialist`, `sagex3-specialist`), les sources
  de skills partagées (`micro-dev`, `executing-micro-plans`, `adr`,
  `sync-new-usecase`, `sync-new-port`, `sync-audit`, `sync-ship`,
  `sync-debug`, `sync-new-project`, `sync-new-specialist`, `senior-ai-engineer`, `senior-backend`,
  `senior-frontend`, `senior-fullstack`, `cartographie`), deux skills propres à Claude Code
  (`claude-automation-recommender`, qui recommande hooks, subagents, skills, plugins et serveurs MCP
  pour un projet, et `claude-automation-applier`, qui applique les recommandations retenues), et un
  `settings.json` scrubbé (chemins absolus remplacés par des variables d'environnement).
- `gemini/` : `GEMINI.md`, `AGENTS.md`, les hooks agy portant le même contrat
  que leurs équivalents Claude Code, les skills agy (dont deux nouvelles,
  `code-search` et `ast-grep-search`, qui documentent la doctrine de choix
  d'outil « par compétence »), et un modèle `mcp_config.json.example` sans
  aucune clé.
- `manifest.json` : la liste des marketplaces, plugins, CLI et dépendances
  Python attendues.
- `bootstrap.sh`, `sync.sh`, `drift-check.sh` : les trois scripts qui
  installent, resynchronisent et auditent la configuration (détail plus bas).
- `scrub-check.sh` : le garde-fou sécurité, exécuté en pre-commit et en CI.
- `tests/test-references.py` : exécuté en CI, il échoue quand une skill ou un
  agent cite quelque chose qui n'existe plus (fichier joint, outil, serveur
  MCP, plugin absent de `manifest.json`), quand un agent n'est pas routé dans
  `claude/CONTEXT.md`, ou quand il épingle un identifiant de modèle au lieu
  d'un alias.
- `claude/freshness.json` et `freshness-check.py` : le registre des fichiers
  qui portent des faits externes datés (versions d'API, commandes), avec la
  date de leur dernière vérification et leurs sources (détail plus bas).
- `claude/skill-sources/claude-automation-applier/scripts/router.py` : écrit,
  dans le fichier d'instructions d'un projet (`AGENTS.md` s'il est importé par
  `CLAUDE.md`, sinon `CLAUDE.md`), un bloc de routage généré depuis ses
  `.claude/agents`, `.claude/skills` et `.claude/commands`. `--check` échoue
  quand le bloc ne correspond plus aux fichiers. Rien n'est modifié hors des
  deux marqueurs. Testé par `tests/test-router.py`.
- `tests/test-inventory.py` : l'inventaire du recommender liste les hooks sans
  les valeurs qu'ils portent (affectations, en-têtes, identifiants, chemin et
  paramètres d'URL, dossiers).
- `tests/test-cartographie-scripts.py` : `npx` part du dossier temporaire, le
  HTML brut d'une carte sort en texte dans le PDF, la page porte une CSP et
  Chrome garde son sandbox. Demande le paquet `markdown`.
- `claude/skill-sources/sync-new-project/` : le gabarit d'un projet de synchro HubSpot ↔ ERP
  (un flux par fichier Python, un mapping par fichier JSON, une petite bibliothèque, un conteneur),
  que `scripts/scaffold.py <nom> <dest>` copie et renomme. Testé, budget de taille compris, par
  `tests/test-sync-template.py`.
- `docs/micro/` : les plans micro-dev des changements apportés **à ce repo**.
  Ils décrivent ce qui est amélioré ici et pourquoi. Un plan versionné ici ne
  nomme aucun projet, aucun dépôt applicatif et aucun chemin de module privé —
  l'anecdote qui a motivé un changement se raconte sans nom propre.
  Les mois antérieurs au mois précédent peuvent être condensés, à la main et
  sur décision, par `micro.py compact --apply` en `docs/micro/archive/<YYYY-MM>.md` :
  une fiche par plan, le texte complet restant dans l'historique git.

## Ce que ce repo ne contient pas

- Aucune mémoire, aucun état de session : `MEMORY.md` réel, `state/`,
  `projects/`, `todos/`, `history.jsonl` restent sur la machine, jamais dans
  le repo.
- Aucun secret : pas de clé API, pas de token, pas de fichier
  `mcp_config.json` réel — seulement un `.example` à placeholders.
- Aucun chemin absolu personnel (répertoire utilisateur macOS type `/Users`,
  ou volume externe monté type `/Volumes`), aucun nom de projet privé, aucun
  nom de machine.
- Aucun code tiers vendored : ce repo installe des plugins et marketplaces
  publics via leurs dépôts officiels, il ne les recopie pas. Voir `NOTICE`
  pour l'attribution du contenu qui s'en inspire directement. Une exception :
  `claude-automation-recommender` est un fork modifié de la skill du même nom
  du plugin officiel `claude-code-setup` (Apache-2.0), repris ici pour pouvoir
  le faire évoluer sans que la mise à jour du plugin n'écrase les changements.

## Installation

```bash
git clone <url-de-ce-repo> claude-code-setup
cd claude-code-setup
git config core.hooksPath .githooks
./bootstrap.sh
```

Avant la première installation, lisez **`PREREQUISITES.md`** : la liste des
outils et comptes (payants ou non) à avoir en place, et la procédure pour
renseigner vos propres clés API dans `mcp_config.json`.

`bootstrap.sh` crée des liens symboliques pour tout ce qui est commun entre
les machines (hooks, agents, skills, `CLAUDE.md`/`GEMINI.md`/`AGENTS.md`), et
copie les `settings.json` en fichiers réels indépendants — ils portent des
valeurs propres à chaque machine et doivent rester éditables localement sans
réécrire le repo. Le script est idempotent : le relancer ne casse rien, et
tout fichier préexistant est sauvegardé (`.bak.<horodatage>`) avant d'être
remplacé par un lien.

## `sync.sh` et `drift-check.sh`

Comme les fichiers partagés sont liés par symlink, les éditer sur la machine
édite directement le repo — pas de dérive possible pour eux. `sync.sh`
couvre uniquement ce qu'un symlink ne peut pas couvrir : il scrube et
rapatrie les `settings.json`, régénère `manifest.json` depuis l'état réel des
plugins installés, régénère `mcp_config.json.example` à partir des seuls
*noms* de serveurs MCP réels (jamais leurs valeurs), et signale les fichiers
nés directement sur la machine sans être liés au repo. Il scrube puis vérifie
avec `scrub-check.sh` avant d'écrire quoi que ce soit dans le repo — jamais
l'inverse.

`drift-check.sh` est en lecture seule : il rapporte les écarts entre l'état
réel de la machine et `manifest.json` (plugins, CLI manquantes, fichiers non
liés) sans rien corriger lui-même. Corriger silencieusement transformerait
une information en surprise.

`freshness-check.py` est en lecture seule lui aussi : il liste les fichiers
de `claude/freshness.json` jamais vérifiés, ou vérifiés depuis plus de
`max_age_days` jours (90), avec les sources à relire. Il n'est pas lancé en
CI, parce que son résultat change avec la date et non avec le code. Après
avoir relu un fichier contre ses sources, on met à jour sa date
`last_verified` à la main : elle atteste une vérification réellement faite.
Tout nouvel agent `*-specialist` doit avoir une entrée, sinon
`tests/test-references.py` échoue.

## Commandes courantes

Toutes se lancent depuis la racine de ce repo, sauf mention contraire.

### Mettre à jour

| Besoin | Commande |
|---|---|
| Recevoir sur une machine les changements du repo | `git pull` — les fichiers liés sont à jour aussitôt |
| ↳ le `git pull` a ajouté une skill, un agent ou un hook | `./bootstrap.sh` — crée les liens manquants, idempotent |
| Voir les écarts entre la machine et le repo, sans rien changer | `./drift-check.sh` |
| Ramener dans le repo les `settings.json` et la liste des plugins | `./sync.sh` — scrube et vérifie avant d'écrire |
| Rafraîchir les marketplaces de plugins | `claude plugin marketplace update` |
| Mettre à jour un plugin | `claude plugin update <plugin>@<marketplace>`, puis `./sync.sh` |
| Lister les plugins installés | `claude plugin list` |

### Auditer les skills et les agents

| Question | Commande | Fréquence |
|---|---|---|
| Une référence interne est-elle cassée ? | `python3 tests/test-references.py` | à chaque push (CI) |
| Quels fichiers sont à revérifier contre leurs sources ? | `python3 freshness-check.py` (`--max-age <jours>` pour changer la limite) | à la main, une fois par mois |
| Quelles skills et quels agents servent vraiment ? | `python3 claude/skill-sources/claude-automation-recommender/scripts/usage.py` (`--days <jours>`, `--with-subagents`) — compte les appels dans les transcripts, liste ce qui est installé et jamais appelé | à la main, avant de retirer une skill ou de choisir laquelle reçoit des évals |
| Une skill donne-t-elle encore le bon résultat ? | dans Claude Code : « relance les évals de `<skill>` » — rejoue `evals/evals.json` de la skill avec `skill-creator` | à chaque changement de modèle |
| Un plan passé a-t-il déjà touché ce fichier ou ce sujet ? | `python3 claude/skill-sources/micro-dev/scripts/micro.py recall <chemin ou mots-clés>` — lecture seule, 3 fiches au plus | avant de proposer un changement |
| Quels mois de `docs/micro/` peuvent être condensés ? | `python3 claude/skill-sources/micro-dev/scripts/micro.py compact` — liste seulement ; `--apply` écrit les condensés et supprime les dossiers couverts | à la main, `--apply` sur décision explicite |

Quand `freshness-check.py` liste un fichier : le relire contre les sources
indiquées, le corriger, puis mettre sa date `last_verified` à jour dans
`claude/freshness.json`.

`claude/settings.json` et `gemini/config/config.json` portent une entrée qui
autorise `recall` ; `compact` n'en a pas. Une confirmation peut encore
apparaître pour `recall` :

- seule la forme littérale avec `~`, celle de la règle d'`AGENTS.md` (§ 1),
  correspond à l'entrée ; un appel par chemin absolu, comme celui que fait une
  skill, peut encore demander confirmation ;
- quand `CLAUDE_CONFIG_DIR` ou `GEMINI_DIR` déplace le dossier, l'entrée ne
  correspond plus ;
- l'absence de confirmation n'a été vérifiée en conditions réelles sur aucun
  des deux harnais.

Sur une machine déjà installée, ajoutez l'entrée à la main dans vos deux
fichiers (`bootstrap.sh` ne les copie que s'ils sont absents), et faites-le
avant le prochain `./sync.sh` : il recopie les fichiers de la machine sur
ceux du repo, ce qui retirerait l'entrée du repo.

- `~/.claude/settings.json`, dans `permissions.allow` :
  `Bash(python3 ~/.claude/skills/micro-dev/scripts/micro.py recall *)`
- `~/.gemini/config/config.json`, dans `userSettings.globalPermissionGrants.allow` :
  `command(python3 ~/.gemini/config/skills/micro-dev/scripts/micro.py recall)`

### Équiper un projet

À lancer dans le projet, depuis Claude Code.

| Besoin | Commande |
|---|---|
| Savoir quelles automatisations manquent | `/claude-automation-recommender` — rapport avec un identifiant par recommandation (H1, A1, S1…). Il mesure d'abord l'usage du projet sur 30 jours et cite les compteurs dans ses preuves ; sans transcripts, il écrit `not measured` et travaille sur le code seul |
| Voir cette mesure d'usage seule, sans le rapport | `python3 <ce repo>/claude/skill-sources/claude-automation-recommender/scripts/usage.py --project <projet>` — noms et compteurs seulement, jamais le texte d'un prompt |
| Appliquer des recommandations | « applique H1 et A1 » — déclenche `claude-automation-applier` |
| Vérifier que le bloc de routage du projet est à jour | `python3 <ce repo>/claude/skill-sources/claude-automation-applier/scripts/router.py <projet> --check` |
| Réécrire le bloc de routage | la même commande sans `--check` |
| Auditer les fichiers d'instructions du projet | `/claude-md-management:claude-md-improver` |
| Y consigner ce que la session a appris | `/claude-md-management:revise-claude-md` |

### Tester avant un commit

```bash
./scrub-check.sh <fichiers modifiés>
bash tests/test-scrub-check.sh
bash tests/test-hooks-claude.sh
bash tests/test-hooks-gemini.sh
python3 tests/test-agents.py
python3 tests/test-skills-gemini.py
python3 tests/test-references.py
python3 tests/test-router.py
python3 tests/test-inventory.py
python3 tests/test-usage.py
python3 tests/test-micro.py
python3 tests/test-micro-hook.py
python3 tests/test-sync-template.py
uv run --with 'markdown>=3.5' python tests/test-cartographie-scripts.py
```

## Sécurité

**Ce repo est public.** `scrub-check.sh` tourne en hook pre-commit local
(`.githooks/pre-commit`, activé par `git config core.hooksPath .githooks`) et
en CI (`.github/workflows/ci.yml`) sur chaque push et pull request. Aucune
clé API, aucun chemin absolu personnel, aucun identifiant de machine n'est
censé jamais atteindre un commit — s'il en existe un malgré tout, ce sont des
bugs de `scrub-check.sh` à corriger, pas des exceptions à contourner.

## Attribution

Certaines skills et documents de ce repo s'inspirent de projets tiers sous
licence MIT ou Apache-2.0. Voir `NOTICE` pour le détail des attributions.
