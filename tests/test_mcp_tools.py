from fields_study_flow.mcp_tools import _guess_source, searchResources, validateSources, ingestUrl, buildRoadmap
from fields_study_flow.offline_catalog import offline_resources_for_goal
from fields_study_flow.sources import SourceRegistry


def test_imported_safe_notes_and_parsed_host_validation():
    for url in ['HTTPS://ARXIV.ORG/abs/1706.03762?utm_source=a', 'https://example.org/?next=sci-hub']:
        resource = ingestUrl(url)
        plan = buildRoadmap('paper', {}, [resource])
        assert validateSources(plan)['valid']
    safe = {'title': 'safe', 'url': 'https://example.org', 'license_or_access_note': 'do not bypass login; do not copy long copyrighted passages; do not download video'}
    assert validateSources({'phases': [{'resources': [safe]}]})['valid']


def test_offline_diffusion_bilibili_resource_uses_canonical_video_url():
    bilibili_items = [r.to_dict() for r in offline_resources_for_goal('diffusion') if r.source == 'bilibili']
    assert bilibili_items
    assert all(item['url'].startswith('https://www.bilibili.com/video/BV') for item in bilibili_items)
    assert validateSources({'phases': [{'resources': bilibili_items}]})['valid']


def test_guess_source_matches_all_18_registry_ids_and_rejects_spoofed_hosts():
    registry_ids = set(SourceRegistry.default().sources)
    sample_urls = {
        'github': 'https://github.com/karpathy/nanoGPT',
        'arxiv': 'https://arxiv.org/abs/1706.03762',
        'openalex': 'https://openalex.org/W2963403868',
        'semantic-scholar': 'https://www.semanticscholar.org/paper/204e3073870fae3d05bcbc2f6a8e263d9b72e776',
        'unpaywall': 'https://doi.org/10.48550/arXiv.1706.03762',
        'papers-with-code': 'https://paperswithcode.com/paper/attention-is-all-you-need',
        'youtube': 'https://youtu.be/kCc8FmEb1nY',
        'bilibili': 'https://www.bilibili.com/video/BV1Wv411h7kN',
        'zhihu': 'https://zhuanlan.zhihu.com/p/338817680',
        'hugging-face': 'https://huggingface.co/openai-community/gpt2',
        'kaggle': 'https://www.kaggle.com/learn/intro-to-machine-learning',
        'mit-ocw': 'https://ocw.mit.edu/courses/18-06-linear-algebra-spring-2010/',
        'google-mlcc': 'https://developers.google.com/machine-learning/crash-course/linear-regression',
        'fast-ai': 'https://course.fast.ai/Lessons/lesson1.html',
        'deep-learning-ai': 'https://www.deeplearning.ai/short-courses/chatgpt-prompt-engineering-for-developers/',
        'coursera': 'https://www.coursera.org/specializations/machine-learning-introduction',
        'xuetangx': 'https://www.xuetangx.com/course/THU08091000267',
        'icourse163': 'https://www.icourse163.org/course/BIT-268001',
    }
    assert set(sample_urls) == registry_ids
    for expected_id, sample_url in sample_urls.items():
        assert _guess_source(sample_url) == expected_id
        assert ingestUrl(sample_url)['source'] == expected_id
    for spoofed in ('https://github.com.evil.example/a/b', 'https://example.org/?next=huggingface'):
        assert _guess_source(spoofed) == 'user-url'


def test_structured_access_policy_rejects_unsafe_operations():
    for policy in [{'action': 'download_video'}, {'action': 'hotlink'}, {'bypass_login': True}, {'authorized': False}, {'mirror': True}]:
        resource = ingestUrl('https://example.org/open')
        resource['metadata']['access_policy'] = policy
        assert not validateSources({'phases': [{'resources': [resource]}]})['valid']
    for url in ['https://SCI-HUB.example/p?utm_source=x', 'ftp://example.org/a', 'https://user:password@example.org/a']:
        resource = {'url': url, 'title': 'bad', 'license_or_access_note': 'link'}
        assert not validateSources({'phases': [{'resources': [resource]}]})['valid']


def test_search_resources_applies_hard_language_filter_at_tool_boundary():
    result = searchResources("diffusion", languagePreference="zh-only")

    assert result["resources"]
    assert all(resource["language"] == "zh-CN" for resource in result["resources"])


def test_validate_sources_rejects_piracy_bypass_and_download_instructions():
    plan = {
        "phases": [
            {
                "resources": [
                    {
                        "title": "pirate",
                        "url": "https://sci-hub.example/paper",
                        "license_or_access_note": "mirror",
                    },
                    {
                        "title": "download video",
                        "url": "https://youtube.com/watch?v=abc",
                        "license_or_access_note": "download video with a helper tool",
                    },
                    {
                        "title": "bypass",
                        "url": "https://example.com/course",
                        "license_or_access_note": "bypass login and copy full text",
                    },
                ]
            }
        ]
    }

    result = validateSources(plan)

    assert result["valid"] is False
    assert any("Disallowed source" in issue for issue in result["issues"])
    assert any("download video" in issue for issue in result["issues"])
    assert any("bypass login" in issue for issue in result["issues"])
