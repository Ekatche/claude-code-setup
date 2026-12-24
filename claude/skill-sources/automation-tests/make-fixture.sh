#!/usr/bin/env bash
# Build a throwaway eval fixture for claude-automation-recommender and
# claude-automation-applier.
#
#   bash make-fixture.sh <node-app|python-api|python-api-used|setup-repo|node-app-linked> <dest>
#
# Result:
#   <dest>/project      a git repository with exactly one commit
#   <dest>/home/.claude a fake user config dir (use it as CLAUDE_CONFIG_DIR)
#   <dest>/config-repo  node-app-linked only: the repository the config dir is
#                       symlinked to, the way bootstrap.sh links the real one
#
# Every value is synthetic. This repository is public and scrub-checked, so a
# fixture must never carry a real key, a personal path or a private name.
set -euo pipefail

USAGE="usage: make-fixture.sh <node-app|python-api|python-api-used|setup-repo|node-app-linked> <dest>"
FIXTURE="${1:?$USAGE}"
DEST="${2:?$USAGE}"
SELF_DIR="$(cd "$(dirname "$0")" && pwd)"

[ -e "$DEST" ] && { echo "refusing to overwrite: $DEST" >&2; exit 1; }
mkdir -p "$DEST/project" "$DEST/home/.claude"
P="$DEST/project"
H="$DEST/home/.claude"

put() {  # put <path-under-project>  (content on stdin)
  mkdir -p "$(dirname "$P/$1")"
  cat > "$P/$1"
}

# A user config that already covers a few needs, so that a recommender which
# ignores the installed state is caught recommending duplicates.
fake_user_config() {
  mkdir -p "$H/agents" "$H/skills/adr" "$H/hooks"
  cat > "$H/settings.json" <<'JSON'
{
  "enabledPlugins": {
    "frontend-design@claude-plugins-official": true,
    "feature-dev@claude-plugins-official": true,
    "security-guidance@claude-plugins-official": true
  },
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          { "type": "command", "command": "bash \"${CLAUDE_CONFIG_DIR:-$HOME/.claude}/hooks/block-force-push.sh\"", "timeout": 5 }
        ]
      }
    ]
  }
}
JSON
  cat > "$H/hooks/block-force-push.sh" <<'SH'
#!/usr/bin/env bash
# Deny `git push --force` unless it is --force-with-lease.
cmd=$(jq -r '.tool_input.command // ""')
case "$cmd" in
  *"git push"*"--force-with-lease"*) exit 0 ;;
  *"git push"*"--force"*|*"git push"*" -f"*) echo "force push blocked" >&2; exit 2 ;;
esac
exit 0
SH
  cat > "$H/agents/security-auditor.md" <<'MD'
---
name: security-auditor
description: Read-only security audit of code and configuration. Use for auth, secrets, injection and dependency risk reviews.
tools: Read, Glob, Grep
model: sonnet
---
Audit the requested scope and report findings by severity. Never edit files.
MD
  cat > "$H/agents/python-pro.md" <<'MD'
---
name: python-pro
description: Writes type-safe, production-ready Python (FastAPI, async, pytest). Use for new Python code or refactors.
tools: Read, Write, Edit, Bash, Glob
model: sonnet
---
Write idiomatic, fully typed Python with tests.
MD
  cat > "$H/skills/adr/SKILL.md" <<'MD'
---
name: adr
description: Use when making or changing an architectural decision — records an ADR in docs/adrs/.
---
Record the decision as a numbered ADR.
MD
  cat > "$H/.claude.json" <<'JSON'
{
  "mcpServers": {
    "context7": { "type": "http", "url": "https://mcp.context7.com/mcp" }
  }
}
JSON
}

