#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/openai/pricing.html" \
  "https://developers.openai.com/api/docs/pricing.md"

# OpenAI publishes one Markdown page per model; the index links all of them.
# Only the pages the tests read are kept as fixtures.
curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/openai/models-all.md" \
  "https://developers.openai.com/api/docs/models/all.md"
mkdir -p "$ROOT_DIR/tests/fixtures/openai/models"
for model in gpt-5 gpt-5.5 gpt-5.2-pro gpt-5.3-codex gpt-5-pro gpt-realtime-2.1 gpt-image-2; do
  curl -L --fail --compressed \
    -o "$ROOT_DIR/tests/fixtures/openai/models/$model.md" \
    "https://developers.openai.com/api/docs/models/$model.md"
done

curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/anthropic/pricing.html" \
  "https://platform.claude.com/docs/en/about-claude/pricing.md"

curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/anthropic/models-overview.md" \
  "https://platform.claude.com/docs/en/about-claude/models/overview.md"

curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/anthropic/effort.md" \
  "https://platform.claude.com/docs/en/build-with-claude/effort.md"

mkdir -p "$ROOT_DIR/tests/fixtures/deepseek"
curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/deepseek/pricing.html" \
  "https://api-docs.deepseek.com/zh-cn/quick_start/pricing"
curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/deepseek/thinking-mode.html" \
  "https://api-docs.deepseek.com/zh-cn/guides/thinking_mode"

mkdir -p "$ROOT_DIR/tests/fixtures/vercel"
curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/vercel/models.json" \
  "https://ai-gateway.vercel.sh/v1/models"

mkdir -p "$ROOT_DIR/tests/fixtures/xai"
curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/xai/models.md" \
  "https://docs.x.ai/developers/models.md"
mkdir -p "$ROOT_DIR/tests/fixtures/xai/models"
for model in grok-4.5 grok-4.20-0309-reasoning; do
  curl -L --fail --compressed \
    -o "$ROOT_DIR/tests/fixtures/xai/models/$model.md" \
    "https://docs.x.ai/developers/models/$model.md"
done

# The Gemini pricing page is served by Google AI Studio, which publishes the
# page content as a Markdown export; the `.md.txt` suffix returns that Markdown
# for any Accept header. The HTML shell at the same URL carries no pricing
# tables, so the Markdown export is the fixture source.
mkdir -p "$ROOT_DIR/tests/fixtures/google"
curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/google/pricing.md" \
  "https://ai.google.dev/gemini-api/docs/pricing.md.txt"
curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/google/models.md" \
  "https://ai.google.dev/gemini-api/docs/models.md.txt"
curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/google/thinking.md" \
  "https://ai.google.dev/gemini-api/docs/thinking.md.txt"
# Model pages carry the limits and input modalities; one page per label format
# (unified context window vs separate input/output token limits) is enough.
for slug in gemini-helium gemini-2.5-flash-lite; do
  curl -L --fail --compressed \
    -o "$ROOT_DIR/tests/fixtures/google/model-${slug}.md" \
    "https://ai.google.dev/gemini-api/docs/models/${slug}.md.txt"
done

# cursor.com serves Markdown to non-browser user agents; the server-rendered
# HTML pricing tables need a browser-like User-Agent and Accept header.
mkdir -p "$ROOT_DIR/tests/fixtures/cursor"
curl -L --fail --compressed \
  -H "User-Agent: Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36" \
  -H "Accept: text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8" \
  -o "$ROOT_DIR/tests/fixtures/cursor/pricing.html" \
  "https://cursor.com/docs/models-and-pricing"

mkdir -p "$ROOT_DIR/tests/fixtures/stepfun"
curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/stepfun/details.md" \
  "https://platform.stepfun.com/docs/zh/guides/pricing/details.md"
curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/stepfun/reasoning.md" \
  "https://platform.stepfun.com/docs/zh/guides/developer/reasoning.md"

