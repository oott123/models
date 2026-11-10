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

mkdir -p "$ROOT_DIR/tests/fixtures/xai"
curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/xai/models.md" \
  "https://docs.x.ai/developers/models.md"

# The Gemini pricing page's own Markdown export (pricing.md.txt) lags the HTML:
# at the time of writing it omitted gemini-4-argon and several other models, so
# the HTML page is the fixture source.
mkdir -p "$ROOT_DIR/tests/fixtures/google"
curl -L --fail --compressed \
  -H "User-Agent: models-pricing/0.1 (+https://github.com/)" \
  -H "Accept: text/html,application/json,text/plain;q=0.9,*/*;q=0.8" \
  -o "$ROOT_DIR/tests/fixtures/google/pricing.html" \
  "https://ai.google.dev/gemini-api/docs/pricing"

# The Cursor pricing table is rendered from a model array embedded in one of
# the site's JavaScript chunks; the chunk filename is hashed per deploy, so
# discover it from the pricing page HTML. The exporting module is minified, so
# the chunk is identified by the shape of the array's first entry.
mkdir -p "$ROOT_DIR/tests/fixtures/cursor"
CURSOR_PAGE="$(curl -L --fail --compressed "https://cursor.com/docs/models-and-pricing")"
CURSOR_CHUNK_FOUND=""
for src in $(printf '%s' "$CURSOR_PAGE" | grep -o 'src="/[^"?]*\.js' | sed 's/^src="//' | awk '!seen[$0]++'); do
  chunk="$(curl -L --fail --compressed "https://cursor.com${src}")"
  if printf '%s' "$chunk" | grep -q '\[{id:"[^"]*",slug:"[^"]*",'; then
    printf '%s' "$chunk" > "$ROOT_DIR/tests/fixtures/cursor/models-chunk.js"
    CURSOR_CHUNK_FOUND=1
    break
  fi
done
if [ -z "$CURSOR_CHUNK_FOUND" ]; then
  echo "error: could not find Cursor pricing data chunk" >&2
  exit 1
fi

mkdir -p "$ROOT_DIR/tests/fixtures/stepfun"
curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/stepfun/details.md" \
  "https://platform.stepfun.com/docs/zh/guides/pricing/details.md"

mkdir -p "$ROOT_DIR/tests/fixtures/kimi"
# Kimi's Markdown export (`pricing/chat.md`) renders every pricing DocTable as an
# empty <table> shell; the row data only survives in the page's React Server
# Components payload, so the HTML page is the fixture source.
curl -L --fail --compressed \
  -H "User-Agent: models-pricing/0.1 (+https://github.com/)" \
  -H "Accept: text/html,application/json,text/plain;q=0.9,*/*;q=0.8" \
  -o "$ROOT_DIR/tests/fixtures/kimi/pricing-chat.html" \
  "https://platform.kimi.com/docs/pricing/chat"

mkdir -p "$ROOT_DIR/tests/fixtures/minimax"
# MiniMax merged the former pay-as-you-go page into the pricing overview, and
# dropped the retired M2.x line from it.
curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/minimax/pricing-overview.md" \
  "https://platform.minimaxi.com/docs/pricing/overview.md"

# Xiaomi's docs server content-negotiates on the CLI fetch headers; plain
# curl gets an SPA shell without pricing tables. pricing.md is a frozen
# legacy-format fixture whose source no longer exists, so it is not refreshed.
mkdir -p "$ROOT_DIR/tests/fixtures/xiaomi"
curl -L --fail --compressed \
  -H "User-Agent: models-pricing/0.1 (+https://github.com/)" \
  -H "Accept: text/html,application/json,text/plain;q=0.9,*/*;q=0.8" \
  -o "$ROOT_DIR/tests/fixtures/xiaomi/pricing-current.html" \
  "https://platform.xiaomimimo.com/docs/en-US/price/pay-as-you-go"

mkdir -p "$ROOT_DIR/tests/fixtures/zenmux"
curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/zenmux/listByFilter.json" \
  "https://zenmux.ai/api/frontend/model/listByFilter"

# Zhipu embeds pricing data in the site JS bundle referenced by the pricing
# page; extract the current bundle URL like APP_SCRIPT_PATTERN in
# src/models_pricing/plugins/zhipu.py does.
mkdir -p "$ROOT_DIR/tests/fixtures/zhipu"
zhipu_page="$(curl -L --fail --compressed "https://bigmodel.cn/pricing")"
zhipu_src="$(printf '%s' "$zhipu_page" | grep -oE 'src="[^"]*/js/app\.[^"]+\.js"' | head -n 1 | sed 's/^src="//; s/"$//')"
case "$zhipu_src" in
  //*) zhipu_src="https:$zhipu_src" ;;
  http*) ;;
  /*) zhipu_src="https://bigmodel.cn$zhipu_src" ;;
  *) echo "error: could not locate Zhipu app bundle URL on https://bigmodel.cn/pricing" >&2; exit 1 ;;
esac
curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/zhipu/app.js" \
  "$zhipu_src"
