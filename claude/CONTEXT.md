# Contrat mémoire & contexte

Plusieurs systèmes de mémoire coexistent sur cette machine. Sans contrat ils se
recouvrent : le même fait finit stocké trois fois, ou nulle part. Un rôle par
outil, pas deux.

## Règle unique

**L'état vit sur disque, jamais uniquement dans le contexte.**

Le contexte est un cache volatil : un auto-compact, un `/clear` ou un crash
l'efface. Tout ce dont la suite du travail dépend doit exister comme fichier ou
comme entrée indexée avant que tu passes à l'étape suivante — pas après.

## Un rôle par outil

| Besoin | Outil | Durée de vie |
|---|---|---|
| Sortie trop grosse pour le contexte | `ctx_execute_file` — analyse dans le sandbox, seul ce que tu log entre | l'appel |
| « Qu'est-ce qui a été décidé / tenté avant ? » | cette session → `ctx_search(sort:"timeline")` ; travail passé du repo → `micro.py recall` (`AGENTS.md` §1) | session, survit au compact ; repo : permanent |
| Fait durable sur l'utilisateur ou le projet | fichier mémoire + ligne dans `MEMORY.md` | permanent |
| État d'un travail en cours | fichier de plan sur disque (micro-dev) | permanent |
| Décision d'architecture, de modèle, de contrat ou de règle métier structurante | skill `adr` → `docs/adrs/NNNN-*.md` + `docs/adrs/README.md` | permanent (versionné dans le repo) |

