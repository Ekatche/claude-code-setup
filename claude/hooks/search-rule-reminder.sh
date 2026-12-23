#!/usr/bin/env bash
# UserPromptSubmit hook — réinjecte la hiérarchie de recherche orientée coût/tokens
# à chaque tour pour qu'elle reste fraîche dans le contexte du modèle.
#
# Écrit aussi turn_start.<session_id> : marque le début du tour courant pour que
# block-grep-search.sh exige une activité tier1/tier2/tier3 DANS ce tour (pas une simple
# fraîcheur "il y a moins de 10 min" qui peut provenir d'une tâche précédente sans
# rapport, y compris après /clear — faille corrigée le 10/07).
#
# Corrigé 2026-08-03 : gsd-graphify retiré (désinstallé 2026-07-29, cf CLAUDE.md
# projet) ; ast-grep/rtk grep ajoutés pour matcher les tiers réels de
# block-grep-search.sh / track-search.sh.
STATE_DIR="${HOME}/.claude/state"
mkdir -p "$STATE_DIR"
input=$(cat)
session_id=$(echo "$input" | jq -r '.session_id // "unknown"' 2>/dev/null || echo "unknown")
date +%s > "${STATE_DIR}/turn_start.${session_id}.txt" 2>/dev/null || true

cat <<'JSON'
{"hookSpecificOutput":{"hookEventName":"UserPromptSubmit","additionalContext":"RECHERCHE — cible avant de chercher large :\n  • Fichier connu → rtk grep -n '<texte>' <fichier>, directement\n  • Symbole connu → mcp__token-savior__find_symbol, avec project\n  • Question en langage naturel → mgrep '<question>'\n  • Forme de code → ast-grep -p '<motif>' -l <lang> ; structure d'un fichier → ast-grep outline\n  • grep -r, rg ou rtk grep sur un dossier, find -name → BLOQUÉS sans l'un des outils ci-dessus dans le tour\n  • Read > 500 lignes → offset/limit obligatoires\n\nWEB : doc de lib → Context7 ; question → mgrep --web (repli quota : WebSearch) ; URL connue → WebFetch, puis firecrawl si vide ou JS ; PDF/DOCX/XLSX local → firecrawl parse.\n\nRetour court (fichier:ligne + extrait), questions groupées en un seul appel. Détail : CONTEXT.md."}}
JSON
