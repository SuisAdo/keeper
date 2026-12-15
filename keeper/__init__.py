"""Keeper 是面向软件维护与自主编码的事件驱动 Agent 运行时。

``keeper start`` 接收事件并协调工单、隔离执行与验证。
``keeper run`` 提供交互式会话，两种入口共享配置、工具与追踪基础设施。
"""

import logging as _logging
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _pkg_version

from keeper.product import DISTRIBUTION_NAME, PRODUCT_LOGO


class _LiteLLMBotocorePreloadFilter(_logging.Filter):
    """过滤 LiteLLM 因缺少 ``botocore`` 产生的 Bedrock/SageMaker Pre-load Warnings。

    未安装 ``botocore`` 时，LiteLLM 会在 Import-time 输出这些日志；而 ``boto3`` 在 Keeper 中只是
    Optional Extra，不属于 Default Dependencies。对于不使用 AWS Bedrock / SageMaker 的用户，这些
    Warning 只是 Noise。

    Filter 只屏蔽两条已知 Pre-load Pattern，不隐藏其他 LiteLLM 日志。如果用户真的调用上述
    Providers，Downstream Call 仍会暴露比 Pre-load Chatter 更清晰的依赖错误，因此这里不会把实际
    Provider Failure 伪装成成功。
    """

    _patterns = (
        "could not pre-load bedrock-runtime response stream shape",
        "could not pre-load sagemaker-runtime response stream shape",
    )

    def filter(self, record: _logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            return True
        return not any(p in msg for p in self._patterns)


_logging.getLogger("LiteLLM").addFilter(_LiteLLMBotocorePreloadFilter())

try:
    __version__ = _pkg_version(DISTRIBUTION_NAME)
except PackageNotFoundError:
    __version__ = "0.0.0+unknown"
__logo__ = PRODUCT_LOGO
