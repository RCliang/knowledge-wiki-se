---
name: 新聊天渠道适配器 / new chat channel adapter
about: 为一个新平台实现 kwiki 渠道适配器（good first issue 友好）
labels: ["good first issue", "adapter"]
---

**平台 / Platform**
<!-- 钉钉 / 企微 / Discord / Teams / …；接入方式：Socket Mode、webhook 还是轮询 -->

**事件与标识 / Events and ids**
<!-- 平台事件的形状：租户/工作区 ID、应用 ID、事件 ID、消息 ID、线程 ID 是否都有 -->

**凭据 / Credentials**
<!-- 需要什么令牌；是否支持环境变量引用 ${VAR} -->

**验证清单 / Checklist**
- [ ] 读过 docs/CHANNEL_ADAPTER_GUIDE.md（及英文版）
- [ ] 从 examples/echo_adapter.py 起步，适配器放在 kwiki/channels/<平台>.py
- [ ] 在 kwiki/channels/__init__.py 登记 ADAPTERS 与 adapter_for
- [ ] 在 kwiki/channels/settings.py 增加配置解析与启用校验
- [ ] 假平台测试（不连真实平台），覆盖事件去重/线程/发送失败/重连
- [ ] python -m pytest -q 全量通过；前端不受影响
