import dotenv
import os
import warnings
from functools import lru_cache
from azure.ai.textanalytics import (
    TextAnalyticsClient,
    AnalyzeSentimentAction,
    ExtractiveSummaryAction,
    AbstractiveSummaryAction,
    DocumentError,
)
from azure.ai.translation.text import TextTranslationClient
from azure.core.credentials import AzureKeyCredential
from pprint import pprint

dotenv.load_dotenv()


@lru_cache(maxsize=1)
def language_client():
    return TextAnalyticsClient(
        endpoint=os.environ["AZURE_LANG_SERVICE_ENDPOINT"],
        credential=AzureKeyCredential(os.environ["AZURE_LANG_SERVICE_KEY"]),
        connection_timeout=5, read_timeout=15, retry_total=0, polling_interval=2,
    )


@lru_cache(maxsize=1)
def translation_client():
    return TextTranslationClient(
        endpoint=os.environ["AZURE_TRANS_ENDPOINT"],
        credential=AzureKeyCredential(os.environ["AZURE_TRANS_KEY"]),
        region="japaneast", connection_timeout=5, read_timeout=15, retry_total=0,
    )




def completed_documents(poller):
    poller.wait(timeout=30)
    if not poller.done():
        raise TimeoutError("Azure analysis did not complete within 30 seconds")
    return list(poller.result())

def sentiment_analy(text, opnion_mining=False):
    if len(text) > 5120:
        poller = language_client().begin_analyze_actions(
            documents=[text],
            actions=[AnalyzeSentimentAction(show_opinion_mining=opnion_mining)],
            language="en",
        )
        document_results = completed_documents(poller)
        if not document_results or not document_results[0]:
            raise RuntimeError("Azure returned no sentiment analysis result.")
        result = document_results[0][0]
    else:
        response = language_client().analyze_sentiment(
            documents=[text],
            show_opinion_mining=opnion_mining,
            language="en",
        )
        result = response[0]

    if isinstance(result, DocumentError):
        raise RuntimeError(
            f"Sentiment analysis failed ({result.error.code}: {result.error.message})."
        )
    return result


def ext_summery_generate(text:str, sentence_count:int):
    response = language_client().begin_analyze_actions(
        documents=[text],
        actions=[
            ExtractiveSummaryAction(max_sentence_count=sentence_count)
        ],
        language="en"
    )
    return completed_documents(response)[0]


def abs_summery_generate(text:str, sentence_count:int):
    response = language_client().begin_analyze_actions(
        documents=[text],
        actions=[
            AbstractiveSummaryAction(sentence_count=sentence_count)
        ],
        language="en",
    )
    document_results = completed_documents(response)
    if not document_results or not document_results[0]:
        raise RuntimeError("Azure returned no abstractive summary result.")

    action_results = document_results[0]
    result = action_results[0]
    if isinstance(result, DocumentError):
        error = result.error
        if error.code == "InvalidDocument":
            fallback_results = ext_summery_generate(text, sentence_count=sentence_count)
            fallback_error = next(
                (item for item in fallback_results if isinstance(item, DocumentError)),
                None,
            )
            if fallback_error is not None:
                raise RuntimeError(
                    f"Abstractive summary failed ({error.code}: {error.message}); "
                    f"extractive fallback failed ({fallback_error.error.code}: "
                    f"{fallback_error.error.message})."
                )
            warnings.warn(
                "Azure could not generate an abstractive summary; returning an "
                "extractive summary instead.",
                RuntimeWarning,
                stacklevel=2,
            )
            return fallback_results
        raise RuntimeError(
            f"Abstractive summary failed ({error.code}: {error.message})."
        )
    return action_results

def translate_to_en(text):
    response = translation_client().translate(
        body=[text],
        to_language=['en']
    )
    return response[0].translations[0].text

def translate(text, lang):
    response = translation_client().translate(
        body=[text],
        to_language=[f'{lang}']
    )
    return response[0].translations[0].text

def tts(text):
    import azure.cognitiveservices.speech as speechsdk
    from title_eval import _contains_chinese
    is_chinese = _contains_chinese(text)

    key = os.environ["AZURE_VOCAL_KEY"]
    endpoint = os.environ["AZURE_VOCAL_ENDPOINT"]
    region = 'japanwest'

    speech_config = speechsdk.SpeechConfig(subscription=key, region=region)
    if is_chinese:
        speech_config.speech_synthesis_voice_name = "zh-TW-HsiaoChenNeural"
    else:
        speech_config.speech_synthesis_voice_name = "en-US-JaneNeural"

    speech_config.set_speech_synthesis_output_format(speechsdk.SpeechSynthesisOutputFormat.Audio24Khz160KBitRateMonoMp3)

    audio_config = speechsdk.AudioConfig(filename='vocal_output/output.mp3')
    synth = speechsdk.SpeechSynthesizer(speech_config=speech_config, audio_config=audio_config)

    result = synth.speak_text_async(text).get()

    if result.reason == speechsdk.ResultReason.SynthesizingAudioCompleted:
        print("Synth complete.")
        return True, None
    elif result.reason == speechsdk.ResultReason.Canceled:
        cancellation = result.cancellation_details
        return False, f"Audio synth cancellation: {cancellation.reason}"
        


if __name__ == "__main__":
    text = """"All that was left of Tetiana's flat after the Russian strike was one outer wall with a satellite dish still clinging to it.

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
    text2 = '今天還回來吃飯嗎'
    print(tts(text2))
    
