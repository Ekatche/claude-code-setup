---
name: senior-backend
description: Production backend engineering playbook covering API design, 3-layer/hexagonal architecture, database modeling & safe migrations, auth/security, resilience, background jobs, and observability in any language. Portable across Claude Code and Antigravity (agy).
allowed-tools:
  - Read
  - Write
  - Edit
  - Glob
  - Bash
  - WebFetch
---

# Senior Backend — APIs, Données & Résilience en Production

Playbook d'ingénierie backend orienté maintenabilité, intégrité des données et exploitation à froid, quel que soit le langage.

## Étape 0 — Contexte et conventions du dépôt

- Lire `AGENTS.md`, `CLAUDE.md`, `docs/adrs/README.md` et le manifeste projet (`package.json`, `pyproject.toml`, `go.mod`, `Cargo.toml`, `pom.xml`, `*.csproj`).
- Vérifier les librairies existantes avant d'en proposer : réutiliser la stack en place et consulter **Context7** pour toute API/SDK.

## 1. Discipline d'architecture (3 couches / hexagonale)

1. **Schémas, types & contrats déclaratifs** : DTOs, entités typées, erreurs métier — zéro I/O.
2. **Logique métier pure** : calculs, validations, règles d'état — déterministe (horloge/ID injectés), testable à 100 % sans réseau ni DB.
3. **Adaptateurs I/O** : HTTP, DB, files, stockage, clients externes — orchestrent sans embarquer de règles métier en dur.

Repères de lisibilité :
- Fichiers ≤ 300–500 lignes (découper par responsabilité si dépassement).
- Fonctions ≤ 50 lignes, ≤ 3 niveaux d'imbrication via *guard clauses* (retours anticipés).
- Zéro code mort, zéro variable/import orphelin.

## 2. Contrats API & validation aux frontières

- **Contract-first** : maintenir la spécification alignée (OpenAPI / GraphQL / Protobuf / schémas typés).
- **Parse, don't validate** : valider et typer tout payload entrant (body, query, headers, webhooks, variables d'env au boot) dès la frontière ; bannir `any` / `dict[str, Any]` / maps non typées du cœur métier.
- **Erreurs cohérentes** : mapper vers des codes HTTP exacts et une enveloppe uniforme (`code`, `message`, `requestId`) sans jamais exposer de stack trace en production.
- **Pagination & écritures sûres** : pagination par curseur (ou tri déterministe + clé unique) sur les listes volumineuses ; clé d'idempotence (`Idempotency-Key`) sur les mutations critiques.

## 3. Bases de données & migrations sans interruption

- **Expand-and-contract** : pour renommer/supprimer une colonne ou contrainte en prod, déployer d'abord la compatibilité double lecture/écriture, migrer les données par lots bornés, puis supprimer l'ancien champ dans un second déploiement.
- **Requêtes & index** : éliminer les N+1 (jointures, batching, DataLoader), poser les index correspondant aux `WHERE`/`ORDER BY` réels et vérifier les plans (`EXPLAIN ANALYZE`) sur tables critiques.
- **Concurrence & intégrité** : utiliser des transactions explicites courtes, verrous optimistes (version) ou `SELECT ... FOR UPDATE SKIP LOCKED` pour les workers/files, et contraintes `UNIQUE` / `FOREIGN KEY` en base plutôt que dans le seul code applicatif.

## 4. Sécurité par défaut

- **AuthN vs AuthZ** : vérifier l'authentification ET l'autorisation au niveau objet (prévenir IDOR/BOLA) sur chaque endpoint.
- **Requêtes paramétrées** : zéro concaténation SQL/shell/template.
- **Configuration fail-fast** : valider toutes les variables d'environnement au démarrage ; zéro secret en dur.
- **Protection trafic & PII** : rate limiting aux frontières, redaction systématique des tokens/mots de passe/PII dans les logs, scan `semgrep` sur tout changement touchant auth, secrets, SQL, shell ou validation.

## 5. Résilience, jobs asynchrone & observabilité

- **Appels sortants** : timeout explicite, retry borné avec backoff exponentiel + jitter uniquement sur erreurs transitoires (`429` avec `Retry-After`, `5xx`, réseau), circuit breaker sur dépendances critiques.
- **Jobs asynchrones** : handlers idempotents, nombre max de tentatives + Dead Letter Queue (DLQ), et **graceful shutdown** (arrêter d'accepter, drainer les jobs en cours, fermer les pools proprement).
- **Observabilité** : logs JSON structurés (`event`, `requestId`/`runId`, `durationMs`, `error.code`) + endpoints `/health` (liveness) et `/ready` (readiness vérifiant DB/dépendances critiques).

## Checklist pré-livraison

- [ ] Frontières validées par schéma strict, authZ objet vérifiée, zéro log de PII/secret
- [ ] Migrations réversibles / expand-and-contract, requêtes critiques sans N+1
- [ ] Timeouts, retries bornés et gestion d'erreurs explicite (zéro catch silencieux)
- [ ] Typecheck, linter, tests unitaires et d'intégration exécutés et verts
