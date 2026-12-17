---
name: senior-frontend
description: Production frontend engineering playbook covering component & state architecture, data fetching, forms, Core Web Vitals performance, accessibility (WCAG AA), frontend security, and behavioral testing across React/Next.js/Vue/Svelte/TypeScript. Portable across Claude Code and Antigravity (agy).
allowed-tools:
  - Read
  - Write
  - Edit
  - Glob
  - Bash
  - WebFetch
---

# Senior Frontend — UI Architecture, Accessibilité & Performance

Playbook d'ingénierie frontend pour livrer des interfaces rapides, accessibles, typées et testables sans sur-ingénierie.

## Étape 0 — Contexte et conventions du dépôt

- Lire `AGENTS.md`, `CLAUDE.md`, `docs/adrs/README.md` et `package.json` (framework, routeur, design system, gestion d'état, runner de tests).
- Réutiliser les composants, tokens de design et utilitaires existants ; vérifier les APIs du framework via **Context7**.

## 1. Architecture des composants & gestion d'état

- **Séparation nette** : composants de présentation purs (props typées, sans fetch) vs conteneurs / hooks / loaders orchestrant données et effets.
- **Placer chaque état au bon endroit** :
  - **État serveur** (cache, invalidation, retries) → outil dédié du projet (Query, SWR, Server Components/Loaders), pas dupliqué manuellement dans un store global.
  - **État URL** (filtres, pagination, onglets, recherche) → query params pour préserver partage et bouton retour.
  - **État UI local** (ouverture modale, saisie en cours) → au plus près du composant consommateur.
- **Typage strict** : aucune donnée API non validée/typée dans l'UI ; garder composants ≤ 250–300 lignes.

## 2. Chargement des données & résilience UI

- **Zéro waterfall** : paralléliser les requêtes indépendantes ou charger au niveau route/serveur.
- **Couvrir les 4 états sur chaque vue asynchrone** :
  1. *Loading* (skeleton dimensionné ou indicateur sans saut de mise en page)
  2. *Empty* (message clair + action de suite)
  3. *Error* (message compréhensible sans jargon technique + bouton réessayer)
  4. *Data* (rendu nominal)
- **Mises à jour optimistes** : toujours prévoir le rollback exact en cas d'échec API et annuler les requêtes obsolètes (`AbortController`).

## 3. Formulaires & retours utilisateur

- Schéma de validation partagé ou aligné avec le backend.
- Validation claire au blur/submit, messages d'erreur liés aux champs (`aria-invalid`, `aria-describedby`), focus déplacé sur le premier champ en erreur.
- Désactiver ou dédoublonner la soumission pendant l'envoi (`pending`) pour éviter les doubles créations.

## 4. Performance & Core Web Vitals

- **Mesurer avant d'optimiser** (DevTools / Lighthouse / profiler) ; éviter `useMemo`/`useCallback` inutiles qui obscurcissent le code sans gain mesuré.
- **LCP** : précharger/prioriser l'image ou police critique ; éviter le rendu client bloquant au-dessus de la ligne de flottaison.
- **CLS** : réserver explicitement largeur/hauteur ou `aspect-ratio` des images, médias et skeletons.
- **INP** : découper les grosses listes (virtualisation), charger en *lazy/code-splitting* les routes ou widgets lourds (éditeurs, graphiques) et éviter les re-rendus globaux sur frappe clavier.

## 5. Accessibilité (WCAG AA) & sécurité frontend

- **HTML sémantique d'abord** (`<button>`, `<a href>`, `<nav>`, `<main>`, `<label for>`) plutôt que des `<div>` cliquables.
- **Clavier & focus** : toute interaction accessible au clavier (`Tab`, `Enter`, `Escape`), focus visible préservé, piégeage et restauration du focus dans les modales/drawers, contrastes ≥ 4.5:1 (texte normal).
- **Sécurité** : zéro injection HTML brute non sanitizée (`dangerouslySetInnerHTML`, `v-html`), zéro secret privé dans les variables d'env exposées au client, protection CSRF/CSP respectée.

## 6. Tests comportementaux & vérification

- Tester le comportement vu par l'utilisateur (rôles ARIA, libellés, parcours E2E critiques) plutôt que les détails d'implémentation interne.
- Exécuter typecheck + linter + tests + build de production avant de conclure.