mkdir -p "$ROOT_DIR/tests/fixtures/kimi"
# Kimi's Markdown export (`pricing/chat.md`) renders every pricing DocTable as an
# empty <table> shell; the row data only survives in the page's React Server
# Components payload, so the HTML page is the fixture source.
curl -L --fail --compressed \
  -H "User-Agent: models-pricing/0.1 (+https://github.com/)" \
  -H "Accept: text/html,application/json,text/plain;q=0.9,*/*;q=0.8" \
  -o "$ROOT_DIR/tests/fixtures/kimi/pricing-chat.html" \
  "https://platform.kimi.com/docs/pricing/chat"
curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/kimi/models-overview.md" \
  "https://platform.kimi.com/docs/api/models-overview.md"

mkdir -p "$ROOT_DIR/tests/fixtures/minimax"
# MiniMax merged the former pay-as-you-go page into the pricing overview, and
# dropped the retired M2.x line from it.
curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/minimax/pricing-overview.md" \
  "https://platform.minimaxi.com/docs/pricing/overview.md"
curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/minimax/text-generation.md" \
  "https://platform.minimaxi.com/docs/guides/text-generation.md"
# Effort levels per model live in the model comparison page.
curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/minimax/text-models-matrix.md" \
  "https://platform.minimaxi.com/docs/guides/text-models-matrix.md"

# Xiaomi's docs moved to mimo.mi.com, which server-renders the pricing tables;
# platform.xiaomimimo.com/docs only serves an SPA shell. pricing.md is a frozen
# legacy-format fixture whose source no longer exists, so it is not refreshed.
mkdir -p "$ROOT_DIR/tests/fixtures/xiaomi"
curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/xiaomi/pricing-current.html" \
  "https://mimo.mi.com/docs/en-US/price/pay-as-you-go"
curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/xiaomi/models.json" \
  "https://platform.xiaomimimo.com/api/v1/models"

# The pricing table is server-rendered, but the context windows only live in
# the model catalog streamed through the page's inline scripts, so the full
# page is kept.
mkdir -p "$ROOT_DIR/tests/fixtures/siliconflow"
curl -L --fail --compressed \
  -H "User-Agent: models-pricing/0.1 (+https://github.com/)" \
  -H "Accept: text/html,application/json,text/plain;q=0.9,*/*;q=0.8" \
  -o "$ROOT_DIR/tests/fixtures/siliconflow/pricing.html" \
  "https://siliconflow.cn/pricing"

mkdir -p "$ROOT_DIR/tests/fixtures/zenmux"
curl -L --fail --compressed \
  -o "$ROOT_DIR/tests/fixtures/zenmux/listByFilter.json" \
  "https://zenmux.ai/api/frontend/model/listByFilter"

# Zhipu publishes API pricing as a Markdown page on its docs site; the pricing
# site page loads the same data through an authenticated API, so the docs
# Markdown export is the fixture source.
mkdir -p "$ROOT_DIR/tests/fixtures/zhipu"
curl -L --fail --compressed \
  -H "User-Agent: models-pricing/0.1 (+https://github.com/)" \
  -o "$ROOT_DIR/tests/fixtures/zhipu/pricing.md" \
  "https://docs.bigmodel.cn/cn/guide/start/pricing.md"
# Context windows and output limits come from the model overview table; input
# modalities come from the linked per-model pages. The tests use one text page
# with per-model tabs and one vision page.
curl -L --fail --compressed \
  -H "User-Agent: models-pricing/0.1 (+https://github.com/)" \
  -o "$ROOT_DIR/tests/fixtures/zhipu/model-overview.md" \
  "https://docs.bigmodel.cn/cn/guide/start/model-overview.md"
curl -L --fail --compressed \
  -H "User-Agent: models-pricing/0.1 (+https://github.com/)" \
  -o "$ROOT_DIR/tests/fixtures/zhipu/model-text-glm-4.md" \
  "https://docs.bigmodel.cn/cn/guide/models/text/glm-4.md"
curl -L --fail --compressed \
  -H "User-Agent: models-pricing/0.1 (+https://github.com/)" \
  -o "$ROOT_DIR/tests/fixtures/zhipu/model-text-glm-5.3.md" \
  "https://docs.bigmodel.cn/cn/guide/models/text/glm-5.3.md"
