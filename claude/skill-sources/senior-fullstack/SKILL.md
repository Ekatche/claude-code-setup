---
name: senior-fullstack
description: End-to-end fullstack delivery playbook for vertical slices spanning database, API contracts, backend logic, frontend UI, auth flows, cross-layer observability, and safe deployments. Portable across Claude Code and Antigravity (agy).
allowed-tools:
  - Read
  - Write
  - Edit
  - Glob
  - Bash
  - WebFetch
---

# Senior Fullstack — Livraison de Vertical Slices de Bout en Bout

Playbook d'architecture et de livraison transversale reliant base de données, backend, contrat d'API, interface utilisateur et déploiement sans régression.

## Étape 0 — Cartographier le dépôt et ses invariants

- Lire `AGENTS.md`, `CLAUDE.md`, `docs/adrs/README.md` et la structure monorepo/polyrepo (`package.json`, `pnpm-workspace.yaml`, `pyproject.toml`, `Makefile`, configs CI).
- Identifier comment les contrats sont partagés (types/schémas communs, OpenAPI, GraphQL, tRPC) et comment tournent les checks transverses.
- Si la demande introduit ou modifie un contrat d'API, un modèle de données ou une règle d'auth/propriété, enregistrer la décision via la skill `adr`.

## 1. Livraison par tranches verticales (*Vertical Slices*)

Plutôt que bâtir toute une couche isolément :
1. Partir du parcours utilisateur réel et de ses cas d'échec.
2. Concevoir le changement minimal cohérent : **schéma DB → logique métier & API → contrat typé → UI (4 états) → test d'intégration / E2E**.
3. Livrer des incréments déployables et testables indépendamment.

## 2. Source de vérité unique pour les contrats

- Éviter toute dérive entre backend et frontend : dériver les types clients depuis le contrat serveur (OpenAPI codegen, schéma Zod/TypeScript partagé, GraphQL codegen, tRPC).
- Traiter néanmoins la frontière réseau comme **non fiable** : le backend revalide toujours l'entrée et l'autorisation (jamais de confiance dans la validation UI ou les champs cachés).
- Ne jamais exposer directement les colonnes internes ou modèles DB bruts dans la réponse API sans projection explicite.

## 3. Auth de bout en bout & hygiène des variables d'environnement

- **Sessions / Tokens** : privilégier cookies `HttpOnly; Secure; SameSite` (ou tokens courte durée + rotation sécurisée) gérés côté serveur ; gérer proprement l'expiration `401` côté client (refresh contrôlé ou redirection propre sans boucle infinie).
- **Frontière d'autorisation** : UI masque/affiche pour l'ergonomie, mais le serveur applique systématiquement le contrôle d'accès objet/rôle.
- **Env client vs serveur** : vérifier strictement qu'aucune clé API, secret DB ou token privé ne fuite dans un préfixe public (`NEXT_PUBLIC_*`, `VITE_*`, bundle client).

## 4. Cohérence temps réel, cache & diagnostic transverse

- Choisir le bon mécanisme de fraîcheur : requête simple → polling borné → SSE (flux unidirectionnel serveur→client) → WebSockets (temps réel bidirectionnel).
- Après toute mutation réussie, invalider explicitement les caches/requêtes affectés ou appliquer un retour optimiste avec rollback.
- **Corrélation bout-en-bout** : propager un `X-Request-Id` / `traceparent` du client jusqu'aux logs backend et jobs déclenchés pour diagnostiquer un incident en < 5 minutes.

## 5. Déploiements sûrs & porte de sortie CI

- **Rétrocompatibilité** : déployer les changements DB et API additifs *avant* les consommateurs frontend qui en dépendent, et ne supprimer les anciens champs qu'une fois les anciens clients drainés.
- Vérifier avant clôture dans le tour même :
  - Migrations / schémas cohérents
  - Typecheck + Lint sur tous les packages touchés
  - Tests unitaires, d'intégration et parcours E2E critiques verts
  - Build de production complet sans avertissement bloquant ni code mort
