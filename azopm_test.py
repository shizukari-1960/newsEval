import json
from azure.ai.textanalytics import (
    RecognizeEntitiesAction,
    RecognizeEntitiesResult,
    AnalyzeSentimentAction,
    AnalyzeSentimentResult,
    DocumentError,
)
from az_cnt import completed_documents, language_client


def is_overlap(start1: int, len1: int, start2: int, len2: int) -> bool:
    """判斷兩段文字區間是否有交集"""
    end1, end2 = start1 + len1, start2 + len2
    return max(start1, start2) < min(end1, end2)

def overlap_length(start1: int, len1: int, start2: int, len2: int) -> int:
    """計算兩段文字區間重疊的字元數"""
    return max(0, min(start1 + len1, start2 + len2) - max(start1, start2))

def analyze_text(text: str) -> str:
    """分析單一文字，並以 JSON 字串回傳實體與意見分析結果。"""
    poller = language_client().begin_analyze_actions(
        documents=[text],
        actions=[
            RecognizeEntitiesAction(),
            AnalyzeSentimentAction(show_opinion_mining=True),
        ],
        language="zh-Hant",
    )
    action_results = completed_documents(poller)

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

if __name__ == '__main__':
    print(analyze_text("""
日本流感疫情擴大！學校陸續停課 多地拉警報
日本流感疫情持續升溫，本季比往年提早進入流行期，札幌市更從9月就開始出現疫情，發布流感注意報的速度是當地開始調查以來第二快，更有多個地區達到警報等級，學校陸續停課。由於小兒科假日輪值診所就診人數增加，札幌市決定自11月15日起，臨時設置兒童得來速發燒門診，這也是歷年來最早在這個時期設置。

北海道疫情擴大 多地達警報等級
據《FNN》報導，北海道目前疫情持續擴大，名寄市、江別市等9個保健所轄區已達警報等級，札幌市等14個轄區則達到注意報等級。札幌市內一家診所11日上午一開始看診，就陸續有患者前來，一名母親表示，家中孩子6日感染流感，幼稚園同班約有8人也出現感染情況，懷疑是在幼稚園受到傳染。
診所也有一對因發燒及喉嚨痛前來就醫的兄弟，哥哥表示自己從前一天開始發燒，父親則說，孩子突然出現高燒，因此懷疑感染流感。經檢查後，弟弟驗出A型流感陽性反應，哥哥雖然目前沒有驗出陽性，但由於兩人同住，且弟弟較早出現發燒症狀，醫師建議兄弟兩人都接受治療。

流感疫情恐再攀升
至於疫情是否已經達到高峰，診所院長多米淳表示，目前還不能確定已經來到高峰，後續可能進一步攀升，也可能逐漸趨緩，目前流行的主要是A型流感，預計到了年末年初，可能開始流行B型流感。
"""))
