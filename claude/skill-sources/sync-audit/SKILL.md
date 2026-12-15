---
name: sync-audit
description: Run a structured multi-language audit of a sync codebase (hexagonal boundaries, resilience, security, observability, test coverage) and write a prioritized report to docs/audits/. Portable across Claude Code and Antigravity (agy).
allowed-tools:
  - Read
  - Write
  - Glob
  - Bash
---

# Sync Audit — Pre-Production Architecture & Resilience Audit

Audite un codebase de synchronisation (quel que soit le langage) et produit un rapport actionnable classé par sévérité.

## Étape 1 — Détecter la stack et prendre un snapshot

Identifier depuis `AGENTS.md` / `CLAUDE.md` et les manifestes (`package.json`, `pyproject.toml`, `go.mod`, `Cargo.toml`, `pom.xml`, `*.csproj`, `composer.json`) :
- Le langage principal et les répertoires des couches (`domain`, `application`, `infrastructure`, `entrypoints`, `tests`).
- Les outils natifs de typecheck, lint et test avec couverture.

Exécuter les checks natifs du projet (typecheck, tests, couverture) pour obtenir un état de référence factuel.

## Étape 2 — Audit d'architecture hexagonale

Vérifier avec `ast-grep` (`sg`), `mgrep` ou `rtk grep` ciblé (adapté à la syntaxe du langage) :
1. **Pureté du `domain/`** : aucun import d'SDK CRM/ERP, client HTTP, driver SFTP/DB, filesystem ou horloge non injectée.
2. **Isolation d'`application/`** : aucune référence directe aux bibliothèques d'infrastructure, HTTP, SFTP, FS ou variables d'env brutes.
3. **Logique métier hors `infrastructure/` et `entrypoints/`** : repérer les fonctions longues ou conditionnelles métier enfouies dans les adapters/contrôleurs.
4. **Singletons globaux mutables** : vérifier que les dépendances sont injectées proprement depuis la composition root.

## Étape 3 — Audit résilience

Vérifier dans `infrastructure/` et `application/` :
- Chaque client externe possède un **retry** (backoff exponentiel + jitter + `Retry-After`) et un **circuit breaker**.
- Timeouts explicites sur toutes les requêtes HTTP, connexions SFTP et accès DB.
- Écritures fichiers exclusivement atomiques (`.tmp` + `rename` + cleanup `.tmp` en erreur).
- Zéro exception générique brute (`throw new Error`, `raise Exception`, `panic`) dans `domain/`/`application/` là où une erreur typée / `Result` est attendue ; zéro `except: pass` / `catch {}` silencieux.
- Zéro type fourre-tout non validé (`any`, `dict[str, Any]`, `interface{}`) traversant la frontière vers le cœur métier.

## Étape 4 — Audit sécurité et observabilité

- Aucun `console.log` / `print` / `fmt.Println` brut en production : uniquement un logger structuré.
- Chaque log d'opération porte `event` (snake_case) et `runId`.
- Redaction PII active sur le logger et absence de log de `email`, `phone`, `address`, `token`, `password`, `secret` ou `payload` brut.
- Présence de guards de taille avant parsing de fichiers externes et validation d'environnement au démarrage (*fail-fast*).
- Si le projet modifie auth/secrets/SQL/shell/validation, lancer un scan statique de sécurité (ex. `semgrep` s'il est disponible).

## Étape 5 — Audit couverture & stratégie de tests

- `domain/` : viser 100 % de couverture, sans mock.
- `application/` : chaque use case dispose de tests unitaires utilisant des fakes in-memory (un fake par port).
- Présence de tests d'idempotence (rejeu 2×), `429`, `5xx`, payload/fichier malformé (DLQ) et zéro test ignoré/désactivé sans justification.

## Étape 6 — Produire le rapport

Écrire le rapport dans `docs/audits/audit-YYYY-MM-DD.md` avec cette structure :

```markdown
# Audit — YYYY-MM-DD

## Périmètre & Stack
- Langage / outils vérifiés : [...]
- Commandes exécutées et résultats : [...]

## Score global
- Architecture hexagonale : X violations
- Résilience : X problèmes
- Sécurité / observabilité : X problèmes
- Tests : couverture domain X %, application X %

## 🔴 Critique — à corriger avant mise en prod
- `fichier:ligne` — [Description] | Risque : [...] | Fix : [...]

## 🟠 Important — à planifier rapidement
## 🟡 Amélioration — dette technique
## ✅ Points solides
## Plan d'action priorisé
```
