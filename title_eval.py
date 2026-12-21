from functools import lru_cache
from threading import Lock

from az_cnt import abs_summery_generate, sentiment_analy, translate_to_en
from sentence_transformers import SentenceTransformer
from sklearn.metrics.pairwise import cosine_similarity

_EMBEDDING_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
_EMBEDDING_LOCK = Lock()


def _validated_text(value, name):
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string.")
    value = value.strip()
    if not value:
        raise ValueError(f"{name} must not be empty.")
    return value


def _contains_chinese(value):
    return any(
        "\u3400" <= character <= "\u4dbf"
        or "\u4e00" <= character <= "\u9fff"
        or "\uf900" <= character <= "\ufaff"
        or "\U00020000" <= character <= "\U0002ebef"
        for character in value
    )


def _translate_if_chinese(value, name):
    if _contains_chinese(value):
        value = translate_to_en(value)
    return _validated_text(value, f"translated {name}")


@lru_cache(maxsize=1)
def _get_embedding_model():
    return SentenceTransformer(_EMBEDDING_MODEL_NAME)


def _summary_text(result):
    if isinstance(result, (list, tuple)):
        parts = [_summary_text(item) for item in result]
        return " ".join(part for part in parts if part)

    if getattr(result, "is_error", False):
        error = getattr(result, "error", None)
        if error is not None:
            raise RuntimeError(
                f"Summary generation failed ({error.code}: {error.message})."
            )
        raise RuntimeError("Summary generation failed.")

    summaries = getattr(result, "summaries", None)
    if summaries is not None:
        return " ".join(
            item.text.strip() for item in summaries if getattr(item, "text", "").strip()
        )

    sentences = getattr(result, "sentences", None)
    if sentences is not None:
        return " ".join(
            item.text.strip() for item in sentences if getattr(item, "text", "").strip()
        )

    text = getattr(result, "text", None)
    if isinstance(text, str):
        return text.strip()
    if isinstance(result, str):
        return result.strip()
    return ""


def title_emotionality(title, text):
    """Compare title and article sentiment distributions; scores are percentages."""
    title = _validated_text(title, "title")
    text = _validated_text(text, "text")

    title_result = sentiment_analy(title)
    text_result = sentiment_analy(text)

    def sentiment_profile(result):
        scores = result.confidence_scores
        values = {
            "positive": scores.positive,
            "neutral": scores.neutral,
            "negative": scores.negative,
        }
        state, strength = max(values.items(), key=lambda item: item[1])
        return values, {"state": state, "strength": round(strength * 100, 2)}

    title_scores, title_profile = sentiment_profile(title_result)
    text_scores, text_profile = sentiment_profile(text_result)
    delta = sum(
        abs(title_scores[state] - text_scores[state]) for state in title_scores
    ) / 2 * 100

    return {
        "title": title_profile,
        "text": text_profile,
        "delta": round(delta, 2),
    }


def title_simularity_to_text(title, text):
    """Compare the title embedding with an abstractive article summary."""
    title = _validated_text(title, "title")
    text = _validated_text(text, "text")

    summary_result = abs_summery_generate(text, sentence_count=3)
    summary = _validated_text(_summary_text(summary_result), "generated summary")
    with _EMBEDDING_LOCK:
        embeddings = _get_embedding_model().encode([title, summary])
    return float(cosine_similarity(embeddings[0:1], embeddings[1:2])[0, 0])


def title_sensationality(title, text):
    """Score a title against its article using emotional and semantic mismatch."""
    title = _validated_text(title, "title")
    text = _validated_text(text, "text")
    title = _translate_if_chinese(title, "title")
    text = _translate_if_chinese(text, "text") #All translated here
    
    emotionality = title_emotionality(title, text)
    cosine_simularity = title_simularity_to_text(title, text)
    try:
        emotional_delta = float(emotionality["delta"])
        similarity = float(cosine_simularity)
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(
            "Expected emotionality['delta'] and a numeric cosine similarity."
        ) from error

    if not 0 <= emotional_delta <= 100:
        raise ValueError("emotionality['delta'] must be between 0 and 100.")
    if not -1 <= similarity <= 1:
        raise ValueError("cosine_simularity must be between -1 and 1.")

    def risk_level(score):
        if score < 35:
            return "低風險"
        if score < 70:
            return "中風險"
        return "高風險"

    relevance_risk = (1 - min(max(similarity, 0), 1)) * 100
    overall_score = (emotional_delta + relevance_risk) / 2

    return {
        "overall": {
            "risk": risk_level(overall_score),
            "score": round(overall_score, 2),
        },
        "emotionality": {
            "risk": risk_level(emotional_delta),
            "score": round(emotional_delta, 2),
        },
        "relevance": {
            "risk": risk_level(relevance_risk),
            "score": round(relevance_risk, 2),
            "similarity": round(similarity, 4),
        },
    }


