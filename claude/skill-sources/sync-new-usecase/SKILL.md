---
name: sync-new-usecase
description: Scaffold a new synchronization use case end-to-end (ports, in-memory fakes, resilient infrastructure adapter, TDD tests, composition root, docs) following hexagonal architecture in any language. Portable across Claude Code and Antigravity (agy).
allowed-tools:
  - Read
  - Write
  - Edit
  - Glob
  - Bash
  - AskUserQuestion
  - Task
---

# Sync New Use Case — TDD & Hexagonal Scaffolding

Crée un nouveau use case de synchronisation de bout en bout en suivant **strictement** cet ordre. Chaque étape valide la précédente.

## Étape 0 — Détecter la stack et les conventions du dépôt

Avant toute chose, lire :
- `AGENTS.md` / `CLAUDE.md` et `docs/adrs/README.md` (invariants à respecter).
- Le manifeste du projet (`package.json`, `pyproject.toml`, `go.mod`, `Cargo.toml`, `pom.xml`, `build.gradle`, `*.csproj`, `composer.json`, `Makefile`) pour identifier :
  - le langage et la structure des couches (`domain/`, `application/`, `infrastructure/`, `entrypoints/` ou équivalent),
  - les commandes natives de typecheck, lint et test du projet.

## Étape 1 — Plan architectural (`sync-architect`)

Invoquer `sync-architect` (ou appliquer sa démarche complète) avec le besoin métier :
- Couches impactées et systèmes maîtres des données
- Ports existants à réutiliser (règle ≥ 70 %) vs ports à créer
- Plan TDD ordonné
- Risques SOLID, résilience (retry, circuit breaker, idempotence, DLQ, anti-boucle) et PII

**STOP — Présenter le plan à l'utilisateur et attendre sa validation explicite avant d'écrire du code.**

## Étape 2 — Inventaire de l'existant

Lister et lire les ports existants, use cases voisins et fakes in-memory déjà disponibles. Ne jamais dupliquer un port ou un helper existant.

## Étape 3 — Stratégie de test (`sync-test-engineer`)

Invoquer `sync-test-engineer` (ou appliquer sa démarche si le harnais n'expose pas cet agent) pour définir avant toute implémentation :
- Les tests purs `domain/` (zéro mock)
- Les fakes in-memory à créer ou réutiliser pour `application/`
- Les tests d'intégration `infrastructure/` et la matrice d'erreurs à couvrir

## Étape 4 — Écrire les tests d'abord (TDD — rouge attendu)

Créer les tests avant l'implémentation :
1. Tests unitaires `domain/` (si nouvelle entité, value object ou règle pure)
2. Test unitaire du use case avec fakes in-memory
3. Test d'intégration d'adapter (si nouvel adapter externe)

Couverture minimale obligatoire :
- Happy path
- Idempotence (rejeu 2× → résultat identique, zéro doublon)
- Cas d'erreur principal (`429`, `5xx`, fichier malformé, connexion coupée)
- Entrée vide (0 record → succès avec compteurs à 0)

Vérifier que les nouveaux tests échouent à ce stade.

## Étape 5 — Couche `domain` (si autorisée par le plan)

- Entités, value objects (IDs typés/brandés) et erreurs métier typées héritant de la base `DomainError`.
- Zéro import externe, zéro I/O, horloge/ID injectés.
- Si nouvelle erreur métier → l'ajouter immédiatement à `docs/RUNBOOK.md`.

## Étape 6 — Port(s) et fake(s) in-memory

- Définir ou étendre le port dans `application/ports/` (Interface / `Protocol` / `trait`, méthodes nommées métier, ≤ 5 méthodes selon ISP, retour `Result`/erreur typée).
- Créer le fake in-memory correspondant dans le dossier des fakes de test.

## Étape 7 — Use case (`application/use-cases/`)

- Dépendances injectées via constructeur (ou paramètres de fabrique).
- Méthode d'exécution unique retournant un `Result` / type d'erreur explicite.
- Zéro import d'infrastructure, zéro logique de transport ou de format brut.

## Étape 8 — Adapter `infrastructure` (si nécessaire)

- Implémente exactement le contrat du port (LSP).
- Protège chaque appel externe par **circuit breaker + retry (backoff exponentiel + jitter + `Retry-After`) + timeout explicite**.
- Valide les payloads externes par schéma strict à l'entrée (*Parse, don't validate*).
- Utilise l'écriture atomique (`.tmp` + `rename`) pour tout dépôt fichier.
- Logue en JSON structuré (`event`, `runId`, `durationMs`, zéro PII).

## Étape 9 — Composition root (`entrypoints/`)

- Câbler les adapters concrets dans le use case.
- Vérifier le graceful shutdown si le entrypoint lance un processus long ou cron.

## Étape 10 — Vérification complète

Exécuter les commandes natives du dépôt (typecheck, linter/formatter, suite complète de tests). Tous les tests doivent être verts.

## Étape 11 — Review (`sync-code-reviewer`)

Invoquer `sync-code-reviewer` (ou appliquer intégralement sa checklist si le harnais n'expose pas cet agent) sur l'ensemble des fichiers créés/modifiés. Ne pas proposer de commit tant que le verdict est `❌ REFACTOR REQUIS`.

## Étape 12 — Documentation

Mettre à jour selon les changements :
- `docs/RUNBOOK.md` (nouveaux codes d'erreur et scénarios d'incident)
- `docs/ARCHITECTURE.md` (nouveaux ports et responsabilités)
- `docs/adrs/` via la skill `adr` si une décision structurante a été prise
