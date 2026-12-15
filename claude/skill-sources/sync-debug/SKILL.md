---
name: sync-debug
description: Triage, isolate, reproduce with a failing test, fix, and document integration bugs across CRM APIs, SFTP file exchanges, and ERP connectors in any language. Portable across Claude Code and Antigravity (agy).
allowed-tools:
  - Read
  - Write
  - Edit
  - Glob
  - Bash
  - Task
---

# Sync Debug — Integration Incident Investigation

Investigue et corrige un bug d'intégration CRM ↔ ERP (API, fichier SFTP/DLQ ou orchestration), du symptôme jusqu'au correctif vérifié et documenté.

## Étape 1 — Triage initial

Collecter les faits sans modifier le code :
- Lire le symptôme, la trace d'erreur, les logs récents (`runId`, `event`, codes HTTP, `x-hubspot-correlation-id`).
- Si un fichier a été rejeté en DLQ, lire le `.meta.json` associé (`errorCode`, `errorMessage`, lignes rejetées).
- Identifier le langage et la suite de tests du dépôt puis exécuter les tests liés au composant touché.

## Étape 2 — Classification et routage vers le spécialiste

| Origine du symptôme | Spécialiste à consulter |
| :--- | :--- |
| API HubSpot (`429`, `409`, `4xx`, `5xx`, Search API, associations, propriétés) | `hubspot-specialist` |
| Transport SFTP, atomic write, encodage, séparateurs, streaming, DLQ | `sftp-file-specialist` |
| Règle métier ERP, format EDI, champs maîtres, réconciliation (`Sylob`, `Odoo`, etc.) | Spécialiste ERP du projet (ex. `sylob-specialist`, `odoo-specialist`) |
| Découpage couche, port manquant, erreur de conception use case | `sync-architect` |

Formuler explicitement avant toute édition :
1. **Hypothèse racine** (1–2 phrases factuelles)
2. **Preuve manquante** (log, header, ligne anonymisée) si l'hypothèse n'est pas encore confirmée
3. **Reproductibilité** (systématique ou transitoire/concurrence)

## Étape 3 — Reproduire avec un test qui échoue (`sync-test-engineer`)

- Invoquer `sync-test-engineer` (ou appliquer sa démarche si le harnais n'expose pas cet agent) pour écrire un test reproduisant exactement le bug avant tout fix.
- Si l'incident implique un fichier/payload malformé : ajouter une **fixture anonymisée** (aucune PII ou donnée client réelle) dans le répertoire de fixtures de test.
- Vérifier que ce nouveau test **échoue** avant correction.

## Étape 4 — Appliquer le fix dans la bonne couche

- `domain/` : vérifier qu'aucun invariant `docs/adrs/` n'est violé et que le domain reste pur.
- `application/` : préserver l'idempotence et les retours typés (`Result`/erreur métier).
- `infrastructure/` : vérifier que circuit breaker, retry (`Retry-After`), timeouts et nettoyage `.tmp` restent intacts.
- Si le fix change le comportement d'un parser soumis à contrat externe : créer une nouvelle version de parser (`v2`) si nécessaire plutôt que casser `v1`.

## Étape 5 — Vérification complète et review

1. Exécuter `typecheck`, `lint` et l'ensemble de la suite de tests (le test de l'étape 3 doit passer sans régression).
2. Invoquer `sync-code-reviewer` (ou appliquer intégralement sa checklist si le harnais n'expose pas cet agent) sur les fichiers modifiés.

## Étape 6 — Documentation RUNBOOK

Ajouter une entrée dans `docs/RUNBOOK.md` (sous les incidents connus / codes d'erreur si applicable) :
- Date, symptôme observable, cause racine, correctif appliqué et moyen de détection si l'incident réapparaît.
