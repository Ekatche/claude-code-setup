---
task: Forker claude-automation-recommender dans le repo, l'améliorer, et créer la skill claude-automation-applier qui applique ses recommandations
description: skill claude-automation-recommender fork amélioration inventaire existant doublons preuves fichier:ligne priorisation impact effort références à jour ; nouvelle skill claude-automation-applier hooks subagents skills plugins MCP portée projet et globale via le repo ; évals skill-creator baseline with_skill ; retrait du plugin claude-code-setup@claude-plugins-official
status: planned
created: 2026-12-22
---

# Recommender amélioré + skill d'application

## Context
- Existing code checked: le recommender officiel (plugin `claude-code-setup@claude-plugins-official` 1.0.1, Apache-2.0) vit dans le cache plugin, écrasé à chaque mise à jour. Lecture seule, rapport dans le chat, aucun inventaire de l'existant, tables génériques sans preuve, commandes datées. Aucune skill n'applique ses recommandations.
- Fresh info looked up: vérification des références contre la doc officielle Claude Code déléguée à un agent `claude-code-guide` (résultat à intégrer à l'étape 5).
- Git status checked: modifications non commitées préexistantes (`README.md`, `bootstrap.sh`, `tests/test-agents.py`, `claude/agents/akuiteo-specialist.md`, `claude/skill-sources/cartographie/`) — à ne pas écraser, les éditions s'y ajoutent.

## Décisions prises avec l'utilisateur (2026-12-22)
1. **Emplacement** : fork dans `claude/skill-sources/`, plugin officiel retiré de `manifest.json` et `claude/settings.json`.
2. **Améliorations retenues** : inventaire de l'existant ; preuves + priorisation ; références à jour. **Non retenu** : rapport écrit sur disque — le rapport reste dans le chat, la skill d'application le lit dans la conversation.
3. **Portée de l'applier** : projet (`.claude/`, `.mcp.json`) + global via ce repo.
4. **Mesure** : boucle skill-creator complète (baseline + with_skill, benchmark, viewer).

## Contraintes découvertes
- `settings.json` n'est pas symlinké : la machine est la source, `sync.sh` rapatrie vers le repo. Une reco globale de hook s'enregistre donc dans `${CLAUDE_CONFIG_DIR:-$HOME/.claude}/settings.json`, puis `./sync.sh`. Les fichiers (hooks, agents, skills) naissent dans le repo et sont liés par symlink.
- Le repo est public : `scrub-check.sh` refuse tout chemin absolu personnel et tout motif de clé, y compris dans les fixtures.
- Le README dit « aucun code tiers vendored » : le fork est une exception à déclarer (README + `NOTICE`, licence Apache-2.0 du plugin d'origine).
- `tests/test-agents.py` compte les agents (`EXPECTED`) ; `bootstrap.sh` liste les skills partagées (`SHARED_SKILLS`).

## Simpler Alternative Considered
Éditer la skill dans le cache du plugin : perdu à la prochaine mise à jour. Une skill complémentaire par-dessus l'officielle : deux skills sur le même déclencheur. Écartées.

## Surgical Scope
- **Files touched**:
  - `claude/skill-sources/claude-automation-recommender/` (nouveau : `SKILL.md`, `references/`, `scripts/inventory.sh`, `evals/evals.json`, `LICENSE`)
  - `claude/skill-sources/claude-automation-applier/` (nouveau : `SKILL.md`, `references/`, `scripts/`, `evals/evals.json`)
  - `claude/skill-sources/automation-tests/make-fixture.sh` (nouveau : fixtures des évals, communes aux deux skills)
  - `claude/skill-sources/automation-tests/grade_applier.py` (nouveau), `tests/test-skills-gemini.py`
  - `bootstrap.sh` (`CLAUDE_ONLY_SKILLS`), `README.md` (liste des skills, exception au « pas de code tiers »), `NOTICE`
  - `manifest.json`, `claude/settings.json` (retrait de `claude-code-setup@claude-plugins-official`)
- **Files NOT touched**: all others
- **Symbols replaced** (→ to delete before done): plugin `claude-code-setup@claude-plugins-official` (entrée `manifest.json`, entrée `enabledPlugins`, plugin installé sur la machine)
- **Symbols extended** (→ keep): `SHARED_SKILLS`

## Definition of Done
- [ ] Tests pass: `python3 tests/test-skills-gemini.py && python3 tests/test-agents.py`
- [ ] Scrub: `./scrub-check.sh claude manifest.json README.md`
- [ ] Syntaxe shell : `bash -n` sur chaque script ajouté
- [ ] No dead code: plugin officiel retiré des deux fichiers du repo et désinstallé de la machine
- [ ] Évals : benchmark with_skill vs baseline produit pour les deux skills, viewer généré, relu par l'utilisateur
- [ ] Symlinks des deux skills présents dans `~/.claude/skills/`

## Steps
- [x] 1. Cadrage et décisions (ci-dessus)
- [x] 2. Fixtures (`automation-tests/make-fixture.sh` : `node-app`, `python-api`, `setup-repo`, `node-app-linked`) et prompts d'éval (`evals/evals.json` des deux skills : 3 évals recommender, 5 évals applier dont `app-mcp-secret` à ajouter au JSON)
- [x] 3. Baselines : 3 runs ancienne skill (recommender), 5 runs sans skill (applier) — timings dans chaque `timing.json`
- [x] 4. Lire les baselines, classer les échecs (voir Notes)
- [x] 5. Recommender écrit : `SKILL.md`, `scripts/inventory.py`, `references/{hooks,mcp-servers,subagents,skills,plugins}.md`, `LICENSE` (Apache-2.0 d'origine)
- [x] 6. Applier écrit (`claude-automation-applier/SKILL.md`, 123 lignes) — contrat : résolution des ID, portée, garde-fous, reçu
- [x] 7. Mesure faite (1 run par configuration). Recommender : nouvelle skill 96 % (11/11, 11/11, 7/8), ancienne 60 % (6/11, 7/11, 5/8). Applier : avec skill 100 %, sans skill 91 % ; seul écart, le tableau du reçu. Échec corrigé après mesure : un hook recommandé sans événement ni matcher → emplacement `Event · matcher` ajouté au gabarit du rapport, vérifié par un run `iteration-2/rec-hooks-only`.
- [x] 8. Câblage fait : `CLAUDE_ONLY_SKILLS` dans `bootstrap.sh` (les deux skills ne sont pas liées côté agy), README, `NOTICE`, plugin retiré de `manifest.json` et `claude/settings.json`, `claude plugin uninstall claude-code-setup@claude-plugins-official` exécuté (portée user), symlinks créés dans `~/.claude/skills/`, `tests/test-skills-gemini.py` étendu à `CLAUDE_ONLY_SKILLS`
- [x] 9. Definition of Done vérifiée : `tests/test-skills-gemini.py`, `tests/test-agents.py`, `tests/test-scrub-check.sh`, `scrub-check.sh`, `bash -n` — tous verts
- [ ] 10. Retour utilisateur sur les pages de relecture (`review-recommender.html`, `review-applier.html` dans l'espace de travail des évals), itération si besoin. Rien n'est commité.

## Execution Log
- 2026-12-22 — Espace de travail des évals (hors repo, non durable) : `/private/tmp/claude-502/s/187505700110/scratchpad/automation-evals/`. Sorties par `iteration-N/<eval>/<with_skill|old_skill|without_skill>/`. Si le dossier a disparu, les fixtures se régénèrent avec `make-fixture.sh` et les runs se relancent depuis `evals/evals.json`.

## Notes

### Ce que les baselines ont montré (2026-12-22)
- **Recommender, ancienne skill** : le contenu est déjà correct (le modèle inventorie l'existant quand on lui indique le dossier de config). Les échecs sont de forme : trois rapports, trois structures ; pas d'ID ; pas de note impact/effort ; pas de cible ni de vérification par recommandation ; dérive vers l'audit de code (bugs métier, secrets) mêlé aux recommandations. Réponse : un contrat de rapport (recette positive), pas des interdictions.
- **Applier, sans skill** : les quatre cas mécaniques passent (fusion de `settings.json`, hook testé avec charges réelles, détection des symlinks vers le repo de config, mise à jour des compteurs de tests). Rien à corriger sur la mécanique : la skill ne doit pas la ré-expliquer. Écarts observés : forme du reçu différente à chaque run ; fichier `settings.json.bak.<date>` laissé dans le dossier de config sans demande ; conseils contradictoires sur `sync.sh` d'un run à l'autre (l'un dit de l'éviter pour `manifest.json`, l'autre de le lancer).
- Biais du harnais : le prompt d'éval nomme `CLAUDE_CONFIG_DIR`, ce qui souffle l'inventaire à la baseline. L'assertion « liste l'existant » ne discrimine donc pas ici.
- Revue de sécurité automatique déclenchée par les commits de fixture sur `bootstrap.sh` (frontmatter `allowed-tools` des skills `senior-*`) : hors périmètre, non traité.

### Restes connus
- Une seconde installation du plugin officiel existe en portée `local`, version 1.0.0, désactivée : laissée en place.
- Optimisation des descriptions (`scripts.run_loop` de skill-creator, 20 requêtes de déclenchement) non faite.
- La mesure repose sur un seul run par configuration : pas d'écart-type exploitable.
- `grade_applier.py` contient le faux token de la fixture `app-mcp-secret` ; un scanner de secrets le signale (faux positif).