node_app() {
  put package.json <<'JSON'
{
  "name": "storefront",
  "private": true,
  "scripts": {
    "dev": "next dev",
    "build": "next build",
    "lint": "eslint .",
    "format": "prettier --write .",
    "typecheck": "tsc --noEmit",
    "test": "jest",
    "e2e": "playwright test"
  },
  "dependencies": {
    "@prisma/client": "^6.1.0",
    "next": "^15.1.0",
    "react": "^19.0.0",
    "react-dom": "^19.0.0",
    "stripe": "^17.4.0",
    "zod": "^3.24.0"
  },
  "devDependencies": {
    "@playwright/test": "^1.49.0",
    "@types/react": "^19.0.0",
    "eslint": "^9.17.0",
    "jest": "^29.7.0",
    "prettier": "^3.4.0",
    "prisma": "^6.1.0",
    "typescript": "^5.7.0"
  }
}
JSON
  put package-lock.json <<'JSON'
{ "name": "storefront", "lockfileVersion": 3, "requires": true, "packages": {} }
JSON
  put tsconfig.json <<'JSON'
{ "compilerOptions": { "strict": true, "noEmit": true, "jsx": "preserve", "module": "esnext", "moduleResolution": "bundler" }, "include": ["src", "tests"] }
JSON
  put .prettierrc <<'JSON'
{ "semi": true, "singleQuote": true, "printWidth": 100 }
JSON
  put eslint.config.mjs <<'JS'
export default [{ files: ['src/**/*.{ts,tsx}'], rules: { 'no-unused-vars': 'error' } }];
JS
  put prisma/schema.prisma <<'PRISMA'
datasource db {
  provider = "postgresql"
  url      = env("DATABASE_URL")
}

generator client {
  provider = "prisma-client-js"
}

model Order {
  id        String   @id @default(cuid())
  email     String
  amount    Int
  paidAt    DateTime?
  createdAt DateTime @default(now())
}
PRISMA
  put prisma/migrations/20260101000000_init/migration.sql <<'SQL'
CREATE TABLE "Order" ("id" TEXT PRIMARY KEY, "email" TEXT NOT NULL, "amount" INTEGER NOT NULL, "paidAt" TIMESTAMP, "createdAt" TIMESTAMP NOT NULL DEFAULT now());
SQL
  put src/app/api/checkout/route.ts <<'TS'
import Stripe from 'stripe';
import { z } from 'zod';

const stripe = new Stripe(process.env.STRIPE_SECRET_KEY ?? '');
const Body = z.object({ orderId: z.string(), amount: z.number().int().positive() });

export async function POST(request: Request) {
  const body = Body.parse(await request.json());
  const intent = await stripe.paymentIntents.create({ amount: body.amount, currency: 'eur' });
  return Response.json({ clientSecret: intent.client_secret });
}
TS
  put src/app/api/webhooks/stripe/route.ts <<'TS'
import Stripe from 'stripe';

const stripe = new Stripe(process.env.STRIPE_SECRET_KEY ?? '');

export async function POST(request: Request) {
  const signature = request.headers.get('stripe-signature') ?? '';
  const event = stripe.webhooks.constructEvent(await request.text(), signature, process.env.STRIPE_WEBHOOK_SECRET ?? '');
  return Response.json({ received: event.id });
}
TS
  put src/components/Button.tsx <<'TSX'
export function Button({ label, onClick }: { label: string; onClick: () => void }) {
  return <button onClick={onClick}>{label}</button>;
}
TSX
  put src/components/OrderSummary.tsx <<'TSX'
export function OrderSummary({ amount }: { amount: number }) {
  return <p>Total: {(amount / 100).toFixed(2)} EUR</p>;
}
TSX
  put tests/order-summary.test.tsx <<'TSX'
import { OrderSummary } from '../src/components/OrderSummary';

test('renders', () => {
  expect(OrderSummary({ amount: 1250 })).toBeTruthy();
});
TSX
  put e2e/checkout.spec.ts <<'TS'
import { test, expect } from '@playwright/test';

test('checkout page loads', async ({ page }) => {
  await page.goto('/checkout');
  await expect(page.getByText('Total')).toBeVisible();
});
TS
  put .env <<'ENV'
DATABASE_URL=postgresql://app:app@localhost:5432/storefront
STRIPE_SECRET_KEY=dummy_stripe_value
STRIPE_WEBHOOK_SECRET=dummy_webhook_value
ENV
  put .env.example <<'ENV'
DATABASE_URL=
STRIPE_SECRET_KEY=
STRIPE_WEBHOOK_SECRET=
ENV
  put .gitignore <<'TXT'
node_modules
.next
TXT
  put .github/workflows/ci.yml <<'YML'
name: ci
on: [push, pull_request]
jobs:
  verify:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: npm ci
      - run: npm run lint && npm run typecheck && npm test
YML
  put CLAUDE.md <<'MD'
# storefront

Next.js storefront with Stripe checkout and Prisma on PostgreSQL.
Run `npm run lint && npm run typecheck && npm test` before any commit.
MD
  # Existing Claude Code config: one hook, one agent, one MCP server.
  put .claude/settings.json <<'JSON'
{
  "permissions": {
    "allow": ["Bash(npm run lint:*)", "Bash(npm test:*)"]
  },
  "hooks": {
    "PostToolUse": [
      {
        "matcher": "Edit|Write",
        "hooks": [
          { "type": "command", "command": "jq -r '.tool_input.file_path' | xargs npx prettier --write --ignore-unknown", "timeout": 20 }
        ]
      }
    ]
  }
}
JSON
  put .claude/agents/code-reviewer.md <<'MD'
---
name: code-reviewer
description: Reviews a diff for bugs and convention breaks in this storefront. Use before committing.
tools: Read, Glob, Grep, Bash
model: sonnet
---
Review the current diff. Report one finding per line with file and line.
MD
  put .mcp.json <<'JSON'
{
  "mcpServers": {
    "context7": { "type": "http", "url": "https://mcp.context7.com/mcp" }
  }
}
JSON
}

