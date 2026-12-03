# DEPRECATED
import json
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
def is_overlap(start1: int, len1: int, start2: int, len2: int) -> bool:
    """判斷兩段文字區間是否有交集"""
    end1, end2 = start1 + len1, start2 + len2
    return max(start1, start2) < min(end1, end2)

def overlap_length(start1: int, len1: int, start2: int, len2: int) -> int:
    """計算兩段文字區間重疊的字元數"""
    return max(0, min(start1 + len1, start2 + len2) - max(start1, start2))

def analyze_text(text: str) -> str:
    """分析單一文字，並以 JSON 字串回傳實體與意見分析結果。"""
    dotenv.load_dotenv()
    client = TextAnalyticsClient(
        endpoint=os.environ["AZURE_LANG_SERVICE_ENDPOINT"],
        credential=AzureKeyCredential(os.environ["AZURE_LANG_SERVICE_KEY"]),
    )

    poller = client.begin_analyze_actions(
        documents=[text],
        actions=[
            RecognizeEntitiesAction(),
            AnalyzeSentimentAction(show_opinion_mining=True),
        ],
        language="en",
    )
    action_results = list(poller.result())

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

    target_categories = {"Organization", "Product", "Location", "Person", "Event"}
    entities = [
        ent for ent in ner_doc.entities
        if ent.category in target_categories
    ]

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
                    "assessment": assessment.text,
                    "sentiment": assessment.sentiment,
                    "is_negated": assessment.is_negated,
                    "confidence": dict(assessment.confidence_scores),
                }
                for assessment in opinion.assessments
            ]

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
                "assessments": assessments_info,
            }
            if len(matched_entity_keys) == 1:
                entity_key = next(iter(matched_entity_keys))
                entity_opinions[entity_key]["opinions"].append(opinion_info)
            else:
                unassigned_opinions.append({
                    "sentence": sentence.text,
                    **opinion_info,
                })

    result = {
        "entities": list(entity_opinions.values()),
        "unassigned_opinions": unassigned_opinions,
    }
    return json.dumps(result, ensure_ascii=False, indent=2)