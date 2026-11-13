# Architecture Decision Records (ADR)

Journal des décisions d'architecture du projet. Une décision = un fichier, numéroté, jamais réécrit : une décision qui change est **remplacée** par un nouvel ADR qui référence l'ancien.

Format : [MADR](https://adr.github.io/madr/) allégé. Statuts : `Proposée`, `Acceptée`,
`Remplacée par ADR-XXXX`, `Dépréciée`.

## Index

| N° | Titre | Statut | Date |
|---|---|---|---|
| [0001](0001-premiere-decision.md) | Titre court de la décision | Acceptée | AAAA-MM-JJ |

## Questions ouvertes

Points identifiés pendant la conception et en attente d'un arbitrage ou d'une information externe :

- Sujet (ADR-XXXX).

## Écrire un nouvel ADR

1. Copier [`template.md`](template.md) en `NNNN-titre-en-kebab-case.md` (numéro suivant).
2. Remplir Contexte, Décision, Conséquences (dont *Règles qui en découlent pour le code*), Alternatives écartées et Références.
3. Ajouter la ligne dans l'index ci-dessus. Si l'ADR en remplace un autre, mettre à jour le statut de l'ancien et son entrée d'index.