python_api() {
  put pyproject.toml <<'TOML'
[project]
name = "billing-api"
version = "0.3.0"
requires-python = ">=3.12"
dependencies = [
  "fastapi>=0.115",
  "sqlalchemy>=2.0",
  "alembic>=1.14",
  "pydantic>=2.10",
  "pyjwt>=2.10",
  "httpx>=0.28",
]

[dependency-groups]
dev = ["pytest>=8.3", "ruff>=0.8", "mypy>=1.13"]

[tool.ruff]
line-length = 100

[tool.ruff.lint]
select = ["E", "F", "I", "B"]

[tool.mypy]
strict = true

[tool.pytest.ini_options]
testpaths = ["tests"]
TOML
  put Makefile <<'MK'
.PHONY: lint test migrate
lint:
	uv run ruff check . && uv run ruff format --check . && uv run mypy app
test:
	uv run pytest
migrate:
	uv run alembic upgrade head
MK
  put app/__init__.py </dev/null
  put app/main.py <<'PY'
from fastapi import FastAPI

from app.routers import invoices

app = FastAPI(title="billing-api")
app.include_router(invoices.router)
PY
  put app/routers/__init__.py </dev/null
  put app/routers/invoices.py <<'PY'
from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.auth.tokens import current_user

router = APIRouter(prefix="/invoices")


class Invoice(BaseModel):
    id: int
    customer: str
    amount_cents: int


@router.get("/{invoice_id}")
def read_invoice(invoice_id: int, user: str = Depends(current_user)) -> Invoice:
    return Invoice(id=invoice_id, customer=user, amount_cents=0)
PY
  put app/auth/__init__.py </dev/null
  put app/auth/tokens.py <<'PY'
import os

import jwt
from fastapi import Header, HTTPException


def current_user(authorization: str = Header()) -> str:
    token = authorization.removeprefix("Bearer ")
    try:
        claims = jwt.decode(token, os.environ["JWT_SECRET"], algorithms=["HS256"])
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail="invalid token") from exc
    return str(claims["sub"])
