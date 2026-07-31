#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/openai/pricing.html" \
  "https://developers.openai.com/api/docs/pricing.md"

curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/anthropic/pricing.html" \
  "https://platform.claude.com/docs/en/about-claude/pricing.md"

mkdir -p "$ROOT_DIR/tests/fixtures/deepseek"
curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/deepseek/pricing.html" \
  "https://api-docs.deepseek.com/zh-cn/quick_start/pricing"

mkdir -p "$ROOT_DIR/tests/fixtures/vercel"
curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/vercel/models.json" \
  "https://ai-gateway.vercel.sh/v1/models"

mkdir -p "$ROOT_DIR/tests/fixtures/stepfun"
curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/stepfun/details.md" \
  "https://platform.stepfun.com/docs/zh/guides/pricing/details.md"
