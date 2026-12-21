# trial run, deprecated
from openai import OpenAI
import dotenv
import json
import os
from pprint import pprint

dotenv.load_dotenv()
openai_key = os.environ.get("OPENAI_KEY")
client = OpenAI(api_key=openai_key) if openai_key else None


# Input
# 要回傳的實體種類(如: Person、Organization...) target_category:[Person, Organization]
# 待分析的正文 text:"(text...)"

def analyze_named_entities_and_opinions(
	target_category: list[str],
	text: str,
) -> dict:
	"""Extract requested entity types and entity-level opinion assessments."""
	if not isinstance(text, str) or not text.strip():
		raise ValueError("text must be a non-empty string")

	if not isinstance(target_category, list) or not target_category or any(
		not isinstance(category, str) or not category.strip()
		for category in target_category
	):
		raise ValueError("target_category must contain non-empty category names")

	if client is None:
		raise RuntimeError("OPENAI_KEY is not configured")

	categories = list(dict.fromkeys(category.strip() for category in target_category))
	assessment_schema = {
		"type": "object",
		"properties": {
			"assessment": {"type": "string"},
			"sentiment_score": {
				"type": "number",
				"minimum": -1,
				"maximum": 1,
			},
			"evidence_sentence": {"type": "string"},
			"is_explicit_opinion": {"type": "boolean"},
		},
		"required": [
			"assessment",
			"sentiment_score",
			"evidence_sentence",
			"is_explicit_opinion",
		],
		"additionalProperties": False,
	}
	entity_schema = {
		"type": "object",
		"properties": {
			"name": {"type": "string"},
			"category": {"type": "string", "enum": categories},
			"assessments": {
				"type": "array",
				"items": assessment_schema,
				"minItems": 1,
			},
			"overall_sentiment_score": {
				"type": "number",
				"minimum": -1,
				"maximum": 1,
			},
		},
		"required": [
			"name",
			"category",
			"assessments",
			"overall_sentiment_score",
		],
		"additionalProperties": False,
	}
	output_schema = {
		"type": "object",
		"properties": {
			"entities": {
				"type": "array",
				"items": entity_schema,
			},
		},
		"required": ["entities"],
		"additionalProperties": False,
	}

	response = client.responses.create(
		model="gpt-6-luna",
		input=[
			{
				"role": "system",
				"content": (
					"Extract named entities only for the requested categories. "
					"For each entity, identify every assessment expressed about it, "
					"score sentiment from -1 (most negative) to 1 (most positive), "
					"and quote the complete supporting sentence verbatim from the "
					"source text. Do not infer an opinion from a factual mention. "
					"If the text contains no explicit opinion about an entity, "
					"include exactly one neutral assessment: describe it as "
					"'Neutral context.', use score 0, "
					"set is_explicit_opinion to false, and cite a sentence that "
					"mentions the entity. For explicit assessments, set "
					"is_explicit_opinion to true. The overall score must represent "
					"the combined sentiment of all assessments for that entity; "
					"use 0 when there is no explicit opinion. Return only the "
					"requested JSON structure."
				),
			},
			{
				"role": "user",
				"content": json.dumps(
					{"target_category": categories, "text": text},
					ensure_ascii=False,
				),
			},
		],
		text={
			"format": {
				"type": "json_schema",
				"name": "entity_opinion_analysis",
				"strict": True,
				"schema": output_schema,
			},
		},
	)

	if response.status != "completed":
		raise RuntimeError(f"OpenAI response was not completed: {response.status}")

	refusal = next(
		(
			content.refusal
			for item in response.output
			if item.type == "message"
			for content in item.content
			if content.type == "refusal"
		),
		None,
	)
	if refusal:
		raise RuntimeError(f"OpenAI refused the request: {refusal}")

	if not response.output_text:
		raise RuntimeError("OpenAI returned no structured output")

	result = json.loads(response.output_text)
	for entity in result["entities"]:
		for assessment in entity["assessments"]:
			if (
				not assessment["evidence_sentence"]
				or assessment["evidence_sentence"] not in text
			):
				raise RuntimeError(
					"An assessment evidence sentence was not found verbatim in text"
				)

	return result

if __name__ == '__main__':
	text = """
馬英九基金會16日表示，前執行長蕭旭岑及前員工王光慈均已於2月底完成離職交接手續。未來兩人的個人言論及行為，均不能代表馬英九基金會及前總統馬英九的立場。引發諸多討論，陳君瑋律師分析，這是跟鄭麗文搶兩岸交流神主牌地位，這個是明眼人都看得出來。
陳君瑋律師提到，馬英九為何切割蕭旭岑？馬英九有可能跳出來選黨主席？

他寫下：

一、跟鄭麗文搶兩岸交流神主牌地位，這個是明眼人都看得出來。

二、另外在黨內，鄭麗文已經幾近於「令不出黨中央」，本土派不服鄭麗文太親中，親中派不爽鄭麗文不願意分資源。基層議員候選人不爽鄭麗文完全不管黨務，不理議員的死活，只管個人的「鄭習會」。連最近徐巧芯與蕭敬嚴的鬥爭，鄭麗文也無力擺平。

三、在鄭麗文如此弱勢之下，各種邪魔當然就出現了，不要說鄭習會在2026之前成功機率低。現在習近平滿腦子只有「中國兩會」以及「川習會」。特別在川普直接嗆聲中共不管荷姆茲海峽的議題發燒後，習近平再有時間，也不可能排給鄭麗文。如果鄭習會近期內無望，「馬習會」能否讓人眼睛一亮？這是馬英九的算盤。

四、2026如果國民黨選的不好，鄭麗文面臨逼宮，這時候馬英九跳出來選黨主席，或者推代理人，恐怕這都在馬英九佈局之中。
"""
	pprint(analyze_named_entities_and_opinions(['Political_Entities'], text))