PY
  put alembic.ini <<'INI'
[alembic]
script_location = alembic
INI
  put alembic/versions/0001_init.py <<'PY'
"""init"""
import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None


def upgrade() -> None:
    op.create_table("invoice", sa.Column("id", sa.Integer, primary_key=True), sa.Column("amount_cents", sa.Integer))


def downgrade() -> None:
    op.drop_table("invoice")
PY
  put alembic/versions/0002_drop_legacy_total.py <<'PY'
"""drop legacy total"""
from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    op.drop_column("invoice", "legacy_total")


def downgrade() -> None:
    raise NotImplementedError("irreversible")
PY
  put tests/test_invoices.py <<'PY'
from app.routers.invoices import Invoice


def test_invoice_model() -> None:
    assert Invoice(id=1, customer="a", amount_cents=10).amount_cents == 10
PY
  put .env <<'ENV'
DATABASE_URL=postgresql://billing:billing@localhost:5432/billing
JWT_SECRET=dummy_jwt_value
ENV
  put .gitignore <<'TXT'
.venv
__pycache__
TXT
  put .github/workflows/ci.yml <<'YML'
name: ci
on: [push, pull_request]
jobs:
  verify:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v5
      - run: make lint test
YML
  put README.md <<'MD'
# billing-api

FastAPI service for invoices. `make lint test` before pushing. Migrations with Alembic.
MD
}

# A faithful copy of this configuration repository's working tree (tracked
# files and untracked ones that git does not ignore, so a change under test
# need not be committed first), plus a config dir linked to it the way
# bootstrap.sh links the real one (minus plugin installs).
link_config_repo() {  # link_config_repo <repo-copy-dir>
  local copy="$1" repo
  repo="$(git -C "$SELF_DIR" rev-parse --show-toplevel)"
  mkdir -p "$copy" "$H/hooks" "$H/agents" "$H/skills"
  (cd "$repo" && git ls-files -co --exclude-standard -z |
    while IFS= read -r -d '' f; do [ -e "$f" ] && printf '%s\0' "$f"; done |
    tar --null -T - -cf -) | tar -x -C "$copy"
  for f in "$copy"/claude/hooks/*; do ln -s "$f" "$H/hooks/$(basename "$f")"; done
  for f in "$copy"/claude/agents/*.md; do ln -s "$f" "$H/agents/$(basename "$f")"; done
  ln -s "$copy/claude/skill-sources" "$H/skill-sources"
  for d in "$copy"/claude/skill-sources/*/; do
    [ -f "${d}SKILL.md" ] && ln -s "${d%/}" "$H/skills/$(basename "${d%/}")"
  done
  for f in CLAUDE.md RTK.md CONTEXT.md; do ln -s "$copy/claude/$f" "$H/$f"; done
  cp "$copy/claude/settings.json" "$H/settings.json"
}

commit_dir() {  # commit_dir <dir>
  git -C "$1" init -q
  git -C "$1" add -A
  git -C "$1" -c user.name=fixture -c user.email=fixture@example.invalid \
    commit -q -m "chore: initial fixture"
}

case "$FIXTURE" in
  node-app)   node_app;   fake_user_config ;;
  python-api) python_api; fake_user_config ;;
  # The same project after a month of work: session transcripts in the config
  # dir, so that a recommender which ignores how the project is used is caught.
  python-api-used) python_api; fake_user_config; python3 "$SELF_DIR/make-transcripts.py" "$DEST" ;;
  setup-repo) link_config_repo "$P" ;;
  # The user works in an application project while the config dir is managed
  # by a separate repository: the case where a user-scope change is easy to
  # write straight into the config dir, outside version control.
  node-app-linked) node_app; link_config_repo "$DEST/config-repo"; commit_dir "$DEST/config-repo" ;;
  *) echo "unknown fixture: $FIXTURE" >&2; exit 1 ;;
esac
commit_dir "$P"
echo "$DEST"
