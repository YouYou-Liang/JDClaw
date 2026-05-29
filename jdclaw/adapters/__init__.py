from typing import Dict, Type

from .alibaba import AlibabaAdapter
from .base import Adapter
from .bytedance import BytedanceAdapter
from .tencent import TencentAdapter

ADAPTERS: Dict[str, Type[Adapter]] = {
    BytedanceAdapter.company: BytedanceAdapter,
    TencentAdapter.company: TencentAdapter,
    AlibabaAdapter.company: AlibabaAdapter,
}


def company_names() -> list:
    return sorted(ADAPTERS)
