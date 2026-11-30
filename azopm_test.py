# DEPRECATED
import os
import dotenv
from azure.core.credentials import AzureKeyCredential
from azure.ai.textanalytics import (
    TextAnalyticsClient,
    RecognizeEntitiesAction,
    RecognizeEntitiesResult,
    AnalyzeSentimentAction,
    AnalyzeSentimentResult,
    DocumentError,
)
dotenv.load_dotenv()
endpoint = os.environ["AZURE_LANG_SERVICE_ENDPOINT"]
key = os.environ["AZURE_LANG_SERVICE_KEY"]

client = TextAnalyticsClient(
    endpoint=endpoint,
    credential=AzureKeyCredential(key)
)

documents = [
    """"All that was left of Tetiana's flat after the Russian strike was one outer wall with a satellite dish still clinging to it.

A drone hit her apartment block in Dymer, near Kyiv, before dawn on Sunday, killing 11 of her neighbours.

Tetiana wasn't home. She spent the night in a nearby village, celebrating her 60th birthday.

"I have no flat any more. It's gone. What can I say?" she wondered the next day, as she stood among the anxious crowd gathered waiting for news of neighbours and relatives. "Yesterday was my birthday – so today it's like I've been born again."

The bodies of the victims, including a teenager, have now been pulled from the ruins.

A whole section of the five-storey block was destroyed, collapsing into a mound of rubble which rescuers climbed to search for survivors.

On Sunday evening, they managed to find a seven-year-old boy, Davyd, alive and able to direct them to where he was trapped.

He's now being cared for in hospital, as well as Valentyna, a 79-year-old woman who was rescued almost a full day after the deadly strike. Caught between concrete slabs, still in her bed, she too had managed to call the emergency teams towards her.

Two residents of the building are still officially missing, though most of the wreckage has now been cleared.

The Russian attack happened as Ukrainian naval drones sank a Russian warship, the Merkury, which had docked for refuelling in Libya. The Angara cargo ship, which Kyiv says is used for military logistics and is on US and Ukrainian sanctions lists, was also hit.

"We are responding to Russia's aggression," President Volodymyr Zelensky said, calling both vessels legitimate targets.

He said the block of flats in Dymer, a village in the Kyiv region, had been struck by a Russian Shahed drone, possibly one of the jet-powered drones that travel at extremely high speeds and have been launched at Ukraine in large numbers in recent days."""
]

def is_overlap(start1: int, len1: int, start2: int, len2: int) -> bool:
    """判斷兩段文字區間是否有交集"""
    end1, end2 = start1 + len1, start2 + len2
    return max(start1, start2) < min(end1, end2)

def overlap_length(start1: int, len1: int, start2: int, len2: int) -> int:
    """計算兩段文字區間重疊的字元數"""
    return max(0, min(start1 + len1, start2 + len2) - max(start1, start2))

# 1. 透過 begin_analyze_actions 同時派發 NER 與開啟 Opinion Mining 的情感分析
poller = client.begin_analyze_actions(
    documents=documents,
    actions=[
        RecognizeEntitiesAction(),
        AnalyzeSentimentAction(show_opinion_mining=True),
    ],
    language="en"  # 明確指定繁體中文以確保模型準確度
)

action_results = list(poller.result())

# 2. poller.result() 依文件分組；每份文件內才包含各 action 的結果
if not action_results:
    raise RuntimeError("Azure Text Analytics 沒有回傳文件結果。")

document_results = action_results[0]
ner_doc = next(
    (result for result in document_results if isinstance(result, RecognizeEntitiesResult)),
    None,
)
sentiment_doc = next(
    (result for result in document_results if isinstance(result, AnalyzeSentimentResult)),
    None,
)

if ner_doc is None or sentiment_doc is None:
    errors = [
        f"{result.error.code}: {result.error.message}"
        for result in document_results
        if isinstance(result, DocumentError)
    ]
    details = "; ".join(errors) or "缺少 NER 或情感分析的成功結果。"
    raise RuntimeError(f"Azure Text Analytics 動作未完整成功：{details}")

# 過濾出感興趣的實體類別（可依業務需求調整）
target_categories = {"Organization", "Product", "Location", "Person", "Event"}
entities = [
    ent for ent in ner_doc.entities
    if ent.category in target_categories
]

# 3. 只將 opinion target 對齊到有明確字元重疊的實體
entity_opinions = {}
for ent in entities:
    entity_key = (ent.text, ent.category)
    entity_opinions.setdefault(
        entity_key,
        {"name": ent.text, "category": ent.category, "opinions": []},
    )

unassigned_opinions = []

for sentence in sentiment_doc.sentences:
    for opinion in sentence.mined_opinions:
        target = opinion.target
        assessments_info = [
            {
                "assessment": a.text,
                "sentiment": a.sentiment,
                "is_negated": a.is_negated,
                "confidence": dict(a.confidence_scores)
            }
            for a in opinion.assessments
        ]

        # 多個實體重疊時，只採用重疊字數最多且指向唯一實體的結果。
        target_matches = [
            (ent, overlap_length(ent.offset, ent.length, target.offset, target.length))
            for ent in entities
            if is_overlap(ent.offset, ent.length, target.offset, target.length)
        ]
        max_overlap = max((match[1] for match in target_matches), default=0)
        matched_entity_keys = {
            (ent.text, ent.category)
            for ent, overlap in target_matches
            if overlap == max_overlap
        }

        opinion_info = {
            "aspect_target": target.text,
            "target_sentiment": target.sentiment,
            "assessments": assessments_info
        }
        if len(matched_entity_keys) == 1:
            entity_key = next(iter(matched_entity_keys))
            entity_opinions[entity_key]["opinions"].append(opinion_info)
        else:
            unassigned_opinions.append({
                "sentence": sentence.text,
                **opinion_info,
            })

# 4. 輸出結構化結果
import json
result = {
    "entities": list(entity_opinions.values()),
    "unassigned_opinions": unassigned_opinions,
}
print(json.dumps(result, ensure_ascii=False, indent=2))