Ne mets pas un dump brut dans `MEMORY.md` (c'est un index, une ligne par fait).

La capture token-savior (`ts://capture/N`) a été retirée le 2026-08-08 : elle
annonçait des outils de relecture (`capture_search`, `capture_get`) qui
n'existent pas, et `ListMcpResourcesTool` ne renvoie aucune ressource — les
octets partaient dans le contexte **et** dans une capture illisible. Ne pas la
réactiver sans vérifier que la relecture fonctionne.

## Avant de demander à l'utilisateur

Sur reprise de session ou juste après un compact, `ctx_search` avant de poser la
question : décisions, erreurs, plans et prompts utilisateur sont capturés
automatiquement et indexés. Redemander ce qui est déjà indexé coûte un tour et
de la confiance.

## Auto-compact

Le compact déclenche à 400 000 tokens sur **tous les modèles**
(`CLAUDE_CODE_AUTO_COMPACT_WINDOW=400000`, cf. `settings.json`). Relevé de
160 000 à 400 000 le 2026-09-30. Pourquoi :

- le socle fixe (system prompt, définitions d'outils, listes de skills et
  d'agents, fichiers `CLAUDE.md`) pèse ~94K tokens avant le premier appel
  (mesuré le 2026-09-30 sur SmartOF-HS), et le compact ne le réduit pas : à
  160 000 il restait ~65K de travail utile entre deux compacts, à 400 000 ~300K ;
- les modèles utilisés tournent en fenêtre native 1M sur l'API Anthropic
  (Opus 4.7+, Sonnet 5.x, Fable ; sans réglage ils compactent vers ~967K).
  400 000 reste loin de ce défaut : chaque tour renvoie tout le contexte (le
  cache baisse le prix, pas la proportionnalité), et un contexte plus court
  garde moins de vieux résultats d'outils périmés ;
- la fenêtre est plafonnée à celle du modèle : sur un modèle 200K (Haiku,
  Opus via Bedrock/Vertex/Foundry) 400 000 tombe sur la limite dure et le
  compact y devient un sauvetage. Accepté parce que Haiku ne sert qu'à des
  subagents courts ; pour une tâche lourde, lancer l'agent en `sonnet` ou
  `opus` (1M) ;
- `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE` ne peut que baisser le seuil et ne
  s'applique qu'aux sessions qui compactent déjà avant la limite : inutilisé ;
- la variable prime sur `/autocompact`, `--autocompact` et la clé
  `autoCompactWindow` de `settings.json` (doc `env-vars`). Elle n'accepte
  qu'un entier brut de 100 000 à 1 000 000 (`500k` est lu 500 puis ramené à
  100K). `autoCompactWindow` est alignée sur 400000 dans
  `~/.claude/settings.json` pour éviter la confusion, sans effet tant que la
  variable est posée. Lue au démarrage : un changement vaut pour la session
  suivante.

Le compact résume — il ne préserve pas le détail. Ce qu'il doit garder est
écrit dans la section `# Compact instructions` de `~/.claude/CLAUDE.md` (seul
canal documenté ; un hook `PreCompact` ne peut que bloquer, sa sortie
n'atteint pas le résumé). Ce qui n'est pas sur disque au moment du compact est
perdu, y compris à l'intérieur d'un subagent : le seuil s'applique aussi à eux.

`compact-reminder.sh` (UserPromptSubmit) lit l'usage réel dans le transcript
et prévient à 70 % puis 90 % du seuil : c'est le moment d'un `/compact
<focus>` manuel à une frontière de tâche, plus fidèle qu'un auto-compact en
pleine opération.

Conséquence pratique, pas une suggestion : avant toute opération longue
(fan-out de subagents, boucle de build, exploration large), écris l'état
courant dans le fichier de plan. Le hook `SessionStart matcher:compact`
réinjecte des **pointeurs** vers cet état, jamais son contenu.

## Choix d'outil : par compétence, pas par prix

Tenu par les hooks, pas par la bonne volonté. Le principe n'est pas « le moins
cher d'abord » — c'est **le bon instrument d'abord**. L'abonnement Mixedbread
est payé : mgrep passe en tête là où il est le meilleur outil, et nulle part
ailleurs. Dépenser un crédit pour localiser un symbole dont on connaît déjà le
nom, c'est du gaspillage, pas de la priorisation.

### Code

| Besoin | Outil | Rang |
|---|---|---|
| Question sémantique en langage naturel | `mgrep '<question>'` | **1er** |
| ↳ quota épuisé, ou besoin de rester gratuit | `mcp__token-savior__search_codebase` | repli |
| Symbole précis dont tu connais le nom | `mcp__token-savior__find_symbol` | exact, gratuit |
| Appelants / appelés | `mcp__token-savior__get_call_chain` | gratuit |
| Motif structurel (forme de code) | `ast-grep -p '<motif>' -l <lang>` | seul capable |
| Structure d'un fichier | `ast-grep outline -l <lang> <file>` | zéro Read |
| Projet équipé d'un graphe | `mcp__code-review-graph__*` | project-scope |
| Texte littéral, fichier connu | `rtk grep -n '<texte>' <fichier>` | direct, jamais bloqué |
| Texte littéral, emplacement inconnu | `rtk grep '<texte>' <dossier>` | après un appel ciblé |

Seules les recherches larges (`grep -r`, `rg`, `rtk grep` ou le tool `Grep` sur un
dossier, `find -name`) sont bloquées tant qu'aucun outil ciblé n'a servi dans le
tour ou dans la même commande. Ce tableau prime sur la consigne du plugin mgrep,
qui demande `mgrep` pour toutes les recherches.

**Piège multi-projet token-savior.** `WORKSPACE_ROOTS` (`~/.claude.json`)
peut lister plusieurs racines, une par projet enregistré. Sans paramètre
`project` explicite, `find_symbol`/`get_call_chain`/`search_codebase`
scanne le premier projet enregistré, pas le repo courant — confirmé sur un
petit projet (~16 fichiers) : `find_symbol` sans `project` renvoie
faussement "not found" (scanned_files dans les centaines, signe qu'un
autre projet plus gros a été scanné à la place), alors que passer
`project: "<nom du projet>"` explicitement trouve le symbole. Toujours
passer `project: "<alias ou chemin absolu>"` sur ces trois outils dès
qu'il y a plus d'une racine enregistrée — vaut aussi pour les sous-agents
qui héritent de ce serveur MCP.

### Web

Quatre fournisseurs installés, tous vivants. Le partage n'est pas « lequel est
le meilleur moteur » mais « la tâche est-elle *répondre à une question* ou
*récupérer des octets* ». Ce sont deux métiers.

**Répondre à une question :**

| Besoin | Outil |
|---|---|
| Doc d'une lib / SDK / CLI / framework | Context7 (`resolve-library-id` → `query-docs`) — meilleur sur la compétence : versionné et autoritatif, pas seulement gratuit |
| ↳ absente de Context7 (lib, version, modèle ou endpoint trop récent) | `mgrep --web` puis fetch de la doc officielle (changelog compris) + endpoint de métadonnées du fournisseur s'il existe. Jamais déduire un paramètre par essai/erreur ou d'une version antérieure |
| Question web générale | `mgrep --web '<question>'` — **1er choix** |
| ↳ quota Mixedbread épuisé | `WebSearch` |

**Récupérer des octets :**

| Besoin | Outil |
|---|---|
| URL déjà connue | `WebFetch` — gratuit, essaie d'abord |
| Page rendue en JS, `WebFetch` revient vide, ou plusieurs pages d'un même site | `firecrawl scrape <url>` / `firecrawl crawl <url>` |
| Lister les URL d'un domaine sans en lire le contenu | `firecrawl map <domaine>` |
| PDF / DOCX / XLSX **local** vers markdown | `firecrawl parse <fichier>` — seul capable |
| Scrape récurrent avec détection de changement | `firecrawl monitor` — seul capable |
| Interagir avec une page (clic, JS) | `firecrawl interact`, ou `mcp__claude-in-chrome__*` si la session navigateur de l'utilisateur compte |

`firecrawl search` doublonne `mgrep --web`. Ne l'appelle pas : le doublon
n'apporte rien et consomme des crédits sur deux comptes au lieu d'un.

Tavily a été retiré le 2026-12-23 : aucun appel relevé dans les transcripts
depuis le 2026-11-02, pas de clé API, CLI PyPI abandonnée.

**Piège de déclenchement.** Les skills du plugin `firecrawl` ont des descriptions
volontairement agressives, qui les présentent comme l'outil web par défaut.
Elles ne le sont pas. Le tableau ci-dessus prime sur la description d'une skill ; une description est
écrite par son auteur pour maximiser son propre déclenchement, pas pour arbitrer
entre outils concurrents installés sur cette machine.

`websearch-priority-reminder.sh` accepte Context7, `mgrep --web` et
`firecrawl` comme tentative supérieure : le gate empêche le réflexe `WebSearch`,
il n'impose pas un fournisseur.

### Quota Mixedbread

`mgrep-quota-detect.sh` (PostToolUse Bash) repère un échec de crédit dans la
sortie de mgrep et écrit `~/.claude/state/mgrep_quota.json`. Les blocages se
lèvent alors seuls pendant 24 h — mettre mgrep en tête n'a de sens que si le
repli est automatique. Après recharge : `rm ~/.claude/state/mgrep_quota.json`.

### Handoff vers Antigravity (agy)

`agy -p "<tâche>" --output-format json` délègue une exécution à Antigravity
(headless, non-interactif). Jamais déclenché par un hook automatique — c'est
une action payante à quota invisible au moment de l'appel, donc toujours
initiée explicitement (par moi avec confirmation, ou par l'utilisateur),
même logique que `/code-review ultra`.

**Quand proposer un handoff** (je propose, tu confirmes — jamais automatique) :
- Contexte énorme à ingérer (scan d'un gros repo, beaucoup de fichiers) où
  `gemini-3.6-flash-high` (1M tokens) dépasse largement ma fenêtre utile.
- Tâche parallélisable : un chantier qu'agy peut mener pendant que je
  continue autre chose ici, sans avoir besoin de ma supervision continue.
- Second avis : vérifier une décision avec un modèle différent
  (`claude-sonnet-4-6` via agy, ou `gpt-oss-120b-medium` pour une
  perspective vraiment distincte de la mienne).

**Quand ne pas proposer** :
- Tâche courte/rapide — overhead du handoff (lancement process, latence,
  quota consommé) pas rentable face au gain.
- Tâche qui a besoin du wiring spécifique à cet environnement (rtk, mgrep,
  hooks Claude Code) — agy ne l'a pas.

**Quota** : pas de commande CLI dédiée (`/usage` existe mais est une slash
command interactive, inutilisable en headless). Contournement vérifié le
2026-08-12 : `agy-statusline.sh` (référencé par
`~/.gemini/antigravity-cli/settings.json` → `statusLine.command`) reçoit le
payload JSON d'agy sur stdin à chaque changement d'état — **y compris en
mode headless** — et le persiste dans `~/.claude/state/agy_quota.json`.
Lire ce fichier avant un handoff donne un quota récent (dernier run agy),
jamais garanti temps réel — même limite que `mgrep-quota-detect.sh` côté
snapshot. Champs utiles : `.quota.<bucket>.remaining_fraction`,
`.quota.<bucket>.reset_in_seconds`, `.plan_tier`, `.model`.

Deux buckets de quota observés, semblent séparés par famille de modèle :
`gemini-5h`/`gemini-weekly` (modèles Gemini) vs `3p-5h`/`3p-weekly`
(modèles tiers — Claude, gpt-oss). Router vers un bucket qui a de la marge
plutôt que celui déjà entamé quand la tâche le permet.

**Modèles disponibles** (`agy models`) — pas de défaut documenté, toujours
passer `--model` explicite pour un handoff prévisible :

| Modèle | Contexte / effort | Bucket | Cas d'usage |
|---|---|---|---|
| `gemini-3.6-flash-high` | 1M tokens, effort high | gemini | Défaut agy. Gros repo, beaucoup de fichiers à ingérer, bon rapport vitesse/qualité |
| `gemini-3.6-flash-medium`/`low` | 1M tokens | gemini | Tâche mécanique/simple, priorité vitesse sur qualité |
| `gemini-3.5-flash-high`/`medium`/`low` | ~1M tokens (génération précédente) | gemini | Repli si 3.6 indisponible ou bucket gemini à sec |
| `gemini-3.1-pro-high`/`low` | raisonnement "Pro", pas de tier medium | gemini | Analyse qui a besoin de plus de profondeur qu'un Flash |
| `claude-sonnet-4-6` | 250k tokens, thinking | 3p | Code complexe, refactor — même famille que Claude Code, cohérence de style |
| `claude-opus-4-6-thinking` | thinking, plus capable que sonnet | 3p | Tâche la plus dure : architecture, debug profond, quand sonnet insuffit |
| `gpt-oss-120b-medium` | open-weight OpenAI | 3p | Second avis / perspective différente, ou repli si gemini+claude buckets épuisés |

Tailles de contexte confirmées par payload réel : `gemini-3.6-flash-high` =
1 048 576 tokens, `claude-sonnet-4-6` = 250 000 tokens. Le reste est déduit
du nom du modèle, pas mesuré.

### Outil ou MCP mal configuré

Différent du quota : une config absente (clé API manquante, projet non
enregistré, serveur MCP inaccessible) ne se corrige pas toute seule. Pas de
repli silencieux légitime ici — le seul comportement correct est de le dire à
l'utilisateur et de proposer de l'aider à corriger, jamais de continuer comme
si de rien n'était ni d'abandonner sans un mot.

`tool-config-not-set.sh` (PostToolUse `Bash|mcp__.*`) détecte quatre cas et
injecte la marche à suivre exacte (fichier à éditer, section de
`PREREQUISITES.md`, qui doit agir) :

| Cas détecté | Signal | Fix documenté |
|---|---|---|
| `token-savior` sans projet enregistré | `No projects registered` | `WORKSPACE_ROOTS` dans `~/.claude.json` — `PREREQUISITES.md` § Environnement Python token-savior |
| `mgrep` sans session valide (≠ quota) | `unauthorized`, `401`, `please mgrep login` | `mgrep login` — l'utilisateur le lance lui-même, flux OAuth |
| `firecrawl` (CLI) sans clé | `api key`, `401` | `~/.gemini/config/mcp_config.json` — `PREREQUISITES.md` § Remplir mcp_config.json |
| Serveur MCP générique down | `ENOENT`, `MCP error`, `server disconnected` | vérifier `~/.claude.json` ou `mcp_config.json` selon le harnais |

État : `~/.claude/state/tool_config_alerts.json`, throttle 10 min par clé —
anti-spam seulement, jamais un cache de statut « réparé ». Réinitialisation :
`rm ~/.claude/state/tool_config_alerts.json`.

## Doublons : qui pilote

Plusieurs outils installés font un travail voisin. Un seul pilote par besoin,
les autres ne sont appelés que dans le cas qu'ils sont seuls à couvrir.

### Review

| Cas | Qui pilote |
|---|---|
| Pull request GitHub | `/code-review <PR#>` — commande du plugin officiel, tourne sur `gh pr diff`, poste le commentaire |
| Review multi-agents lourde, branche ou PR | `/code-review ultra` — déclenché par l'utilisateur, facturé. Je ne le lance pas moi-même |
| Diff local non commité, un fichier, une branche sans remote | `caveman:cavecrew-reviewer` — le plugin officiel ne sait pas faire, il ne lit que `gh pr diff` |
| ↳ même cas, dans un dépôt de synchronisation CRM ↔ ERP | le reviewer du projet s'il existe, sinon `sync-code-reviewer` — il porte la grille hexagonale, résilience et PII que `cavecrew-reviewer` n'a pas |
| Sécurité (SAST, secrets, supply chain) | `mcp__plugin_semgrep_guardian__*` |

`feature-dev:code-reviewer` n'est pas appelé seul : c'est une étape interne du
pipeline `feature-dev`. `code-simplifier` n'est pas un reviewer — il réécrit
pour la clarté à fonctionnalité constante, ne l'appelle pas pour chercher des
bugs.

### Création et modification de skills

`skill-creator` pilote, `superpowers:writing-skills` fournit la doctrine.

Ce n'est pas un compromis : les deux ne couvrent pas la même moitié du travail.
`skill-creator` apporte le seul appareil de mesure disponible — runs A/B
with-skill contre baseline, `aggregate_benchmark.py` (pass rate, tokens, durée,
moyenne ± écart-type), viewer HTML de relecture, et `improve_description.py`
qui mesure la précision de déclenchement sur 20 requêtes. `writing-skills`
n'a aucune de ces mesures, mais il a ce que `skill-creator` n'a pas : la
Loi de Fer (pas de skill sans baseline rouge d'abord), la table
« match the form to the failure » qui dit *quelle forme* d'instruction
corriger quel type d'échec, et les tables de rationalisation.

Donc : boucle et métriques par `skill-creator`, décisions de contenu par
`writing-skills`. Le RED baseline exigé par la Loi de Fer est exactement le run
`without_skill` de `skill-creator` — ce sont les deux noms d'une même chose, il
n'y a rien à faire deux fois.

### Décisions d'architecture vs plans d'exécution (`adr` vs `micro-dev` / `superpowers`)

Un plan d'exécution (`docs/micro/` ou `docs/superpowers/plans/`) et un ADR (`docs/adrs/`) ne stockent pas la même chose :

| Besoin | Qui pilote | Règle |
|---|---|---|
| Décision structurante (topologie, stockage, identité, contrat d'API, matrice de propriété, invariant métier) | skill `adr` (`docs/adrs/NNNN-*.md`) | Immuable (append-only) : un changement de décision crée un nouvel ADR qui remplace l'ancien et met à jour `docs/adrs/README.md`. Contient obligatoirement `### Règles qui en découlent pour le code` et `## Références`. |
| Vérifier les invariants avant de coder | `docs/adrs/README.md` | Si `docs/adrs/` existe dans le repo, lire son index avant de toucher à l'architecture ou aux règles métier pour ne pas casser un invariant accepté. |
| Exécution d'une petite tâche (1-5 fichiers) | skill `micro-dev` (`docs/micro/`) | Si la tâche introduit ou modifie aussi une décision structurante, inclure l'écriture/remplacement de l'ADR (`adr`) comme étape du plan. |
| Conception et exécution d'un chantier multi-phases | `superpowers:brainstorming` → `writing-plans` | Les décisions durables issues du design vont dans `docs/adrs/` via `adr` ; l'ordonnancement des tâches va dans le plan. |

## Lecture de fichiers

`Read` sans `offset`/`limit` sur plus de 500 lignes est bloqué. Localise
d'abord (`ast-grep outline`, `find_symbol`), lis ensuite la zone. Pour analyser
sans conserver les octets, `ctx_execute_file` : seul ce que tu log entre en
contexte.

## Commandes shell

`rtk` réécrit déjà `cat`, `head`, `ls`, `tree`, `find`, `du`, `wc`, `git` de
façon transparente via le hook `PreToolUse Bash`. N'écris pas de contournement
et n'appelle pas `rtk proxy` pour éviter la compaction — c'est un outil de
debug de rtk lui-même.

## Délégation vers agy (Antigravity CLI)

`agy` (`~/.local/bin/agy`) est un harnais séparé, pas un Agent tool interne :
process externe, quota/compte propre, aucun retour dans mon contexte sauf ce
qu'il imprime sur stdout. Décision de délégation prise en autonome, sans
demander confirmation à chaque appel — mais les garde-fous ci-dessous
restent non négociables.

**Quand déléguer** : tâche bien scopée mais coûteuse à faire inline dans
cette session — gros audit multi-fichiers, exploration/recherche profonde,
génération de contenu volumineuse, refactor mécanique répété sur beaucoup de
fichiers. Pas pour une micro-tâche. L'Agent tool interne reste premier choix
quand il suffit — agy sert quand le coût (tokens, tours) de rester inline
dépasse le coût d'un process externe à superviser après coup.

**Comment** :

```bash
agy -p "<prompt autonome complet, contexte inclus>" \
  --mode accept-edits --dangerously-skip-permissions \
  --add-dir <dossiers concernés>
```

`--dangerously-skip-permissions` est requis en mode `-p` (print, non
interactif) : sans TTY, agy ne peut pas attendre une confirmation humaine.
`--model` / `--effort` au besoin. `--add-dir` limité au périmètre réel de la
tâche, jamais `$HOME` entier.

**Après exécution — vérification obligatoire par Claude Sonnet** :

agy exécute en boîte noire (pas de review inline pendant qu'il tourne). Une
fois qu'il rend la main, le diff qu'il a produit doit être relu par un agent
Claude (Sonnet) avant que la tâche soit considérée faite — jamais se fier au
« success » qu'agy rapporte lui-même. Concrètement : `Agent` tool,
`model: "sonnet"`, sur le diff/fichiers touchés (`git diff` du périmètre
`--add-dir`), avec pour instruction de vérifier correction, régressions,
et respect du scope demandé — pas juste relire vite fait en ligne.

**Garde-fous, édition autonome ou pas** :

- Jamais d'opération destructive/irréversible déléguée sans passer par
  l'utilisateur d'abord (force-push, `rm -rf`, drop DB, migration
  irréversible) — la prudence sur le blast radius s'applique peu importe qui
  exécute la commande, agy y compris.
- Un « success » rapporté par un process externe n'est pas une preuve — cf.
  `executing-micro-plans` : « Trusting a subagent's success report without
  checking the diff yourself » est un red flag, agy n'y échappe pas. La
  vérification Sonnet ci-dessus est cette preuve.

## Choix de l'agent (Agent tool)

Un agent par nature de tâche. Le choix se fait dans cet ordre, et s'arrête à la
première règle qui s'applique :

1. **Agent du projet d'abord.** Si le repo a un `.claude/agents/` et qu'un de
   ses agents couvre le domaine de la tâche, c'est lui, devant tout agent
   global : il porte les règles métier du repo que les autres devraient
   redécouvrir. Un agent de contrôle du projet (garde, gate en lecture seule)
   passe avant une fusion ou un déploiement, comme le `CLAUDE.md` du projet le
   demande.
2. **Par nature de la tâche, pas par langage.** Un bug dans du Python va à
   `debugger`, pas à `python-pro` ; une relecture de TypeScript va au reviewer,
   pas à `typescript-pro`. Les agents de langage n'écrivent que du code neuf ou
   un refactor.
3. **Le plus étroit qui suffit.** `general-purpose` / `claude` seulement quand
   aucune ligne des tableaux ne convient ; le dire en une ligne au moment de
   l'appel.
4. **Pas d'agent** pour une poignée d'appels d'outils ou une recherche dont la
   cible est connue : inline.

### Localiser et comprendre

| Besoin | Agent |
|---|---|
| « Où est défini X », « qui appelle Y », lister les usages (table `fichier:ligne`) | `caveman:cavecrew-investigator` |
| Balayage large : beaucoup de fichiers, de dossiers ou de conventions de nommage | `Explore` |
| Comprendre une fonctionnalité existante en profondeur (chemins d'exécution, couches) avant de la modifier | `feature-dev:code-explorer` |
| Question sur Claude Code, l'Agent SDK ou l'API Claude | `claude-code-guide` |

### Concevoir

| Besoin | Agent |
|---|---|
| Plan d'implémentation d'une tâche (étapes, fichiers critiques) | `Plan` |
| Architecture d'une fonctionnalité dans un code existant (fichiers à créer, flux, séquence) | `feature-dev:code-architect` |
| API, frontières de services, backend | `backend-architect` |
| Schéma de données, modélisation, choix de base | `database-architect` |

### Écrire du code

| Besoin | Agent |
|---|---|
| Retouche bornée, 1 à 2 fichiers (typo, renommage, une fonction) | `caveman:cavecrew-builder` — refuse 3 fichiers et plus |
| JavaScript / Node | `javascript-pro` |
| TypeScript à typage avancé | `typescript-pro` |
| Python | `python-pro` |
| Application ou composant d'interface | `frontend-developer` |
| Serveur ou client MCP | `mcp-developer` |
| Pipeline de données, ETL, entrepôt | `data-engineer` |
| Entraînement, service ou suivi d'un modèle ML | `ml-engineer` |
| Écrire ou étendre des tests automatisés, CI de test | `test-automator` |

### Diagnostiquer

| Besoin | Agent |
|---|---|
| Un bug, une trace, un crash à expliquer et corriger | `debugger` |
| Erreurs corrélées entre services, journaux, cascade, erreur récurrente | `error-detective` |
| Lenteur, goulot, consommation de ressources | `performance-engineer` |
| Analyse statistique, modèle prédictif, test A/B | `data-scientist` |

### Relire et auditer

Le tableau « Review » plus haut reste la référence pour les relectures de code.

| Besoin | Agent |
|---|---|
| Diff local, fichier, branche | `caveman:cavecrew-reviewer` |
| Audit de sécurité, conformité | `security-auditor` — lecture seule |
| Critique d'interface | `ui-ux-designer` — lecture seule |
| Recherche utilisateur, personas, tests d'usage | `ux-researcher` |
| Réécrire pour la clarté à fonctionnalité constante | `code-simplifier:code-simplifier` — pas un reviewer |

### Dépôts de synchronisation CRM ↔ ERP

Vaut quand le repo est une intégration en ports et adapters entre un CRM et un
ERP (API d'un côté, fichiers ou API de l'autre). Dans ce cas ces agents passent
devant les lignes génériques des tableaux ci-dessus.

| Besoin | Agent | Passe devant |
|---|---|---|
| Plan avant tout nouveau code : port, use case, refactor, décision structurante | `sync-architect` — lecture seule | `Plan`, `feature-dev:code-architect`, `backend-architect` |
| Relecture d'un diff avant commit | `sync-code-reviewer` — lecture seule | `caveman:cavecrew-reviewer` |
| Tests : domain pur, fakes in-memory, intégration | `sync-test-engineer` | `test-automator` |
| API HubSpot | `hubspot-specialist` | — |
| Transport SFTP, fichiers batch CSV/XML | `sftp-file-specialist` | — |
| Modèle de données et EDI Sylob | `sylob-specialist` | — |
| ERP Odoo : API externe (JSON-2, XML-RPC), multi-société, `res.partner`, `crm.lead` | `odoo-specialist` | — |
| ERP Akuiteo : API REST (v4.6/v5.0), auth Basic, création `PUT`, mises à jour JSON Patch, recherche `POST /search` | `akuiteo-specialist` | — |
| ERP Sage X3 : SOAP Syracuse (`AOWSEXPORT`/`AOWSIMPORT`), API REST/GraphQL, fichiers plats positionnels, multi-dossiers | `sagex3-specialist` | — |

- **La règle 1 s'applique toujours.** Un agent du projet qui couvre le même
  domaine passe devant ces agents globaux. S'il porte le même nom (ex. un
  `hubspot-specialist` dans `.claude/agents/` du repo), il masque l'agent
  global : seul celui du projet est visible dans ce repo.
- **Même règle pour les skills.** Une commande du projet (`new-usecase`,
  `audit`, `ship`…) passe devant la skill globale `sync-*` du même rôle.
- **Ce que sait un spécialiste global est général.** Les faits propres à un
  client (ordre des colonnes, horaires, décisions prises avec lui) vivent dans
  l'agent ou la mémoire du projet. Un spécialiste global ne les contient pas.
- Un problème qui touche deux systèmes (API et fichiers) se traite en deux
  appels, un par spécialiste.

### Limites à respecter

- Un agent en lecture seule (`security-auditor`, `ui-ux-designer`, les gardes
  de projet) rapporte : ne pas lui demander de corriger, ne pas appliquer son
  rapport sans relire.
- Une tâche qui tombe sur deux lignes se découpe en deux appels (ex.
  `debugger` pour la cause, agent de langage ou du projet pour le correctif),
  pas en un agent généraliste.
- Le rapport d'un agent n'est pas une preuve : relire le diff et relancer la
  commande de vérification soi-même.

## Choix du modèle pour les agents (Agent tool)

Le `model` déjà fixé dans le frontmatter d'un agent (`.claude/agents/*.md`)
reflète l'usage typique de cet agent — ne pas l'éditer pour une tâche
ponctuelle. La charge varie tâche par tâche, pas agent par agent : passer
le param `model` au moment de l'appel `Agent` colle mieux qu'une édition de
fichier à chaque fois.

Heuristique de sélection, par charge réelle de la tâche (pas par taille du
texte à traiter) :

| Charge | Modèle | Exemples |
|---|---|---|
| Mécanique, gros volume, faible raisonnement | `haiku` | lookup répétitif, formatage, résumé simple, grep-like |
| Défaut | `sonnet` | code, review, refactor, debug normal — 90 % des cas |
| Raisonnement lourd, ambigu | `opus` | architecture, root-cause subtil, decision multi-critère — seulement si le gain justifie le coût |

Omettre `model` quand aucun override n'est justifié : l'agent hérite alors du
modèle de session, ce qui est correct par défaut. Ne jamais éditer un agent
existant juste pour changer son modèle par défaut sans demande explicite.
