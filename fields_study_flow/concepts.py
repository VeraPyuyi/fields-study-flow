"""Shared bilingual concept identities for ranking and prerequisite matching."""
import re


ALIASES = {
    'math': ('数学', '高等数学', '高数', '微积分', 'calculus', 'mathematics', 'math'),
    'linear algebra': ('线性代数', '线代', '矩阵', 'linear algebra'),
    'probability': ('概率论与数理统计', '数理统计', '概率论', '概率统计', '概率', '统计', 'statistics', 'probability'),
    'regression': ('线性回归', '逻辑回归', '回归', 'linear regression', 'logistic regression', 'regression'),
    'python': ('编程', 'python'),
    'machine learning': ('机器学习', '白板推导', '统计学习', 'machine learning', 'ml'),
    'deep learning': ('深度学习', '神经网络', 'neural networks', 'neural network', 'deep learning', 'dl'),
    'transformer': ('变换器', '自注意力', 'self attention', 'transformer', 'bert'),
    'attention': ('注意力机制', '注意力', 'attention'),
    'diffusion': ('扩散模型', '生成模型', '扩散', 'diffusion models', 'diffusion'),
    'llm': (
        '大语言模型',
        '大模型',
        '语言模型',
        'large language models',
        'large language model',
        'language model',
        'llm',
        'gpt',
    ),
    'nlp': ('自然语言处理', 'natural language processing', 'nlp'),
    'cnn': (
        '卷积神经网络',
        '卷积',
        '计算机视觉',
        '视觉',
        'computer vision',
        'convolutional neural network',
        'cnn',
        'cv',
    ),
    'yolo': ('目标检测', 'object detection', 'yolo'),
    'reinforcement learning': ('强化学习', '策略梯度', 'policy gradient', 'reinforcement learning', 'rl'),
    'ppo': ('近端策略优化', 'ppo'),
    'data structures': ('数据结构', 'data structures', 'data structure'),
    'algorithms': ('算法', 'algorithms', 'algorithm'),
    'operating systems': ('操作系统', 'operating systems', 'operating system'),
    'database': ('数据库', 'database'),
    'transaction': ('事务', 'transaction'),
}
DOMAINS = {
    'programming': {'python', 'data structures', 'algorithms', 'operating systems'},
    'math': {'linear algebra', 'probability', 'math'},
    'ml_dl': {
        'transformer',
        'diffusion',
        'machine learning',
        'deep learning',
        'llm',
        'nlp',
        'regression',
        'yolo',
        'cnn',
        'ppo',
        'trpo',
        'attention',
        'reinforcement learning',
    },
}

_ALIAS_TO_CONCEPT = {alias: canonical for canonical, aliases in ALIASES.items() for alias in aliases}
_PATTERN = re.compile('|'.join(
    r'(?<![a-z0-9])' + re.escape(alias) + r'(?![a-z0-9])' if alias.isascii() else re.escape(alias)
    for alias in sorted(_ALIAS_TO_CONCEPT, key=len, reverse=True)
))


def tokenize(value: str) -> set[str]:
    normalized = ' '.join(value.lower().replace('/', ' ').replace('-', ' ').split())
    concepts = set()

    def consume(match):
        concepts.add(_ALIAS_TO_CONCEPT[match.group()])
        return ' '

    remaining = _PATTERN.sub(consume, normalized)
    concepts.update(re.findall(r'[\w]+', remaining))
    return concepts


def concept_id(value: str) -> str:
    normalized = ' '.join(value.lower().replace('/', ' ').replace('-', ' ').split())
    return _ALIAS_TO_CONCEPT.get(normalized, normalized)


def dominant_domain(value: str) -> str | None:
    terms = tokenize(value)
    counts = {domain: len(terms & concepts) for domain, concepts in DOMAINS.items()}
    maximum = max(counts.values())
    matches = [domain for domain, count in counts.items() if count == maximum]
    return matches[0] if maximum and len(matches) == 1 else None
