"""Built-in pricing plugins."""

from models_pricing.plugins.anthropic import Plugin as AnthropicPlugin
from models_pricing.plugins.bailian import Plugin as BailianPlugin
from models_pricing.plugins.cursor import Plugin as CursorPlugin
from models_pricing.plugins.deepseek import Plugin as DeepSeekPlugin
from models_pricing.plugins.google import Plugin as GooglePlugin
from models_pricing.plugins.kimi import Plugin as KimiPlugin
from models_pricing.plugins.minimax import Plugin as MinimaxPlugin
from models_pricing.plugins.openai import Plugin as OpenAIPlugin
from models_pricing.plugins.orcarouter import Plugin as OrcaRouterPlugin
from models_pricing.plugins.qwencloud import Plugin as QwenCloudPlugin
from models_pricing.plugins.siliconflow import Plugin as SiliconFlowPlugin
from models_pricing.plugins.stepfun import Plugin as StepFunPlugin
from models_pricing.plugins.vercel import Plugin as VercelPlugin
from models_pricing.plugins.xai import Plugin as XAIPlugin
from models_pricing.plugins.xiaomi import Plugin as XiaomiPlugin
from models_pricing.plugins.zenmux import Plugin as ZenMuxPlugin
from models_pricing.plugins.zhipu import Plugin as ZhipuPlugin

__all__ = [
    "AnthropicPlugin",
    "BailianPlugin",
    "CursorPlugin",
    "DeepSeekPlugin",
    "GooglePlugin",
    "KimiPlugin",
    "MinimaxPlugin",
    "OpenAIPlugin",
    "OrcaRouterPlugin",
    "QwenCloudPlugin",
    "SiliconFlowPlugin",
    "StepFunPlugin",
    "VercelPlugin",
    "XAIPlugin",
    "XiaomiPlugin",
    "ZenMuxPlugin",
    "ZhipuPlugin",
]
