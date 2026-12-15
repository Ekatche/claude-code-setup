---
name: sync-new-port
description: Scaffold a focused hexagonal port with its idiomatic contract, in-memory test fake, and resilient infrastructure adapter in any language. Portable across Claude Code and Antigravity (agy).
allowed-tools:
  - Read
  - Write
  - Edit
  - Glob
  - Bash
  - AskUserQuestion
---

# Sync New Port — Hexagonal Port Scaffolding

Crée un port hexagonal complet (contrat + fake in-memory + adapter résilient + doc) dans le langage du projet courant.

## Étape 1 — Détecter la stack et lire les ports existants

1. Identifier le langage et le layout du repo (`AGENTS.md`, `CLAUDE.md`, manifeste projet).
2. Lister et lire **tous** les ports existants dans le dossier des ports de la couche `application`.
3. **Règle des 70 %** : si un port existant couvre ≥ 70 % du besoin sans casser l'ISP, **STOP** et proposer son extension plutôt qu'en créer un nouveau.

## Étape 2 — Définir le contrat du port (`application/ports/`)

Utiliser l'abstraction idiomatique du langage :
- TypeScript / Java / C# : `interface`
- Python : `typing.Protocol` ou `abc.ABC`
- Go : `interface` focalisée côté consommateur/application
- Rust : `trait`
- PHP : `interface`

Règles du contrat :
- Méthodes nommées métier (ex. `findCompanyByErpId`, jamais `get` / `query` générique).
- **Maximum 5 méthodes** (au-delà, scinder selon ISP).
- Retours explicites typés (`Result<T, E>` / union / erreur métier typée) pour les échecs prévisibles.
- Types d'entrée/sortie appartenant au `domain/` ou à `application/ports/` — jamais de types issus d'un SDK externe.
- Docstring sur chaque méthode précisant comportement, idempotence et erreurs possibles.

## Étape 3 — Créer le fake in-memory (`tests/fakes/` ou équivalent)

- Implémente exactement le contrat du port sans aucune dépendance réseau/FS/DB.
- Stockage en mémoire (`Map` / `dict` / slice) et support de la simulation d'erreurs (`simulateFailure`, `simulateRateLimit`).
- Expose des helpers réservés aux tests (`getAll()`, `size()`, `clear()`).

## Étape 4 — Créer l'adapter `infrastructure/`

- Implémente le contrat du port (LSP) en encapsulant le SDK ou client bas niveau.
- **Résilience obligatoire** :
  - Circuit breaker autour des appels externes
  - Retry avec backoff exponentiel + jitter (+ `Retry-After` sur `429`/`503`)
  - Timeout explicite sur chaque appel
  - Écriture atomique (`.tmp` + `rename`) si écriture fichier
- **Frontière stricte** : validation par schéma strict des réponses/fichiers entrants avant conversion vers les types du port.
- **Observabilité** : logs structurés avec `event` et `runId`, sans aucune PII ni payload brut.

## Étape 5 — Vérification

Exécuter le pipeline natif du projet (typecheck + lint + tests unitaires et d'intégration du nouvel adapter).

## Étape 6 — Mettre à jour `docs/ARCHITECTURE.md`

Documenter en 3 lignes :
- Nom du port et emplacement
- Responsabilité métier (1 phrase)
- Implémentation(s) infrastructure et fake in-memory associés
