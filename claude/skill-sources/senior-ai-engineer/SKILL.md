---
name: senior-ai-engineer
description: Production AI/LLM engineering playbook covering agent architectures, tool contracts, RAG/hybrid retrieval, evaluation harnesses, structured outputs, guardrails, cost/latency budgets, and observability across languages. Portable across Claude Code and Antigravity (agy).
allowed-tools:
  - Read
  - Write
  - Edit
  - Glob
  - Bash
  - WebFetch
---

# Senior AI Engineer — Production LLM & Agent Systems

Playbook d'ingénierie IA orienté fiabilité, sécurité, latence et coûts, agnostique du langage et du fournisseur de modèles.

## Étape 0 — Contexte du dépôt et documentation officielle

- Lire `AGENTS.md`, `CLAUDE.md`, `docs/adrs/README.md` et le manifeste projet (`pyproject.toml`, `package.json`, `go.mod`, etc.).
- Vérifier les SDK, paramètres de modèles et APIs récents via **Context7** (puis doc officielle / changelog si trop récent) — ne jamais deviner un paramètre de modèle ou d'API depuis la mémoire.

## 1. Architecture & routage de modèles

- **Complexité minimale** : démarrer avec appel simple → workflow déterministe (chaîne / routeur / parallèle) → boucle agentique bornée uniquement si le flot l'exige.
- **Routage par capacité** : modèles légers/rapides pour classification, extraction et routage ; modèles à fort raisonnement pour planification, arbitrage et synthèse complexe.
- **État sur disque** : tout état multi-étapes ou résultat d'évaluation vit sur disque/store persistant, jamais uniquement dans la fenêtre de contexte.
- **Boucles bornées** : imposer `max_steps`, `max_tokens`, timeout global et condition d'arrêt explicite sur tout agent autonome.

## 2. Sorties structurées & contrats d'outils (*Parse, don't hope*)

- Exiger des schémas stricts (Structured Outputs / JSON Schema / Pydantic / Zod) dès la frontière du modèle.
- En cas d'échec de validation : retry borné (1–2×) avec l'erreur de schéma en feedback, puis repli ou erreur explicite — jamais de cast silencieux ni de parsing regex fragile sur du JSON libre.
- **Outils d'agent** :
  - Signatures minimales, typées, avec descriptions non ambiguës et exemples de valeurs.
  - Principe du moindre privilège : outils de lecture séparés des actions d'écriture/destructrices.
  - **Idempotence** sur toute mutation (clé d'idempotence) et validation humaine explicite avant action irréversible.
  - Sanitizer et borner les sorties d'outils renvoyées au contexte pour éviter l'explosion de tokens et l'injection indirecte.

## 3. RAG & recherche hybride

- **Chunking structuré** : découper selon la structure du document (titres, fonctions, paragraphes) avec métadonnées sources (ID doc, version, section, permissions).
- **Hybride + reranking** : combiner recherche lexicale (BM25) + vectorielle dense, puis reranker les top-K avant injection dans le prompt.
- **ACL avant génération** : filtrer les droits d'accès *dans la requête de recherche*, jamais en post-filtrage sur les réponses générées.
- **Ancrage & refus** : exiger des citations vérifiables sur les sources récupérées et autoriser explicitement le modèle à répondre « information absente des sources » plutôt qu'halluciner.

## 4. Evaluation-Driven Development (EDD)

- Constituer un jeu de test représentatif (*golden dataset* incluant cas nominaux, ambiguïtés, injections et hors-périmètre) avant d'itérer sur le prompt.
- **Vérifications déterministes d'abord** (schéma, présence de citations, latence, coût, non-régression exacte), puis LLM-as-a-judge calibré uniquement pour les critères sémantiques.
- Versionner ensemble `prompt + modèle + retriever + seuils` et bloquer toute régression significative sur le benchmark de référence.

## 5. Résilience, sécurité & maîtrise des coûts

- **Résilience** : timeouts explicites, retry avec backoff exponentiel + jitter sur `429`/`5xx`, modèle de repli si SLA critique, et **circuit breaker** sur budget tokens/coût par requête et par utilisateur.
- **Sécurité** : séparer strictement instructions système et données non fiables (documents, pages web, inputs utilisateurs) ; redacter les PII/secrets avant envoi aux APIs externes et dans tous les logs.
- **Observabilité** : tracer chaque exécution (`traceId`, `model`, `promptVersion`, `inputTokens`, `cachedTokens`, `outputTokens`, `latencyMs`, `estimatedCost`, statut de validation).

## Checklist pré-livraison

- [ ] Contrats d'entrée/sortie strictement validés + bornes `max_steps`/`timeout`/budget en place
- [ ] Filtrage ACL appliqué côté retrieval et zéro PII/secret dans les traces
- [ ] Jeu d'éval exécuté après la dernière modification de prompt/modèle/retriever
- [ ] Checks natifs du dépôt (typecheck, lint, tests) tous verts