curl -L --fail --compressed \
  -H "User-Agent: models-pricing/0.1 (+https://github.com/)" \
  -o "$ROOT_DIR/tests/fixtures/zhipu/model-vlm-glm-5v-turbo.md" \
  "https://docs.bigmodel.cn/cn/guide/models/vlm/glm-5v-turbo.md"

# Qwen Cloud's model marketplace is rendered in the browser from a public,
# unauthenticated gateway API. The cn-beijing catalog is paged, at most 60
# model groups per page.
mkdir -p "$ROOT_DIR/tests/fixtures/qwencloud"
for page in 1 2; do
  curl -L --fail --compressed \
    -o "$ROOT_DIR/tests/fixtures/qwencloud/models-page-$page.json" \
    -d product=sfm_bailian \
    -d action=IntlBroadScopeAspnGateway \
    -d region=cn-beijing \
    --data-urlencode "params={\"Api\":\"zeldaHttp.dashscopeModel./zelda/api/v1/modelCenter/listFoundationModels\",\"Data\":{\"cornerstoneParam\":{\"consoleSite\":\"CN_BEIJING_QWENCLOUD\",\"domain\":\"www.qwencloud.com\",\"productCode\":\"p_efm\",\"protocol\":\"V2\",\"xsp_lang\":\"en-US\"},\"V\":\"1.0\",\"input\":{\"pageNo\":$page,\"pageSize\":60,\"group\":true,\"queryPrice\":true}}}" \
    "https://cn-beijing-cs-data.qwencloud.com/data/api.json?action=IntlBroadScopeAspnGateway&product=sfm_bailian&api=zeldaHttp.dashscopeModel./zelda/api/v1/modelCenter/listFoundationModels"
done

# Bailian's console marketplace calls the same gateway API as Qwen Cloud
# through the console data host, without login. The cn-beijing catalog is
# paged, at most 60 model groups per page.
mkdir -p "$ROOT_DIR/tests/fixtures/bailian"
for page in 1 2 3; do
  curl -L --fail --compressed \
    -o "$ROOT_DIR/tests/fixtures/bailian/models-page-$page.json" \
    -d product=sfm_bailian \
    -d action=BroadScopeAspnGateway \
    -d region=cn-beijing \
    --data-urlencode "params={\"Api\":\"zeldaHttp.dashscopeModel./zelda/api/v1/modelCenter/listFoundationModels\",\"Data\":{\"cornerstoneParam\":{\"consoleSite\":\"BAILIAN_ALIYUN\",\"domain\":\"bailian.console.aliyun.com\",\"productCode\":\"p_efm\",\"protocol\":\"V2\",\"xsp_lang\":\"zh-CN\"},\"V\":\"1.0\",\"input\":{\"pageNo\":$page,\"pageSize\":60,\"group\":true,\"queryPrice\":true}}}" \
    "https://bailian-cs.console.aliyun.com/data/api.json?action=BroadScopeAspnGateway&product=sfm_bailian&api=zeldaHttp.dashscopeModel./zelda/api/v1/modelCenter/listFoundationModels"
done

# models.dev publishes its whole catalog as one JSON file; the fixture keeps
# only the providers the plugins and the vendor fallback look up.
mkdir -p "$ROOT_DIR/tests/fixtures/models_dev"
MODELS_DEV_JSON="$(mktemp)"
trap 'rm -f "$MODELS_DEV_JSON"' EXIT
curl -L --fail --compressed -o "$MODELS_DEV_JSON" "https://models.dev/api.json"
uv run --project "$ROOT_DIR" python - "$MODELS_DEV_JSON" "$ROOT_DIR/tests/fixtures/models_dev/api.json" <<'PY'
import json
import sys

from models_pricing.core.models_dev import ORIGIN_PROVIDERS
from models_pricing.core.plugin import builtin_plugins

source, target = sys.argv[1:]
keep = set(ORIGIN_PROVIDERS) | {
    provider_id for plugin in builtin_plugins() for provider_id in plugin.models_dev_providers
}
with open(source, encoding="utf-8") as file:
    catalog = json.load(file)
with open(target, "w", encoding="utf-8") as file:
    json.dump({key: value for key, value in catalog.items() if key in keep}, file, ensure_ascii=False, indent=1)
    file.write("\n")
PY
