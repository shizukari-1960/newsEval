"""Stable, topic-specific comparison sides shared by Azure and the LLM."""

TOPIC_SIDES = {
    "APEC2026": (
        {"id": "us", "name": "美方",
         "aliases": ("美國", "美國政府", "白宮", "美國總統川普", "川普", "特朗普", "Donald Trump", "United States")},
        {"id": "china", "name": "中方",
         "aliases": ("中國", "中國政府", "中國大陸", "大陸", "北京當局", "習近平", "王毅", "China")},
    ),
    "台北市長辯論會": (
        {"id": "shen", "name": "沈伯洋", "aliases": ("沈伯洋陣營",)},
        {"id": "chiang", "name": "蔣萬安", "aliases": ("蔣萬安陣營",)},
    ),
    "新北市長辯論會": (
        {"id": "su", "name": "蘇巧慧", "aliases": ("蘇巧慧陣營",)},
        {"id": "lee", "name": "李四川", "aliases": ("李四川陣營",)},
    ),
    "非核家園公投": (
        {"id": "support", "name": "支持廢除非核家園政策",
         "aliases": ("正方", "公投正方", "支持廢除非核家園")},
        {"id": "oppose", "name": "反對廢除非核家園政策",
         "aliases": ("反方", "公投反方", "反對廢除非核家園")},
    ),
    "普發二萬元": (
        {"id": "support", "name": "支持本次普發二萬元案",
         "aliases": ("支持普發二萬元案", "支持普發2萬元案", "國民黨立法院黨團", "國民黨團")},
        {"id": "oppose", "name": "反對本次普發二萬元案",
         "aliases": ("反對普發二萬元案", "反對普發2萬元案")},
    ),
}

TOPIC_FRAME_NOTES = {
    "APEC2026": "圖中比較美方與中方。俄方、台灣與烏克蘭等其他對象，依辨識結果列在逐篇 Azure 分析的「其他實體」。",
}
