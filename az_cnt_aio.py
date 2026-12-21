import asyncio
import os
import warnings

import azure.cognitiveservices.speech as speechsdk
import dotenv
from azure.ai.textanalytics import (
    AbstractiveSummaryAction,
    DocumentError,
    ExtractiveSummaryAction,
)
from azure.ai.textanalytics.aio import TextAnalyticsClient
from azure.ai.translation.text.aio import TextTranslationClient
from azure.core.credentials import AzureKeyCredential

from title_eval import _contains_chinese

dotenv.load_dotenv()


def language_client() -> TextAnalyticsClient:
    """Create an async Azure Text Analytics client from environment variables."""
    return TextAnalyticsClient(
        endpoint=os.environ["AZURE_LANG_SERVICE_ENDPOINT"],
        credential=AzureKeyCredential(os.environ["AZURE_LANG_SERVICE_KEY"]),
        connection_timeout=5,
        read_timeout=15,
        retry_total=0,
        polling_interval=2,
    )


def translation_client() -> TextTranslationClient:
    """Create an async Azure Text Translation client from environment variables."""
    return TextTranslationClient(
        endpoint=os.environ["AZURE_TRANS_ENDPOINT"],
        credential=AzureKeyCredential(os.environ["AZURE_TRANS_KEY"]),
        region="japaneast",
        connection_timeout=5,
        read_timeout=15,
        retry_total=0,
    )


async def completed_documents(poller):
    """Wait for an async Azure LRO poller and collect its paged document results."""
    try:
        await asyncio.wait_for(poller.wait(), timeout=30)
    except asyncio.TimeoutError as exc:
        raise TimeoutError("Azure analysis did not complete within 30 seconds") from exc
    if not poller.done():
        raise TimeoutError("Azure analysis did not complete within 30 seconds")
    pages = await poller.result()
    return [page async for page in pages]


async def ext_summery_generate(text: str, sentence_count: int):
    """Generate an extractive summary asynchronously."""
    async with language_client() as client:
        poller = await client.begin_analyze_actions(
            documents=[text],
            actions=[ExtractiveSummaryAction(max_sentence_count=sentence_count)],
            language="en",
        )
        document_results = await completed_documents(poller)
    return document_results[0]


async def abs_summery_generate(text: str, sentence_count: int):
    """Generate an abstractive summary asynchronously, falling back to extractive on InvalidDocument."""
    async with language_client() as client:
        poller = await client.begin_analyze_actions(
            documents=[text],
            actions=[AbstractiveSummaryAction(sentence_count=sentence_count)],
            language="en",
        )
        document_results = await completed_documents(poller)

    if not document_results or not document_results[0]:
        raise RuntimeError("Azure returned no abstractive summary result.")

    action_results = document_results[0]
    result = action_results[0]
    if isinstance(result, DocumentError):
        error = result.error
        if error.code == "InvalidDocument":
            fallback_results = await ext_summery_generate(
                text, sentence_count=sentence_count
            )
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


async def translate(text: str, lang: str) -> str:
    """Translate text into the target language asynchronously."""
    async with translation_client() as client:
        response = await client.translate(
            body=[text],
            to_language=[f"{lang}"],
        )
    return response[0].translations[0].text


async def translate_to_en(text: str) -> str:
    """Translate text to English asynchronously."""
    return await translate(text, "en")


def _tts_sync(text: str, output_path: str = "vocal_output/output.mp3"):
    is_chinese = _contains_chinese(text)
    key = os.environ["AZURE_VOCAL_KEY"]
    os.environ["AZURE_VOCAL_ENDPOINT"]
    region = "japanwest"

    speech_config = speechsdk.SpeechConfig(subscription=key, region=region)
    if is_chinese:
        speech_config.speech_synthesis_voice_name = "zh-TW-HsiaoChenNeural"
    else:
        speech_config.speech_synthesis_voice_name = "en-US-JaneNeural"

    speech_config.set_speech_synthesis_output_format(
        speechsdk.SpeechSynthesisOutputFormat.Audio24Khz160KBitRateMonoMp3
    )

    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    audio_config = speechsdk.AudioConfig(filename=output_path)
    synth = speechsdk.SpeechSynthesizer(
        speech_config=speech_config, audio_config=audio_config
    )
    result = synth.speak_text_async(text).get()

    if result.reason == speechsdk.ResultReason.SynthesizingAudioCompleted:
        print("Synth complete.")
        return True, None
    if result.reason == speechsdk.ResultReason.Canceled:
        cancellation = result.cancellation_details
        return False, f"Audio synth cancellation: {cancellation.reason}"
    return False, f"Unexpected speech synthesis result: {result.reason}"


async def tts(text: str):
    """Synthesize speech to an MP3 file without blocking the event loop."""
    return await asyncio.to_thread(_tts_sync, text)
