"""第 05 步起低频模块默认关闭。各模块自身的测试只验证模块内部逻辑，这里把登记表的默认值临时改为开启；
功能开关本身（默认关闭、路由拦截、所有者开关、全站覆盖、迁移）由 test_features.py 用真实默认值验证。"""
import sys

import pytest


@pytest.fixture(autouse=True)
def _modules_on_by_default(request):
    if request.node.path.name == 'test_features.py':
        yield
        return
    features = sys.modules.get('features')   # 测试文件导入 app 时已加载；不改动 sys.path，避免影响其他模块的导入顺序
    if not hasattr(features, 'FEATURES'):
        yield
        return
    saved = [(f, f['default']) for f in features.FEATURES]
    for f, _ in saved:
        f['default'] = True
    try:
        yield
    finally:
        for f, value in saved:
            f['default'] = value
