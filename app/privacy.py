"""Local redaction for text sent across an external model boundary."""

import asyncio
import re
import threading
from functools import lru_cache

from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.nlp_engine import NlpEngineProvider
from presidio_analyzer.predefined_recognizers import InAadhaarRecognizer, InPanRecognizer
from presidio_anonymizer import AnonymizerEngine
from spacy.util import is_package

MODEL = "en_core_web_sm"
IDENTIFIERS = [
    "PERSON", "PHONE_NUMBER", "CREDIT_CARD",
    "IP_ADDRESS", "IBAN_CODE", "US_SSN", "US_PASSPORT", "IN_AADHAAR", "IN_PAN",
]

# Credential formats are independent of name and account-number recognition.
SECRET = re.compile(
    r"(?i)\b(?:bearer\s+)[a-z0-9._~+/-]{8,}={0,2}"
    r"|\b(?:password|api[ _-]?key|access[ _-]?token)\s*[:=]\s*[^\s,;]{4,}"
    r"|\bsk-[a-z0-9_-]{16,}"
)
# Recognize private-domain addresses without fetching public suffix data at runtime.
EMAIL = re.compile(r"(?<![\w.%+'-])[\w.%+'-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63})*")
_lock = threading.Lock()


class PrivacyUnavailable(RuntimeError):
    pass


@lru_cache(maxsize=1)
def analyzer():
    # Presidio can download a missing model. This service ships it in the image.
    if not is_package(MODEL):
        raise RuntimeError("The bundled privacy model is required")
    provider = NlpEngineProvider(nlp_configuration={
        "nlp_engine_name": "spacy",
        "models": [{"lang_code": "en", "model_name": MODEL}],
    })
    engine = AnalyzerEngine(nlp_engine=provider.create_engine(), supported_languages=["en"])
    for recognizer in (InAadhaarRecognizer(), InPanRecognizer()):
        if recognizer.name not in {item.name for item in engine.registry.recognizers}:
            engine.registry.add_recognizer(recognizer)
    return engine


def _scrub_batch(values: list[str]) -> list[str]:
    with _lock:
        engine = analyzer()
        anonymizer = AnonymizerEngine()
        output = []
        for value in values:
            value = SECRET.sub("<SECRET>", value)
            value = EMAIL.sub("<EMAIL_ADDRESS>", value)
            findings = engine.analyze(text=value, language="en", entities=IDENTIFIERS)
            output.append(anonymizer.anonymize(text=value, analyzer_results=findings).text)
        return output


async def scrub_batch(values: list[str]) -> list[str]:
    try:
        return await asyncio.to_thread(_scrub_batch, values)
    except Exception:
        raise PrivacyUnavailable("Privacy screening unavailable") from None
