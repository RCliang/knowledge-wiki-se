# 三领域问答基线

样本和题目位于 tests/fixtures/domains。个人、研究样本为合成资料；工程样本复用 Demo，changes 内的上线记录为合成测试。初始问题以 raw 为基线，changes 用于单独的更新试验。

```bash
python -m evals.domains.run --suite personal --mode offline
python -m evals.domains.run --suite research --mode offline
python -m evals.domains.run --suite engineering --mode offline
python -m evals.domains.run --suite personal --mode offline --variant changed
```

离线模式以固定回答验证评分器和数据格式。每组 20 个初始问题和 5 个增量问题。它不衡量真实模型能力。live 模式使用显式配置的已构建对应领域库，输出每题答案、检索候选、Token、必要词项及引用差异。

```bash
python -m evals.domains.run --suite personal --mode live --config config.yaml
```

词项匹配和来源 ID 检查是初步自动检查。实际正确率、语义引用支持度与范围判断应在这些结果之上人工核验。录入原文前只复制 raw，不能把题目、期望答案或评分数据放进知识库。更新测试将 changes 中同名资料覆盖到原始语料，新增资料正常导入，增量构建后使用 `--variant changed` 运行。