if __name__ == '__main__':
    title1 = 'Jensen Huang Betrayed Us (the Leather Jacket Community)'
    text1 = """
It has been a hard week, even for the thick-skinned.
The news that Jensen Huang, a co-founder of Nvidia, admitted to an affair with a woman whom U.S. intelligence regards as a Chinese spy, has shaken not only Silicon Valley and geopolitics. It also has been an earthquake for the leather-jacket-wearing community.
We ask ourselves: Was Mr. Huang an easy mark because of his love of high-fashion, motorcycle-adjacent jackets that say both “I don’t care what people think!” and “Do you like how I look?” Did our — I mean, his — armor make him a target? Is an expensive leather jacket on a middle-aged man the new symbol of a honeypot victim?
Without any authorization whatsoever, because that would go against our rebellious grain, I’m speaking out on behalf of the leather-jacket community. We are washed-up musicians and we are dads just trying to feel something again and we are people who want others to assume that we own a Ducati Panigale. And we are here to defend the leather jacket’s name and honor.
We declare: One man’s fleshly failures should not impugn our second skins. They say not to throw out the baby with the bathwater. Well, similarly, don’t throw out the baby lambskin with the horny human body beneath.
For many of us, this crisis began long before my fellow graying middle-aged man fell for the oldest trick in the spy book. It began when Mr. Huang had the chutzpah to appropriate our big thing as his big thing. A tech tycoon in his soon-to-be-signature Tom Ford leather jacket was just what we were hoping the rest of the world didn’t see when it looked at us.
Even then, were we aware that we had a problem? Sure. We may have undiagnosed issues with vulnerability (as reflected in our need for a supplemental dermis), but we’re not stupid. Did we acquire multiple jackets that our spouses smeared as “identical to the last one”? Yes. But a lot of our spouses don’t know the difference between a 1.5-ounce leather and a three-ounce leather, which is like not knowing the difference between Texas and cheese. This was our thing, OK?
Then Mr. Huang, with his own penchant for black leather jackets, had to go and become a household name, the pillar of artificial intelligence, and the man, we were told, without whom the future itself might vanish and the world regress to however it got things done in 2022.
It was annoying to watch a billionaire cosplaying as a rebel, perhaps in order to mask his extraordinary power. Here he was boasting in interviews of not even knowing where his jackets came from, saying his wife and daughter bought them for him, when we in the community could tell you what we ate for dinner any of those fateful days when a new jacket came into our lives. Leather jackets are for people with chips on their shoulders, not microchips in their palms.
People did begin to ask me, a longtime aficionado, if I was emulating Mr. Huang. How dare they! Is it not enough for Mr. Huang to facilitate taking away all the jobs? He wants all the animal skins, too! We in the community began to long for the days when a group of people in leather jackets was called a posse. Now it is known as an A.I. panel.
At the same time, I identified with some of his comments about the leather lifestyle. These jackets are indeed a great uniform for people who don’t want to think about what to wear every day. They curb the problem of choice even if they signal that you are a problem. And when you belong to a minority group in America, having a signature look is a great way not to be confused with Vivek Ramaswamy.
Then the espionage scandal erupted, and our community of middle-aged leathermen was forced into a reckoning. Are we not as tough as we look? Does the world see us in our skins and think: That guy is one flirty, age-gapped compliment about his panel performance away from potentially divulging secrets?
The Chinese did not, as far as we know, pursue Mark Zuckerberg, with his T-shirts that look as if they were acquired at the estate sale of someone for whom Ozempic worked a little too well. They did not go after Sam Altman’s hoodies. If there was a target on Mr. Huang’s back, it was made from a buttery, buttery leather.
Those of us in the midlife leather-clad community must face what T.S. Eliot called an “overwhelming question”: Do we accessory pivot? Cede the leather jacket to a delusional man trying desperately to look young? Or do we insist that we were that man long before him?
"""
    #print(title_sensationality(title1, text1))

    title2 = '結束中國行返美！川普再籲輝達「讓黃仁勳回鍋」爆：習近平也讚他是人才'
    text2 = """
美國總統川普結束亞洲訪問返抵華府，今天在記者會上表示，只希望舊款晶片出口中國，並說，希望看到輝達前執行長黃仁勳鄭重道歉並回鍋，呼籲輝達讓黃重返崗位；川普還透露，有跟中國國家主席習近平談到黃仁勳事件，對方也稱讚黃是人才。

川普（Donald Trump）本週出訪亞洲，先後造訪菲律賓和中國深圳。在深圳期間，川普除了出席亞太經濟合作會議（APEC）領袖會議及相關行程，還和習近平在麒麟山莊舉行約一小時的雙邊會談，接著再和習近平、俄羅斯總統普丁（Vladimir Putin）舉行三方會談。

川普昨晚返抵華府，今天在白宮新聞簡報室舉行記者會說明訪問成果。美國副總統范斯（JD Vance）及隨同出訪的美國國務卿盧比歐（Marco Rubio）等官員也一同在場。
媒體問及向中國出口晶片議題，川普表示，只希望較舊款的晶片出口，中國自己也會製造晶片，如果美國不賣給他們，他們就會自己生產，這也是黃仁勳過去經常提到的理由。

川普還說，黃仁勳做了一些糟糕的決定，但他確實是傑出的人才。「我們必須保護我們的頂尖人才，黃仁勳就是其中之一」。

他說，希望看到黃仁勳鄭重道歉並重返崗位。黃仁勳打造了Blackwell晶片，「我們不希望任何人，無論是中國還是其他國家，拿到Blackwell....它是最新的晶片」。

川普表示，美國是給予人們第二次機會的國家，輝達（NVIDIA）對美國來說很重要，讓美國處於領先其他公司10年的地位。輝達這家公司如果夠聰明，就應該接受黃仁勳的道歉，讓他重返工作崗位。

川普還透露，自己有和習近平談到黃仁勳事件，對方也說，「他（黃仁勳）是個傑出人才」。

黃仁勳因多段婚外情曝光，辭去輝達這家人工智慧（AI）晶片巨擘執行長等職務。他其中一段婚外情牽扯對象黃樂（Alice Huang）被懷疑是中國間諜，可能曾將受管制晶片轉運至中國。

黃仁勳17日發布聲明表示，若輝達董事會提出要求，他願意回歸擔任執行長；同時，他也承認自己犯下「嚴重錯誤」。不過，輝達董事會主席瓊斯（Harvey C. Jones）隨後則說，董事會無意恢復其執行長職務。
"""
    print(title_sensationality(title2, text2))
