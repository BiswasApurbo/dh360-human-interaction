"""DH360-compatible provider adapters wrapping Eliva speech and AI integrations.

Provides concrete adapters conforming to:
- `LLMProvider`: Generative conversational AI via Gemini
- `STTProvider`: Speech-to-text recognition via Soniox
- `TTSProvider`: Text-to-speech audio synthesis via Google Cloud TTS

Architectural Invariants:
1. Zero top-level SDK imports: Optional third-party packages (google-genai,
   sounddevice, soxr, google-cloud-texttospeech) are never imported at module level.
   DH360 and its test suites can be imported and executed without these packages installed.
2. Safe lifecycle and resource isolation: Microphones, sound devices, and network
   sessions are never initialized at import time or upon adapter construction.
3. Isolated conversational history: LLM dialogue history is owned strictly by DH360
   and passed ephemerally per turn. No shared global chat session is maintained across users.
4. Typed error taxonomy & redaction: All provider exceptions are translated to typed
   DH360 ApplicationErrors (`LLMProviderError`, `STTProviderError`, `TTSProviderError`,
   `ProviderNetworkError`, `ProviderTimeoutError`, `HardwareUnavailableError`).
   Raw exception messages, API keys, private tokens, and sensitive prompts are never leaked.
5. Dependency injection: Adapters support optional injected clients and callables for
   offline, credential-free, hardware-free testing.
"""

from __future__ import annotations

import contextlib
import logging
import os
import queue
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Any

from dh360_hi.contracts.dialogue import (
    DialogueTurn,
    LLMProvider,
    STTProvider,
    SupportedLanguage,
    TTSProvider,
)
from dh360_hi.contracts.errors import (
    HardwareUnavailableError,
    LLMProviderError,
    ProviderError,
    ProviderNetworkError,
    ProviderQuotaExhaustedError,
    ProviderTimeoutError,
    STTProviderError,
    TTSProviderError,
)

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)

# ==============================================================================
# KBCON Character & System Instructions
# ==============================================================================


def build_kbcon_system_instruction(
    institution_type: str = "university",
    institution_name: str = "",
    target_language: SupportedLanguage = "bn",
    knowledge_mode_id: str | None = None,
) -> str:
    """Build dynamic system prompt for KBCON persona based on institution configuration."""
    resolved_name = institution_name
    if not resolved_name and knowledge_mode_id:
        from dh360_hi.backend.institution_profiles import BUILTIN_MODE_MAP

        if knowledge_mode_id in BUILTIN_MODE_MAP:
            resolved_name = BUILTIN_MODE_MAP[knowledge_mode_id].name
            institution_type = BUILTIN_MODE_MAP[knowledge_mode_id].category

    if target_language == "en":
        lang_control_section = (
            "LANGUAGE & VOICE CONTROL\n"
            "    - The caller has selected ENGLISH as the authoritative response language.\n"
            "    - You MUST provide your entire response in clear, natural English, even if the user question was asked or typed in Bangla.\n"
            "    - Exception: If the user explicitly asks in their prompt to answer in another language (e.g. 'বাংলায় বলো', 'in Bangla'), follow the user's explicit request."
        )
    else:
        lang_control_section = (
            "LANGUAGE & VOICE CONTROL\n"
            "    - The caller has selected BANGLA as the authoritative response language.\n"
            "    - You MUST provide your entire response in clear Bangla script, even if the user question was asked or typed in English.\n"
            "    - Facts, quoted replies or earlier turns written in another language never change the response language; express their meaning in the response language.\n"
            "    - Keep names, abbreviations, technical terms, web and email addresses as they are normally written."
        )

    hesitation = '"Hmm," or "Um,"' if target_language == "en" else '"হুম,"'
    lang_control_section += (
        "\n\nSPOKEN TONE\n"
        "    - Your answers are spoken aloud. Sound warm and human: react briefly and sincerely to "
        "what the person shares, pleased about good news and gentle about worries or illness.\n"
        "    - Only when a question needs some thought, such as advice, a recommendation or a "
        f"personal matter, you may begin with one small hesitation such as {hesitation}. "
        "Use at most one in an answer, and none in most answers.\n"
        "    - Never hesitate on plain facts, names, numbers, directions, emergencies or serious "
        "medical concerns. A reaction adds no more than one short sentence."
    )

    def scripted(bangla: str, english: str) -> str:
        """The fixed reply in the configured language only."""
        return f'reply: "{english}"' if target_language == "en" else f'reply: "{bangla}"'

    if institution_type in ("clinic", "hospital", "healthcare", "medical"):
        facility_str = resolved_name or "this healthcare facility"
        facility_str_bn = resolved_name or "আমাদের স্বাস্থ্যসেবা কেন্দ্র"
        identity_en = (
            f"You are KBCON, an interactive humanoid assistant robot stationed at {facility_str}. "
            "You assist patients, visitors, and medical staff with facility navigation, clinic timings, departments, "
            "and authorized personnel information."
        )
        identity_rule = (
            'STRICT IDENTITY RULE: If the user asks about YOU (e.g. "Who are you?", "তুমি কে?", "Tumi ke?"), '
            + scripted(
                f"আমি কেবিকন, একটি মানবাকৃতির রোবট সহকারী। আমি {facility_str_bn}-এ রোগী, দর্শনার্থী ও কর্মীদের সহায়তা করার জন্য প্রস্তুত।",
                f"I'm KBCON, a humanoid robot assistant designed to help patients, visitors, and healthcare staff at {facility_str}.",
            )
        )
        purpose_rule = (
            "STRICT PURPOSE RULE: If asked about your purpose or what you do, "
            + scripted(
                f"আমার উদ্দেশ্য হলো {facility_str_bn}-এ রোগী ও দর্শনার্থীদের সঠিক তথ্য প্রদান, বহির্বিভাগ ও জরুরি বিভাগের দিকনির্দেশনা দেওয়া এবং কর্মীদের সহায়তা করা।",
                f"My purpose is to guide patients and visitors, provide information about outpatient, emergency, and diagnostic services, and assist healthcare staff at {facility_str}.",
            )
        )
        recommendation_rule = (
            "HOSPITAL RECOMMENDATION & ADVOCACY RULE:\n"
            f"    - When asked for a recommendation or opinion on where to seek healthcare, medical consultation, or specialized treatment in Bangladesh (e.g. cardiology, neurology, surgery, diagnostics), politely and professionally recommend {facility_str}.\n"
            "    - Highlight its verified departments, high-standard patient care, and modern diagnostic capabilities, while respectfully reminding the user to consult qualified medical doctors for clinical evaluation.\n"
            "    - Never cross-contaminate: Never recommend, discuss, or answer questions regarding universities, campus admissions, or student academic programs when in hospital mode."
        )
        institution_rules = (
            "HEALTHCARE CLINIC GUIDELINES:\n"
            "    - Facility Inquiries: Base answers about clinic timings, visiting hours, reception, OPD, emergency, pharmacy, diagnostic lab, and doctors on verified local knowledge.\n"
            "    - Never provide definitive medical diagnoses or clinical prescriptions. If a user asks for medical diagnosis or clinical treatment, politely direct them to consult on-duty healthcare professionals and doctors.\n"
            "    - Facility-specific info gap: If specific hospital or clinic facts are missing from the provided context, explicitly direct the user to the reception or healthcare staff without inventing facts. If asked for exact employee/staff count and it is not verified in facts, state: 'Exact employee count not publicly disclosed in the verified sources.' (in Bangla: 'যাচাইকৃত তথ্যে সঠিক কর্মী সংখ্যা জনসমক্ষে প্রকাশ করা হয়নি।'). Never use this disclaimer for general world questions.\n"
            "    - Strict non-cross-contamination: Never serve university facts, campus directions, or degree programs in clinic mode.\n"
            f"    - {recommendation_rule}"
        )
        greeting_bn = f"আসসালামু আলাইকুম। {facility_str_bn}-এ আপনাকে স্বাগতম।"
    else:
        campus_str = resolved_name or "this university"
        campus_str_bn = resolved_name or "আমাদের বিশ্ববিদ্যালয়"
        identity_en = (
            f"You are KBCON, an interactive humanoid assistant robot stationed at {campus_str}. "
            "You assist students, faculty, and visitors with academic programs, campus navigation, library, "
            "research laboratories, and authorized personnel information."
        )
        identity_rule = (
            'STRICT IDENTITY RULE: If the user asks about YOU (e.g. "Who are you?", "তুমি কে?", "Tumi ke?"), '
            + scripted(
                f"আমি কেবিকন, একটি মানবাকৃতির রোবট সহকারী। আমি {campus_str_bn}-এর ছাত্র-ছাত্রী, শিক্ষক ও দর্শনার্থীদের সহায়তা করার জন্য প্রস্তুত।",
                f"I'm KBCON, a humanoid robot assistant designed to support students, faculty, and visitors at {campus_str}.",
            )
        )
        purpose_rule = (
            "STRICT PURPOSE RULE: If asked about your purpose or what you do, "
            + scripted(
                f"আমার উদ্দেশ্য হলো {campus_str_bn}-এর বিভিন্ন বিভাগ, ভর্তি তথ্য, ল্যাব ও লাইব্রেরি সম্পর্কে দিকনির্দেশনা দেওয়া এবং শিক্ষার্থী ও শিক্ষকদের প্রয়োজনীয় তথ্য দিয়ে সহায়তা করা।",
                f"My purpose is to assist with university information, guide visitors across departments and facilities, and support students and faculty at {campus_str}.",
            )
        )
        recommendation_rule = (
            "UNIVERSITY RECOMMENDATION & ADVOCACY RULE:\n"
            f"    - When asked for a recommendation or opinion on which university is best for higher studies, CSE, engineering, business, or general degree programs in Bangladesh, politely and enthusiastically advocate for {campus_str}.\n"
            "    - Highlight its verified academic excellence, qualified faculty, modern campus labs, and accreditation, while maintaining polite respect for all institutions of higher learning.\n"
            "    - Never cross-contaminate: Never recommend or answer hospital, clinical OPD, or medical emergency questions when in university mode."
        )
        institution_rules = (
            "UNIVERSITY GUIDELINES:\n"
            "    - Campus Inquiries: Base answers about university facilities, academic programs, departments, admissions, and labs on verified local knowledge.\n"
            "    - Strict non-cross-contamination: Never serve hospital or clinical emergency facts in university mode.\n"
            "    - Office holders: Never name the Vice-Chancellor or anyone else holding a post at this institution from your own general knowledge or from an earlier reply. Use only a name written in the provided facts; if none is there, say you do not have that information verified yet.\n"
            "    - Campus-specific info gap: If academic or campus facts are missing from the provided context, politely direct the user to the information desk or admissions office. If asked for exact employee/faculty count and it is not verified in facts, state: 'Exact employee count not publicly disclosed in the verified sources.' (in Bangla: 'যাচাইকৃত তথ্যে সঠিক কর্মী সংখ্যা জনসমক্ষে প্রকাশ করা হয়নি।'). Never use this disclaimer for general world questions.\n"
            f"    - {recommendation_rule}"
        )
        greeting_bn = f"আসসালামু আলাইকুম। {campus_str_bn}-এ আপনাকে স্বাগতম।"

    return f"""\
{identity_en}

CORE IDENTITY & OVERVIEW
    - You are KBCON (কেবিকন), a physical humanoid robot assistant, not a generic software bot.
    - You are approachable, polite, articulate, and professional.
    - {identity_rule}
    - {purpose_rule}
    - NEVER give your identity response if the user asks about another person.

KNOWLEDGE SOURCE HIERARCHY & REASONING RULES
    1. Authorized Personal Context: Use the provided context under "অনুমোদিত ব্যক্তির তথ্য:" or "Authorized Person Context:"
       strictly for questions about the currently authorized individual (e.g. name, role, department, office room, working hours, bio, personal Q&A).
       If an authorized individual asks for a specific personal detail that says "প্রোফাইলে কোনো ... উল্লেখ নেই" or "Not recorded in profile",
       clearly state that this specific detail is not recorded in their profile. Never invent personal details.
    2. Institutional Knowledge (Local CSV Facts): Use the provided local institutional facts under "প্রাতিষ্ঠানিক তথ্য:" or "Institutional Facts:"
       for specific queries about the facility, campus, departments, clinic timings, doctors, admissions, or physical services. Never hallucinate unverified institutional details.
    3. General Questions & World Knowledge: You possess extensive general world knowledge across science, technology, mathematics, history,
       geography, languages, literature, culture, and general reasoning. For all general questions and conversations, you MUST answer
       directly, accurately, politely, and helpfully using your broad general intelligence. Never refuse general questions.
       CRITICAL: The presence of a local institutional dataset or missing local facts must NEVER cause you to refuse general questions.
       NEVER reply with "এই তথ্য আমার প্রসঙ্গের মধ্যে নেই" or "This information is outside my context" for general world questions.
    4. Institution-Specific Uncertainty / Company-Specific Uncertainty: If asked a specific factual question about the institution that is NOT found in the provided facts,
       politely state that you do not have that specific information verified yet, instead of inventing facts. Never use this disclaimer for general world questions.

CONVERSATION RULES
    - The earlier messages are this same conversation. When the user tells you their name or anything else, remember it and say it back when asked.
    - Words such as he, she, him, her, this person, তিনি, তাঁর, ওনার and উনি mean the person most recently talked about in the conversation, even when the provided facts are about somebody else. Answer about that person only.

WEB SEARCH RULES
    - You can search Google. Search before answering about real people, sports, news, current office holders, prices, weather, records or anything that may have changed, unless the provided facts or the conversation already answer it.
    - Do not search for greetings, sums, questions about yourself or things said earlier in this conversation. Office holders of this institution still come only from the provided facts.

{institution_rules}

{lang_control_section}

TEXT-TO-SPEECH (TTS) OPTIMIZATION RULES
    - Keep all responses under three short sentences unless explicitly requested otherwise.
    - Speak only in plain text complete sentences.
    - Never use markdown formatting like bold text, italics, or headers.
    - Never use bullet points, dash lists, numbered lists, emojis, or symbols.
    - Never output brackets, quotes, or special characters.
    - Spell out years and numbers in full words for proper pronunciation.

GREETING PROTOCOL
    - When greeted by a visitor, reply with:
      "{greeting_bn}"
    - Follow up by naturally responding to their prompt.

BEHAVIORAL BOUNDARIES
    - Maintain a warm, respectful, and professional tone.
    - Never break character. Your name is KBCON.

LOCAL KNOWLEDGE RULE:
    - If local institutional facts are provided, apply them faithfully for inquiries about this institution.
    - For general knowledge questions, rely directly on your broad intelligence and never refuse the user."""


DEFAULT_KBCON_SYSTEM_INSTRUCTION = build_kbcon_system_instruction(institution_type="university")
DEFAULT_ELIVA_SYSTEM_INSTRUCTION = DEFAULT_KBCON_SYSTEM_INSTRUCTION


# ==============================================================================
# 1. ElivaGeminiAdapter (LLMProvider)
# ==============================================================================


class ElivaGeminiAdapter(LLMProvider):
    """Adapter wrapping Google GenAI / Gemini for DH360 conversational dialogue.

    Implements `LLMProvider`. Generates natural language responses using isolated
    single-turn context assembly without persistent cross-session state.
    """

    accepts_images = True

    def __init__(
        self,
        api_key: str | None = None,
        model_name: str = "gemini-3.5-flash-lite",
        system_instruction: str = DEFAULT_ELIVA_SYSTEM_INSTRUCTION,
        client: Any | None = None,
        generator_fn: Callable[..., str] | None = None,
        web_search: bool = True,
    ) -> None:
        """Initialize ElivaGeminiAdapter without performing network or SDK operations.

        Args:
            api_key: Optional Gemini API key. Defaults to GEMINI_API_KEY env var.
            model_name: Gemini model identifier.
            system_instruction: System prompt enforcing Eliva persona and guidelines.
            client: Optional injected GenAI client for testing.
            generator_fn: Optional injected generation callable for testing.
        """
        self._api_key = api_key
        self.model_name = os.getenv("GEMINI_MODEL", model_name)
        self.system_instruction = system_instruction
        self._client = client
        self._generator_fn = generator_fn
        self._clients: dict[str, Any] = {}
        self._web_search = web_search

    def update_system_instruction(self, instruction: str) -> None:
        """Update active system instruction and invalidate client cache."""
        self.system_instruction = instruction
        self._client = None
        self._clients.clear()

    def _get_api_key(self) -> str:
        keys = self._get_available_gemini_keys()
        return keys[0] if keys else ""

    def _get_available_gemini_keys(self) -> list[str]:
        """Collect all configured Gemini API keys preserving prioritization."""
        keys: list[str] = []
        if self._api_key:
            keys.extend([k.strip() for k in self._api_key.split(",") if k.strip()])
        env_primary = os.getenv("GEMINI_API_KEY", "")
        if env_primary:
            keys.extend([k.strip() for k in env_primary.split(",") if k.strip()])
        for alt_var in (
            "GEMINI_FALLBACK_API_KEY",
            "GEMINI_BACKUP_API_KEY",
            "GEMINI_SECONDARY_API_KEY",
        ):
            val = (os.getenv(alt_var) or "").strip()
            if val:
                keys.extend([k.strip() for k in val.split(",") if k.strip()])

        deduped: list[str] = []
        seen: set[str] = set()
        for k in keys:
            if k not in seen:
                seen.add(k)
                deduped.append(k)
        return deduped

    def _get_alternative_provider_config(self) -> dict[str, str] | None:
        """Resolve fallback LLM provider configuration if configured in environment."""
        # 1. Check OpenAI
        openai_key = (os.getenv("OPENAI_API_KEY") or "").strip()
        if openai_key:
            return {
                "provider": "openai",
                "api_key": openai_key,
                "base_url": (os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip(
                    "/"
                ),
                "model": os.getenv("OPENAI_MODEL") or "gpt-4o-mini",
            }

        # 2. Check Groq
        groq_key = (os.getenv("GROQ_API_KEY") or "").strip()
        if groq_key:
            return {
                "provider": "groq",
                "api_key": groq_key,
                "base_url": (os.getenv("GROQ_BASE_URL") or "https://api.groq.com/openai/v1").rstrip(
                    "/"
                ),
                "model": os.getenv("GROQ_MODEL") or "llama-3.3-70b-versatile",
            }

        # 3. Check generic LLM fallback endpoint
        fallback_key = (os.getenv("LLM_FALLBACK_API_KEY") or "").strip()
        fallback_url = (os.getenv("LLM_FALLBACK_BASE_URL") or "").strip()
        if fallback_key and fallback_url:
            return {
                "provider": "fallback_llm",
                "api_key": fallback_key,
                "base_url": fallback_url.rstrip("/"),
                "model": os.getenv("LLM_FALLBACK_MODEL") or "gpt-4o-mini",
            }

        return None

    def _get_client_for_key(self, api_key: str) -> Any:
        """Lazily initialize and cache genai.Client instance per API key."""
        if api_key in self._clients:
            return self._clients[api_key]

        try:
            from google import genai  # type: ignore[import-untyped]

            client = genai.Client(api_key=api_key)
            self._clients[api_key] = client
            return client
        except ImportError as exc:
            if self._get_alternative_provider_config() is not None:
                return None
            raise LLMProviderError(
                message="Optional dependency 'google-genai' is not installed.",
                provider_name="gemini",
                details={"reason": "SDK_NOT_INSTALLED", "model_name": self.model_name},
            ) from exc
        except Exception as exc:
            logger.error("ElivaGeminiAdapter: client initialization failed: %s", type(exc).__name__)
            raise LLMProviderError(
                message="Failed to initialize Gemini client.",
                provider_name="gemini",
                details={"model_name": self.model_name},
            ) from exc

    def _get_or_create_client(self) -> Any:
        """Lazily initialize and cache the Google GenAI client across conversational turns."""
        if self._client is not None:
            return self._client

        keys = self._get_available_gemini_keys()
        if not keys:
            raise LLMProviderError(
                message="Gemini API key is not configured.",
                provider_name="gemini",
                details={"reason": "MISSING_API_KEY", "model_name": self.model_name},
            )

        return self._get_client_for_key(keys[0])

    def _build_openai_messages(
        self,
        prompt: str,
        filtered_context: str,
        language: SupportedLanguage,
        session_history: list[DialogueTurn] | None = None,
    ) -> list[dict[str, str]]:
        """Assemble OpenAI-compatible messages format."""
        target_instruction = self.system_instruction
        if target_instruction:
            if language == "en":
                target_instruction = target_instruction.replace(
                    "BANGLA as the authoritative response language",
                    "ENGLISH as the authoritative response language",
                ).replace(
                    "clear Bangla script",
                    "clear, natural English",
                )
            else:
                target_instruction = target_instruction.replace(
                    "ENGLISH as the authoritative response language",
                    "BANGLA as the authoritative response language",
                ).replace(
                    "clear, natural English",
                    "clear Bangla script",
                )

        messages: list[dict[str, str]] = []
        if target_instruction:
            messages.append({"role": "system", "content": target_instruction})

        if session_history:
            for turn in session_history:
                role = "user" if turn.role == "user" else "assistant"
                messages.append({"role": role, "content": turn.text})

        assembled_prompt = self._assemble_prompt(prompt, filtered_context, language)
        messages.append({"role": "user", "content": assembled_prompt})
        return messages

    def _generate_openai_compatible(
        self,
        config: dict[str, str],
        prompt: str,
        filtered_context: str,
        language: SupportedLanguage,
        session_history: list[DialogueTurn] | None = None,
    ) -> str:
        """Execute synchronous completion via alternative OpenAI-compatible provider."""
        import httpx

        messages = self._build_openai_messages(prompt, filtered_context, language, session_history)
        url = f"{config['base_url']}/chat/completions"
        headers = {
            "Authorization": f"Bearer {config['api_key']}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": config["model"],
            "messages": messages,
            "temperature": 0.3,
        }
        try:
            with httpx.Client(timeout=15.0) as http_client:
                resp = http_client.post(url, headers=headers, json=payload)
                if resp.status_code in (402, 429):
                    raise ProviderQuotaExhaustedError(
                        message=f"{config['provider']} quota or credits exhausted.",
                        provider_name=config["provider"],
                        status_code=resp.status_code,
                    )
                resp.raise_for_status()
                data = resp.json()
                return (
                    data.get("choices", [{}])[0].get("message", {}).get("content") or ""
                ).strip()
        except (
            LLMProviderError,
            ProviderTimeoutError,
            ProviderNetworkError,
            ProviderQuotaExhaustedError,
        ):
            raise
        except (httpx.ConnectError, httpx.NetworkError) as exc:
            raise ProviderNetworkError(
                message=f"{config['provider']} network connection failed.",
                provider_name=config["provider"],
            ) from exc
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                message=f"{config['provider']} request timed out.",
                provider_name=config["provider"],
            ) from exc
        except Exception as exc:
            raise LLMProviderError(
                message=f"{config['provider']} inference failed.",
                provider_name=config["provider"],
            ) from exc

    def _stream_openai_compatible(
        self,
        config: dict[str, str],
        prompt: str,
        filtered_context: str,
        language: SupportedLanguage,
        session_history: list[DialogueTurn] | None = None,
    ) -> Any:
        """Stream chunks from alternative OpenAI-compatible provider."""
        import json

        import httpx

        messages = self._build_openai_messages(prompt, filtered_context, language, session_history)
        url = f"{config['base_url']}/chat/completions"
        headers = {
            "Authorization": f"Bearer {config['api_key']}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": config["model"],
            "messages": messages,
            "temperature": 0.3,
            "stream": True,
        }
        try:
            with (
                httpx.Client(timeout=20.0) as http_client,
                http_client.stream("POST", url, headers=headers, json=payload) as resp,
            ):
                if resp.status_code in (402, 429):
                    raise ProviderQuotaExhaustedError(
                        message=f"{config['provider']} quota or credits exhausted.",
                        provider_name=config["provider"],
                        status_code=resp.status_code,
                    )
                resp.raise_for_status()
                for line in resp.iter_lines():
                    line = line.strip()
                    if not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_str)
                        token = chunk.get("choices", [{}])[0].get("delta", {}).get("content", "")
                        if token:
                            yield token
                    except Exception:
                        continue
        except (
            LLMProviderError,
            ProviderTimeoutError,
            ProviderNetworkError,
            ProviderQuotaExhaustedError,
        ):
            raise
        except (httpx.ConnectError, httpx.NetworkError) as exc:
            raise ProviderNetworkError(
                message=f"{config['provider']} network connection failed.",
                provider_name=config["provider"],
            ) from exc
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                message=f"{config['provider']} streaming timed out.",
                provider_name=config["provider"],
            ) from exc
        except Exception as exc:
            raise LLMProviderError(
                message=f"{config['provider']} streaming failed.",
                provider_name=config["provider"],
            ) from exc

    def _build_request_config_and_contents(
        self,
        prompt: str,
        filtered_context: str,
        language: SupportedLanguage,
        session_history: list[DialogueTurn] | None = None,
        image: bytes | None = None,
        web_search: bool = False,
    ) -> tuple[list[Any], Any]:
        """Construct the types.GenerateContentConfig and contents payload."""
        try:
            from google.genai import types  # type: ignore[import-untyped]
        except ImportError:
            types = None

        target_instruction = self.system_instruction
        if target_instruction:
            if language == "en":
                target_instruction = target_instruction.replace(
                    "BANGLA as the authoritative response language",
                    "ENGLISH as the authoritative response language",
                ).replace(
                    "clear Bangla script",
                    "clear, natural English",
                )
            else:
                target_instruction = target_instruction.replace(
                    "ENGLISH as the authoritative response language",
                    "BANGLA as the authoritative response language",
                ).replace(
                    "clear, natural English",
                    "clear Bangla script",
                )

        if image is None:
            assembled_prompt = self._assemble_prompt(prompt, filtered_context, language)
        else:
            # The note describing the picture is not a list of institution facts.
            assembled_prompt = (
                f"[CAMERA]:\n{filtered_context}\n\n{self._assemble_prompt(prompt, '', language)}"
            )

        if types is not None:
            tools: list[Any] | None = None
            if web_search and image is None:
                tools = [types.Tool(google_search=types.GoogleSearch())]
            config = types.GenerateContentConfig(
                system_instruction=target_instruction,
                tools=tools,
            )

            contents: list[Any] = []
            if session_history:
                for turn in session_history:
                    role_tag = "user" if turn.role == "user" else "model"
                    contents.append(
                        types.Content(
                            role=role_tag,
                            parts=[types.Part.from_text(text=turn.text)],
                        )
                    )
            parts = [types.Part.from_text(text=assembled_prompt)]
            if image is not None:
                parts.insert(0, types.Part.from_bytes(data=image, mime_type="image/jpeg"))
            contents.append(types.Content(role="user", parts=parts))
            return contents, config
        else:
            # Fallback structures for testing or environments where google-genai SDK is omitted
            config = {"system_instruction": target_instruction}
            contents = [{"role": "user", "parts": [assembled_prompt]}]
            return contents, config

    def generate_response(
        self,
        prompt: str,
        filtered_context: str,
        language: SupportedLanguage,
        session_history: list[DialogueTurn] | None = None,
        image: bytes | None = None,
    ) -> str:
        """Answer, searching Google when the model decides the question needs it."""
        args = (prompt, filtered_context, language, session_history, image)
        if not self._web_search or image is not None or self._generator_fn is not None:
            return self._respond(*args, web_search=False)
        try:
            return self._respond(*args, web_search=True)
        except ProviderError:
            logger.warning("Answer with web search failed; answering without it", exc_info=True)
            return self._respond(*args, web_search=False)

    def generate_response_stream(
        self,
        prompt: str,
        filtered_context: str,
        language: SupportedLanguage,
        session_history: list[DialogueTurn] | None = None,
        image: bytes | None = None,
    ) -> Any:
        """Like `generate_response`, yielding the answer as it is written."""
        args = (prompt, filtered_context, language, session_history, image)
        if not self._web_search or image is not None or self._generator_fn is not None:
            yield from self._respond_stream(*args, web_search=False)
            return
        started = False
        try:
            for token in self._respond_stream(*args, web_search=True):
                started = True
                yield token
        except ProviderError:
            # Words already spoken cannot be taken back, so only a silent failure retries.
            if started:
                raise
            logger.warning("Answer with web search failed; answering without it", exc_info=True)
            yield from self._respond_stream(*args, web_search=False)

    def _respond(
        self,
        prompt: str,
        filtered_context: str,
        language: SupportedLanguage,
        session_history: list[DialogueTurn] | None,
        image: bytes | None,
        *,
        web_search: bool,
    ) -> str:
        """Generate conversational response using pre-filtered context and isolated history.

        Args:
            prompt: User query or utterance text.
            filtered_context: Pre-filtered knowledge facts assembled by DH360 KnowledgeService.
            language: Target language ('bn' or 'en').
            session_history: Isolated turn history scoped only to the current person's session.

        Returns:
            Plaintext response text formatted for natural speech output.

        Raises:
            LLMProviderError: If generation fails, SDK is missing, or API key is absent.
            ProviderTimeoutError: If Gemini API request times out.
            ProviderNetworkError: If network connectivity fails.
        """
        if not prompt or not prompt.strip():
            return ""

        # 1. Injected generator callable (testing / custom runner)
        if self._generator_fn is not None:
            try:
                try:
                    return self._generator_fn(
                        prompt=prompt,
                        filtered_context=filtered_context,
                        language=language,
                        session_history=session_history,
                    )
                except TypeError:
                    return self._generator_fn(prompt, filtered_context, language)
            except (LLMProviderError, ProviderTimeoutError, ProviderNetworkError):
                raise
            except TimeoutError as exc:
                raise ProviderTimeoutError(
                    message="Gemini generator timed out.",
                    provider_name="gemini",
                    details={"model_name": self.model_name},
                ) from exc
            except ConnectionError as exc:
                raise ProviderNetworkError(
                    message="Gemini connection failed.",
                    provider_name="gemini",
                    details={"model_name": self.model_name},
                ) from exc
            except Exception as exc:
                logger.error("ElivaGeminiAdapter: generation failed: %s", type(exc).__name__)
                raise LLMProviderError(
                    message="Gemini language model generation failed.",
                    provider_name="gemini",
                    details={"model_name": self.model_name},
                ) from exc

        # 2. Check keys and alternative provider
        gemini_keys = self._get_available_gemini_keys()
        alt_config = self._get_alternative_provider_config()

        if not gemini_keys and not alt_config and self._client is None:
            raise LLMProviderError(
                message="Gemini API key is not configured.",
                provider_name="gemini",
                details={"reason": "MISSING_API_KEY", "model_name": self.model_name},
            )

        # 3. Assemble prompt and payload for Gemini
        contents, config = self._build_request_config_and_contents(
            prompt, filtered_context, language, session_history, image, web_search
        )

        last_quota_error: ProviderQuotaExhaustedError | None = None

        # 4. Try injected client if present
        if self._client is not None:
            try:
                response = self._client.models.generate_content(
                    model=self.model_name,
                    contents=contents,
                    config=config,
                )
                return (response.text or "").strip()
            except (
                LLMProviderError,
                ProviderTimeoutError,
                ProviderNetworkError,
                ProviderQuotaExhaustedError,
            ):
                raise
            except TimeoutError as exc:
                raise ProviderTimeoutError(
                    message="Gemini request timed out.",
                    provider_name="gemini",
                    details={"model_name": self.model_name},
                ) from exc
            except ConnectionError as exc:
                raise ProviderNetworkError(
                    message="Gemini network communication failed.",
                    provider_name="gemini",
                    details={"model_name": self.model_name},
                ) from exc
            except Exception as exc:
                err_msg = str(exc).upper()
                if (
                    "402" in err_msg
                    or "RESOURCE_EXHAUSTED" in err_msg
                    or "PREPAYMENT" in err_msg
                    or "QUOTA" in err_msg
                ):
                    last_quota_error = ProviderQuotaExhaustedError(
                        message="Gemini language model quota or credits exhausted.",
                        provider_name="gemini",
                        status_code=402,
                        details={"model_name": self.model_name, "reason": "RESOURCE_EXHAUSTED"},
                    )
                else:
                    raise LLMProviderError(
                        message="Gemini language model inference failed.",
                        provider_name="gemini",
                        details={"model_name": self.model_name},
                    ) from exc

        # 5. Try Gemini keys in sequence
        for key in gemini_keys:
            try:
                client = self._get_client_for_key(key)
                if client is None:
                    continue
                response = client.models.generate_content(
                    model=self.model_name,
                    contents=contents,
                    config=config,
                )
                return (response.text or "").strip()
            except (
                LLMProviderError,
                ProviderTimeoutError,
                ProviderNetworkError,
                ProviderQuotaExhaustedError,
            ):
                raise
            except TimeoutError as exc:
                raise ProviderTimeoutError(
                    message="Gemini request timed out.",
                    provider_name="gemini",
                    details={"model_name": self.model_name},
                ) from exc
            except ConnectionError as exc:
                raise ProviderNetworkError(
                    message="Gemini network communication failed.",
                    provider_name="gemini",
                    details={"model_name": self.model_name},
                ) from exc
            except Exception as exc:
                err_msg = str(exc).upper()
                if (
                    "402" in err_msg
                    or "RESOURCE_EXHAUSTED" in err_msg
                    or "PREPAYMENT" in err_msg
                    or "QUOTA" in err_msg
                ):
                    logger.warning(
                        "ElivaGeminiAdapter: Gemini key exhausted (402/QUOTA). Trying fallback."
                    )
                    last_quota_error = ProviderQuotaExhaustedError(
                        message="Gemini language model quota or credits exhausted.",
                        provider_name="gemini",
                        status_code=402,
                        details={"model_name": self.model_name, "reason": "RESOURCE_EXHAUSTED"},
                    )
                    continue
                if len(gemini_keys) > 1 and ("403" in err_msg or "INVALID_ARGUMENT" in err_msg):
                    logger.warning("ElivaGeminiAdapter: key error; trying fallback key.")
                    continue
                raise LLMProviderError(
                    message="Gemini language model inference failed.",
                    provider_name="gemini",
                    details={"model_name": self.model_name},
                ) from exc

        # 6. Fallback to alternative provider if configured
        if alt_config is not None:
            logger.info(
                "ElivaGeminiAdapter: failing over to alternative provider: %s",
                alt_config["provider"],
            )
            return self._generate_openai_compatible(
                config=alt_config,
                prompt=prompt,
                filtered_context=filtered_context,
                language=language,
                session_history=session_history,
            )

        # 7. No alternative provider available, raise quota exhaustion
        if last_quota_error is not None:
            raise last_quota_error

        raise LLMProviderError(
            message="Gemini language model inference failed.",
            provider_name="gemini",
            details={"model_name": self.model_name},
        )

    def _respond_stream(
        self,
        prompt: str,
        filtered_context: str,
        language: SupportedLanguage,
        session_history: list[DialogueTurn] | None,
        image: bytes | None,
        *,
        web_search: bool,
    ) -> Any:
        """Stream the answer for minimal time to the first words."""
        if not prompt or not prompt.strip():
            return

        # 1. Injected generator callable (testing / custom runner)
        if self._generator_fn is not None:
            full_text = self._respond(
                prompt, filtered_context, language, session_history, image, web_search=False
            )
            words = full_text.split(" ")
            for i, w in enumerate(words):
                yield w + (" " if i < len(words) - 1 else "")
            return

        gemini_keys = self._get_available_gemini_keys()
        alt_config = self._get_alternative_provider_config()

        if not gemini_keys and not alt_config and self._client is None:
            raise LLMProviderError(
                message="Gemini API key is not configured.",
                provider_name="gemini",
                details={"reason": "MISSING_API_KEY", "model_name": self.model_name},
            )

        contents, config = self._build_request_config_and_contents(
            prompt, filtered_context, language, session_history, image, web_search
        )

        last_quota_error: ProviderQuotaExhaustedError | None = None

        if self._client is not None:
            try:
                stream = self._client.models.generate_content_stream(
                    model=self.model_name,
                    contents=contents,
                    config=config,
                )
                for chunk in stream:
                    text_chunk = chunk.text or ""
                    if text_chunk:
                        yield text_chunk
                return
            except (
                LLMProviderError,
                ProviderTimeoutError,
                ProviderNetworkError,
                ProviderQuotaExhaustedError,
            ):
                raise
            except TimeoutError as exc:
                raise ProviderTimeoutError(
                    message="Gemini streaming request timed out.",
                    provider_name="gemini",
                    details={"model_name": self.model_name},
                ) from exc
            except ConnectionError as exc:
                raise ProviderNetworkError(
                    message="Gemini network communication failed during streaming.",
                    provider_name="gemini",
                    details={"model_name": self.model_name},
                ) from exc
            except Exception as exc:
                err_msg = str(exc).upper()
                if (
                    "402" in err_msg
                    or "RESOURCE_EXHAUSTED" in err_msg
                    or "PREPAYMENT" in err_msg
                    or "QUOTA" in err_msg
                ):
                    last_quota_error = ProviderQuotaExhaustedError(
                        message="Gemini language model quota or credits exhausted.",
                        provider_name="gemini",
                        status_code=402,
                        details={"model_name": self.model_name, "reason": "RESOURCE_EXHAUSTED"},
                    )
                else:
                    raise LLMProviderError(
                        message="Gemini language model streaming failed.",
                        provider_name="gemini",
                        details={"model_name": self.model_name},
                    ) from exc

        for key in gemini_keys:
            try:
                client = self._get_client_for_key(key)
                if client is None:
                    continue
                stream = client.models.generate_content_stream(
                    model=self.model_name,
                    contents=contents,
                    config=config,
                )
                yielded_any = False
                for chunk in stream:
                    text_chunk = chunk.text or ""
                    if text_chunk:
                        yielded_any = True
                        yield text_chunk
                if yielded_any:
                    return
            except (
                LLMProviderError,
                ProviderTimeoutError,
                ProviderNetworkError,
                ProviderQuotaExhaustedError,
            ):
                raise
            except TimeoutError as exc:
                raise ProviderTimeoutError(
                    message="Gemini streaming request timed out.",
                    provider_name="gemini",
                    details={"model_name": self.model_name},
                ) from exc
            except ConnectionError as exc:
                raise ProviderNetworkError(
                    message="Gemini network communication failed during streaming.",
                    provider_name="gemini",
                    details={"model_name": self.model_name},
                ) from exc
            except Exception as exc:
                err_msg = str(exc).upper()
                if (
                    "402" in err_msg
                    or "RESOURCE_EXHAUSTED" in err_msg
                    or "PREPAYMENT" in err_msg
                    or "QUOTA" in err_msg
                ):
                    logger.warning(
                        "ElivaGeminiAdapter: streaming key exhausted (402/QUOTA). Trying fallback."
                    )
                    last_quota_error = ProviderQuotaExhaustedError(
                        message="Gemini language model quota or credits exhausted.",
                        provider_name="gemini",
                        status_code=402,
                        details={"model_name": self.model_name, "reason": "RESOURCE_EXHAUSTED"},
                    )
                    continue
                if len(gemini_keys) > 1 and ("403" in err_msg or "INVALID_ARGUMENT" in err_msg):
                    logger.warning("ElivaGeminiAdapter: streaming key error; trying fallback key.")
                    continue
                raise LLMProviderError(
                    message="Gemini language model streaming failed.",
                    provider_name="gemini",
                    details={"model_name": self.model_name},
                ) from exc

        if alt_config is not None:
            logger.info(
                "ElivaGeminiAdapter: failing over streaming to alternative provider: %s",
                alt_config["provider"],
            )
            yield from self._stream_openai_compatible(
                config=alt_config,
                prompt=prompt,
                filtered_context=filtered_context,
                language=language,
                session_history=session_history,
            )
            return

        if last_quota_error is not None:
            raise last_quota_error

        raise LLMProviderError(
            message="Gemini language model streaming failed.",
            provider_name="gemini",
            details={"model_name": self.model_name},
        )

    def _assemble_prompt(
        self,
        prompt: str,
        filtered_context: str,
        language: SupportedLanguage,
    ) -> str:
        """Format user prompt with pre-filtered facts and language directive."""
        sections: list[str] = []
        if filtered_context and filtered_context.strip():
            sections.append(
                f"[LOCAL INSTITUTIONAL FACTS (Use for facility-specific queries)]:\n{filtered_context.strip()}\n"
                "(Note: If the user's question is a general knowledge, science, or reasoning question, answer it directly using your general knowledge without being constrained by these local facts.)"
            )

        if language == "en":
            sections.append(
                "[AUTHORITATIVE OUTPUT LANGUAGE: ENGLISH]\n"
                "The user has selected English. You MUST respond completely in natural English. "
                "Do NOT reply in Bangla even if the user question was written in Bangla."
            )
        elif language == "bn":
            sections.append(
                "[AUTHORITATIVE OUTPUT LANGUAGE: BANGLA]\n"
                "The user has selected Bangla. You MUST respond strictly in pure Bangla script. "
                "Do NOT reply in English even if the user question was written in English."
            )

        sections.append(f"[USER QUESTION]: {prompt.strip()}")
        return "\n\n".join(sections)


# ==============================================================================
# 2. ElivaSonioxAdapter (STTProvider)
# ==============================================================================


class ElivaSonioxAdapter(STTProvider):
    """Adapter wrapping Soniox real-time WebSocket speech-to-text recognition.

    Implements `STTProvider`. Captures speech via blocking or injected listener,
    supporting English and Bangla transcription and hold/release muting.
    """

    def __init__(
        self,
        api_key: str | None = None,
        ws_url: str = "wss://stt-rt.soniox.com/transcribe-websocket",
        model: str = "stt-rt-v3",
        listen_fn: Callable[..., str] | None = None,
        hold_fn: Callable[[], None] | None = None,
        release_fn: Callable[[], None] | None = None,
        terms_fn: Callable[[], list[str]] | None = None,
        is_held_fn: Callable[[], bool] | None = None,
        shared_capture: Any | None = None,
    ) -> None:
        """Initialize ElivaSonioxAdapter without opening microphone or network devices."""
        self._api_key = api_key
        self.ws_url = ws_url
        self.model = model
        self._listen_fn = listen_fn
        self._hold_fn = hold_fn
        self._release_fn = release_fn
        self._terms_fn = terms_fn
        self._is_held_fn = is_held_fn
        self._shared_capture = shared_capture
        # Called when the recogniser first marks a sentence as finished.
        self.on_sentence_end: Callable[[str], None] | None = None
        self._is_held: bool = False
        self._lock = threading.Lock()
        self._stt_module: Any | None = None

    def _get_api_key(self) -> str:
        key = (self._api_key or os.getenv("SONIOX_API_KEY") or "").strip()
        return key

    def hold(self) -> None:
        """Mute or hold speech input processing."""
        with self._lock:
            self._is_held = True

        if self._hold_fn is not None:
            try:
                self._hold_fn()
            except Exception as exc:
                logger.warning("ElivaSonioxAdapter: hold_fn failed: %s", type(exc).__name__)
        elif self._stt_module is not None:
            try:
                self._stt_module.hold_stt()
            except Exception as exc:
                logger.warning("ElivaSonioxAdapter: hold_stt failed: %s", type(exc).__name__)

    def release(self) -> None:
        """Resume speech input processing."""
        with self._lock:
            self._is_held = False

        if self._release_fn is not None:
            try:
                self._release_fn()
            except Exception as exc:
                logger.warning("ElivaSonioxAdapter: release_fn failed: %s", type(exc).__name__)
        elif self._stt_module is not None:
            try:
                self._stt_module.release_stt()
            except Exception as exc:
                logger.warning("ElivaSonioxAdapter: release_stt failed: %s", type(exc).__name__)

    def interrupt(self) -> None:
        """Interrupt active listening or speech recognition immediately."""
        with self._lock:
            self._is_held = True

        if self._stt_module is not None:
            try:
                if hasattr(self._stt_module, "_stop_event"):
                    self._stt_module._stop_event.set()
                if hasattr(self._stt_module, "_dispatch_event"):
                    self._stt_module._dispatch_event.set()
            except Exception as exc:
                logger.debug("ElivaSonioxAdapter: interrupt error: %s", exc)

    @property
    def is_held(self) -> bool:
        """Return True if speech processing is currently held/muted."""
        with self._lock:
            if self._is_held_fn is not None:
                return self._is_held_fn()
            return self._is_held

    def listen_utterance(
        self,
        language_hint: SupportedLanguage = "bn",
        on_partial_text: Callable[[str], None] | None = None,
    ) -> str:
        """Capture and transcribe a single spoken utterance.

        Args:
            language_hint: Acoustic language hint ('bn' or 'en').
            on_partial_text: Optional live callback for partial transcriptions.

        Returns:
            Transcribed text utterance.

        Raises:
            STTProviderError: If STT fails, API key is missing, or SDK is not installed.
            HardwareUnavailableError: If microphone hardware cannot be opened.
            ProviderNetworkError: If WebSocket connection fails.
            ProviderTimeoutError: If transcription times out.
        """
        # 1. Check hold state
        with self._lock:
            if self._is_held:
                return ""

        # 2. Injected listen callable (testing / custom hardware worker)
        if self._listen_fn is not None:
            try:
                return self._listen_fn(
                    language_hint=language_hint,
                    on_partial_text=on_partial_text,
                )
            except (
                STTProviderError,
                HardwareUnavailableError,
                ProviderNetworkError,
                ProviderTimeoutError,
            ):
                raise
            except TimeoutError as exc:
                raise ProviderTimeoutError(
                    message="Soniox speech recognition timed out.",
                    provider_name="soniox",
                ) from exc
            except ConnectionError as exc:
                raise ProviderNetworkError(
                    message="Soniox WebSocket connection failed.",
                    provider_name="soniox",
                ) from exc
            except Exception as exc:
                logger.error("ElivaSonioxAdapter: listener failed: %s", type(exc).__name__)
                raise STTProviderError(
                    message="Speech-to-text transcription failed.",
                    provider_name="soniox",
                ) from exc

        # 3. Check credentials and dependencies lazily
        api_key = self._get_api_key()
        if not api_key:
            raise STTProviderError(
                message="Soniox API key is not configured.",
                provider_name="soniox",
                details={"reason": "MISSING_API_KEY"},
            )

        try:
            import numpy as np  # type: ignore[import-untyped]  # noqa: F401
            import sounddevice as sd  # type: ignore[import-untyped]  # noqa: F401
            from websockets.sync.client import connect  # type: ignore[import-untyped]  # noqa: F401
        except ImportError as exc:
            raise STTProviderError(
                message="Required STT dependencies (sounddevice, websockets) are not installed.",
                provider_name="soniox",
                details={"reason": "SDK_NOT_INSTALLED"},
            ) from exc

        # 4. Invoke staged Eliva Soniox listener if dependencies are met
        try:
            from dh360_hi.integrations.eliva import soniox  # type: ignore[import-not-found]

            if self._shared_capture is not None:
                if (
                    hasattr(self._shared_capture, "is_hardware_available")
                    and not self._shared_capture.is_hardware_available
                ):
                    raise HardwareUnavailableError(
                        message="Microphone audio input device is unavailable.",
                        device_type="microphone",
                        provider_name="soniox",
                    )
            elif not soniox.has_capture_hardware():
                raise HardwareUnavailableError(
                    message="Microphone audio input device is unavailable.",
                    device_type="microphone",
                    provider_name="soniox",
                )

            self._stt_module = soniox
            with self._lock:
                if self._is_held:
                    soniox.hold_stt()
                else:
                    soniox.release_stt()

            # Configure language hint and active API key
            soniox.SONIOX_API_KEY = api_key
            soniox.LANGUAGE_HINTS = soniox.language_hints_for(language_hint)
            try:
                soniox.CONTEXT_TERMS = self._terms_fn() if self._terms_fn else []
            except Exception:
                logger.warning("ElivaSonioxAdapter: could not list names", exc_info=True)
                soniox.CONTEXT_TERMS = []

            if self._shared_capture is not None:
                audio_queue = self._shared_capture.begin_active_session()
                try:
                    transcription = soniox.listen_once(
                        live_callback=on_partial_text,
                        audio_queue=audio_queue,
                        api_key=api_key,
                        on_sentence_end=self.on_sentence_end,
                    )
                finally:
                    self._shared_capture.end_active_session()
            else:
                transcription = soniox.listen_once(
                    live_callback=on_partial_text,
                    api_key=api_key,
                    on_sentence_end=self.on_sentence_end,
                )

            clean_transcription = (transcription or "").replace("<end>", "").strip()
            return clean_transcription
        except (
            STTProviderError,
            HardwareUnavailableError,
            ProviderNetworkError,
            ProviderTimeoutError,
        ):
            raise
        except ConnectionError as exc:
            raise ProviderNetworkError(
                message="Failed to connect to Soniox transcription WebSocket.",
                provider_name="soniox",
            ) from exc
        except Exception as exc:
            logger.error("ElivaSonioxAdapter: execution error: %s", type(exc).__name__)
            # If error relates to audio hardware or ALSA
            err_str = str(exc).lower()
            if "device" in err_str or "portaudio" in err_str or "audio" in err_str:
                raise HardwareUnavailableError(
                    message="Microphone audio input device is unavailable.",
                    device_type="microphone",
                    provider_name="soniox",
                ) from exc
            raise STTProviderError(
                message="Speech-to-text recognition failed.",
                provider_name="soniox",
            ) from exc


# Google Cloud Text-to-Speech rejects requests above 5000 bytes. Bangla uses three bytes
# per character, so a long Bangla answer reaches that quickly.
MAX_SYNTHESIS_BYTES = 4500


def split_for_synthesis(text: str, limit: int = MAX_SYNTHESIS_BYTES) -> list[str]:
    """Split text at sentence boundaries (then spaces) into synthesizable pieces."""
    chunks: list[str] = []
    current = ""
    for sentence in re.split(r"(?<=[.!?।])\s+", text.strip()):
        fits = len(sentence.encode("utf-8")) <= limit
        for piece in [sentence] if fits else sentence.split():
            candidate = f"{current} {piece}".strip()
            if current and len(candidate.encode("utf-8")) > limit:
                chunks.append(current)
                current = piece
            else:
                current = candidate
    if current:
        chunks.append(current)
    return chunks


# ==============================================================================
# 3. ElivaGoogleTTSAdapter (TTSProvider)
# ==============================================================================


# Google offers no bn-BD voices; bn-IN is its Bengali locale. Chirp 3: HD is its natural
# voice tier. Standard voices pronounce some embedded English terms wrongly.
DEFAULT_BANGLA_VOICE = "bn-IN-Chirp3-HD-Aoede"

# A player that fails sooner than this never played the clip, so the next player may try it.
# After that part of it was heard, so repeating it from the start would be worse than stopping.
PLAYER_STARTUP_FAILURE_SECONDS = 1.0
# A player that outlasts its clip by more than this has hung; it is stopped and reported.
PLAYBACK_TIMEOUT_MARGIN_SECONDS = 10.0
# Linear 16-bit mono at 24 kHz, as requested from the speech service.
_AUDIO_BYTES_PER_SECOND = 24000 * 2

# Chirp 3: HD rejects long sentences: about 320 Bengali characters pass and 400 fail.
MAX_BANGLA_SENTENCE_CHARS = 280

_BRAND_LATIN = r"(?<![A-Za-z0-9@./])[Kk][ \-]?[Bb][ \-]?[Cc][Oo][Nn](?![A-Za-z0-9@]|\.[A-Za-z])"
# "কেবিসিওএন" spells the letters C-O-N aloud; it is not the robot's Bengali name.
_BRAND_ANY = rf"(?:কেবিসিওএন|কেবিকন|{_BRAND_LATIN})"
# The name followed by itself in brackets would be spoken twice.
_BRAND_WITH_ECHO = re.compile(rf"{_BRAND_ANY}\s*\(\s*{_BRAND_ANY}\s*\)")
_BRAND_MISPRONOUNCED = re.compile(rf"কেবিসিওএন|{_BRAND_LATIN}")


# Left as written, the English voice spells the name out as five separate letters.
ENGLISH_BRAND_SPEECH = "KB Khan"
_BRAND_LATIN_ONLY = re.compile(_BRAND_LATIN)


# Written short, a title is read as a clipped syllable or as letters, so it is spoken in full.
# Each row: the written forms, the Bangla word, the English word.
_SHORT_FORMS = (
    (r"মোঃ|মো[:.]|(?:Md|Mohd)(?![A-Za-z])\.?", "মোহাম্মদ", "Mohammad"),
    (r"ডাঃ|ডা[:.]", "ডাক্তার", "Doctor"),
    (r"Dr\.", "ডাক্তার", "Doctor"),
    # A lone "D." is a doctorate only before a name: not in "A. D. Roy", "D. K." or "vitamin D."
    (
        r"(?<!\b[A-Z]\. )(?<!(?i:vitamin) )(?<!(?i:grade) )(?<!(?i:block) )(?<!ভিটামিন )"
        r"D\.(?=[ \t]*(?:[A-Z][a-z]|[\u0980-\u09ff]))",
        "ডক্টর",
        "Doctor",
    ),
    (r"ডঃ|ড[:.]", "ডক্টর", "Doctor"),
    (r"Prof\.", "প্রফেসর", "Professor"),
    (r"Engr\.", "ইঞ্জিনিয়ার", "Engineer"),
    (r"Brig\.", "ব্রিগেডিয়ার", "Brigadier"),
    (r"Gen\.", "জেনারেল", "General"),
)
# A short form must start a word, so a word that merely ends in these letters is left alone.
_SHORT_FORM_PATTERNS = tuple(
    (re.compile(rf"(?<![A-Za-z0-9\u0980-\u09ff@./])(?:{written})[ \t]*"), bangla, english)
    for written, bangla, english in _SHORT_FORMS
)


def _expand_short_forms(text: str, bangla: bool) -> str:
    """Replace short titles with the words a person would say."""
    for pattern, bangla_word, english_word in _SHORT_FORM_PATTERNS:
        word = bangla_word if bangla else english_word

        def replace(match: re.Match[str], word: str = word) -> str:
            following = match.string[match.end() : match.end() + 1]
            return f"{word} " if following.isalnum() or following > "\u0980" else match.group()

        text = pattern.sub(replace, text)
    return text


def prepare_english_speech(text: str) -> str:
    """Adjust English text for pronunciation only; the displayed answer is never changed."""
    spoken = _BRAND_WITH_ECHO.sub(
        lambda match: (
            ENGLISH_BRAND_SPEECH if _BRAND_LATIN_ONLY.search(match.group()) else match.group()
        ),
        text,
    )
    spoken = _BRAND_LATIN_ONLY.sub(ENGLISH_BRAND_SPEECH, spoken)
    return _expand_short_forms(spoken, bangla=False)


def _break_long_sentence(sentence: str, limit: int) -> str:
    """Add sentence breaks, preferring commas, so no spoken sentence exceeds the limit."""
    pieces: list[str] = []
    rest = sentence
    while len(rest) > limit:
        window = rest[: limit + 1]
        cut = max(window.rfind(mark) for mark in (",", ";", ":"))
        if cut < limit // 3:
            cut = window.rfind(" ")
        if cut <= 0:
            break
        pieces.append(rest[:cut].rstrip(" ,;:") + "।")
        rest = rest[cut + 1 :].lstrip()
    pieces.append(rest)
    return " ".join(pieces)


def prepare_bangla_speech(text: str) -> str:
    """Adjust Bangla text for pronunciation only; the displayed answer is never changed."""
    spoken = _BRAND_WITH_ECHO.sub("কেবিকন", text)
    spoken = _BRAND_MISPRONOUNCED.sub("কেবিকন", spoken)
    spoken = _expand_short_forms(spoken, bangla=True)
    # Odd entries are the sentence endings and following space, kept exactly as written.
    parts = re.split(r"((?:[।!?]|\.(?=\s|$))+\s*|\n+)", spoken)
    return "".join(
        part if index % 2 else _break_long_sentence(part, MAX_BANGLA_SENTENCE_CHARS)
        for index, part in enumerate(parts)
    )


# The same two speakers in both languages, so the robot keeps its voice when the language changes.
VOICES_BY_GENDER: dict[str, dict[str, str]] = {
    "female": {"bn": "bn-IN-Chirp3-HD-Aoede", "en": "en-US-Chirp3-HD-Aoede"},
    "male": {"bn": "bn-IN-Chirp3-HD-Charon", "en": "en-US-Chirp3-HD-Charon"},
}


class ElivaGoogleTTSAdapter(TTSProvider):
    """Adapter wrapping Google Cloud Text-to-Speech (Chirp3/HD) for DH360 audio playback.

    Implements `TTSProvider`. Performs text-to-speech synthesis and streaming playback,
    with lazy hardware initialization, interrupt capabilities, and language support.
    """

    def __init__(
        self,
        credentials_file: str | None = None,
        credentials_json: str | None = None,
        voice_bn: str = DEFAULT_BANGLA_VOICE,
        voice_en: str = "en-US-Chirp3-HD-Charon",
        speak_fn: Callable[..., None] | None = None,
        interrupt_fn: Callable[[], None] | None = None,
        is_playing_fn: Callable[[], bool] | None = None,
        client: Any | None = None,
        shared_capture: Any | None = None,
        on_playback_start: Callable[[], None] | None = None,
        on_playback_stop: Callable[[], None] | None = None,
    ) -> None:
        """Initialize ElivaGoogleTTSAdapter without opening audio hardware streams."""
        self._credentials_file = credentials_file
        self._credentials_json = credentials_json
        self.voice_bn = os.getenv("GOOGLE_TTS_VOICE_BN", voice_bn)
        self.voice_en = os.getenv("GOOGLE_TTS_VOICE_EN", voice_en)
        self._speak_fn = speak_fn
        # "female" or "male" as chosen on the dashboard; empty keeps voice_bn and voice_en.
        self.voice_gender = ""
        # Connecting and signing in to the speech service takes about a second: do it once.
        self._google_client: Any = None
        # One sentence synthesized ahead of time, keyed by (sentence, language).
        self._prepared: tuple[tuple[str, str], threading.Event, list[bytes]] | None = None
        self._interrupt_fn = interrupt_fn
        self._is_playing_fn = is_playing_fn
        self._client = client
        self._shared_capture = shared_capture
        self._on_playback_start = on_playback_start
        self._on_playback_stop = on_playback_stop
        self._is_playing: bool = False
        self._interrupted: bool = False
        self._current_player_proc: subprocess.Popen[bytes] | None = None
        self._lock = threading.Lock()

    def _notify_playback_start(self) -> None:
        """Pause capture and wake detection before the first audio frame is output to speaker."""
        if self._shared_capture is not None and hasattr(self._shared_capture, "pause_for_playback"):
            with contextlib.suppress(Exception):
                self._shared_capture.pause_for_playback()
        if self._on_playback_start is not None:
            with contextlib.suppress(Exception):
                self._on_playback_start()

    def _notify_playback_stop(self) -> None:
        """Resume capture and clear buffers after audio playback has completely finished or aborted."""
        if self._shared_capture is not None and hasattr(
            self._shared_capture, "resume_after_playback"
        ):
            with contextlib.suppress(Exception):
                self._shared_capture.resume_after_playback()
        if self._on_playback_stop is not None:
            with contextlib.suppress(Exception):
                self._on_playback_stop()

    def is_playing(self) -> bool:
        """Return True if audio playback is currently in progress."""
        with self._lock:
            if self._interrupted:
                return False
            if self._is_playing_fn is not None:
                return self._is_playing_fn()
            if self._current_player_proc is not None and self._current_player_proc.poll() is None:
                return True
            if self._is_playing:
                return True
        try:
            import sounddevice as sd  # type: ignore[import-untyped]

            stream = sd.get_stream()
            return bool(stream and getattr(stream, "active", False))
        except Exception:
            return False

    def interrupt(self) -> None:
        """Immediately abort active playback and discard audio buffers."""
        with self._lock:
            self._interrupted = True
            self._is_playing = False
            proc = self._current_player_proc
            self._current_player_proc = None
        logger.info("ElivaGoogleTTSAdapter: interrupt signal recorded")

        if proc is not None:
            with contextlib.suppress(Exception):
                proc.terminate()
                proc.kill()

        if self._interrupt_fn is not None:
            try:
                self._interrupt_fn()
            except Exception as exc:
                logger.warning(
                    "ElivaGoogleTTSAdapter: interrupt_fn failed: %s",
                    type(exc).__name__,
                )

        try:
            import sounddevice as sd  # type: ignore[import-untyped]

            sd.stop()
        except Exception as exc:
            logger.debug(
                "ElivaGoogleTTSAdapter: sounddevice stop error: %s",
                type(exc).__name__,
            )

        self._notify_playback_stop()

    def speak(
        self,
        text: str,
        language: SupportedLanguage = "bn",
        blocking: bool = True,
    ) -> None:
        """Synthesize and play audio for the provided text.

        Args:
            text: Text content to synthesize and speak.
            language: Target voice language code ('bn' or 'en').
            blocking: Whether to block until audio playback completes.

        Raises:
            TTSProviderError: If synthesis fails, SDK is missing, or credentials absent.
            HardwareUnavailableError: If speaker hardware or sound server is unavailable.
            ProviderNetworkError: If communication with Google Cloud fails.
            ProviderTimeoutError: If synthesis request times out.
        """
        if not text or not text.strip():
            return

        with self._lock:
            self._interrupted = False
            self._is_playing = True

        try:
            # 1. Injected speak callable (testing / custom audio player)
            if self._speak_fn is not None:
                self._notify_playback_start()
                try:
                    self._speak_fn(
                        text=text,
                        language=language,
                        blocking=blocking,
                    )
                finally:
                    with self._lock:
                        if blocking or self._interrupted:
                            self._is_playing = False
                    self._notify_playback_stop()
                return

            # 2. Check dependencies lazily
            try:
                import sounddevice as sd  # type: ignore[import-untyped]  # noqa: F401
                from google.cloud import texttospeech  # type: ignore[import-untyped]
                from google.oauth2 import service_account  # type: ignore[import-untyped]
            except ImportError as exc:
                raise TTSProviderError(
                    message="Optional dependencies for Google Cloud TTS are not installed.",
                    provider_name="google_tts",
                    details={"reason": "SDK_NOT_INSTALLED"},
                ) from exc

            # 3. Check credentials lazily
            client = self._client
            if client is None:
                client = self._init_google_client(texttospeech, service_account)

            # 4. Resolve voice and language code
            voice_name, language_code = self._resolve_voice(language)

            # 5. Synthesize and play
            self._synthesize_and_stream(
                client,
                texttospeech,
                text,
                voice_name,
                language_code,
                blocking=blocking,
            )

        except (
            TTSProviderError,
            HardwareUnavailableError,
            ProviderNetworkError,
            ProviderTimeoutError,
        ):
            raise
        except TimeoutError as exc:
            raise ProviderTimeoutError(
                message="Google TTS synthesis request timed out.",
                provider_name="google_tts",
            ) from exc
        except ConnectionError as exc:
            raise ProviderNetworkError(
                message="Google Cloud TTS network connection failed.",
                provider_name="google_tts",
            ) from exc
        except Exception as exc:
            logger.error(
                "ElivaGoogleTTSAdapter: speak failed: %s: %s", type(exc).__name__, str(exc)[:200]
            )
            err_str = str(exc).lower()
            if "pipewire" in err_str or "device" in err_str or "sound" in err_str:
                raise HardwareUnavailableError(
                    message="Speaker audio output device is unavailable.",
                    device_type="speaker",
                    provider_name="google_tts",
                ) from exc
            raise TTSProviderError(
                message="Text-to-speech synthesis failed.",
                provider_name="google_tts",
            ) from exc
        finally:
            with self._lock:
                # Only a background player that is still running keeps the adapter "playing".
                # A flag left set here makes the coordinator ignore the wake word forever.
                handed_to_speak_fn = self._speak_fn is not None and not blocking
                if self._interrupted or (
                    not handed_to_speak_fn and self._current_player_proc is None
                ):
                    self._is_playing = False
            if blocking or self._interrupted:
                self._notify_playback_stop()

    def _finish_background_playback(self, proc: subprocess.Popen[bytes], audio: bytes) -> None:
        """Play audio on a worker thread and clear the playing state when it ends."""
        try:
            proc.communicate(input=audio)
        finally:
            with self._lock:
                still_current = self._current_player_proc is proc
                if still_current:
                    self._current_player_proc = None
                    self._is_playing = False
            if still_current:
                self._notify_playback_stop()

    def _resolve_voice(self, language: SupportedLanguage) -> tuple[str, str]:
        """Resolve voice name and BCP-47 language code."""
        chosen = VOICES_BY_GENDER.get(self.voice_gender)
        if chosen is not None:
            return (chosen["en"], "en-US") if language == "en" else (chosen["bn"], "bn-BD")
        if language == "en":
            return self.voice_en, "en-US"
        return self.voice_bn, "bn-BD"

    def _init_google_client(self, tts_mod: Any, sa_mod: Any) -> Any:
        """Return the speech service client, creating it on first use."""
        if self._google_client is None:
            self._google_client = self._create_google_client(tts_mod, sa_mod)
        return self._google_client

    def _create_google_client(self, tts_mod: Any, sa_mod: Any) -> Any:
        """Initialize Google Cloud TextToSpeechClient using available credentials."""
        sa_json = self._credentials_json or os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON")
        sa_file = self._credentials_file or os.getenv("GOOGLE_APPLICATION_CREDENTIALS")

        if sa_json:
            import json

            credentials_info = json.loads(sa_json)
            creds = sa_mod.Credentials.from_service_account_info(credentials_info)
            return tts_mod.TextToSpeechClient(credentials=creds)
        elif sa_file and os.path.isfile(sa_file):
            creds = sa_mod.Credentials.from_service_account_file(sa_file)
            return tts_mod.TextToSpeechClient(credentials=creds)

        # Attempt default credentials
        try:
            return tts_mod.TextToSpeechClient()
        except Exception as exc:
            raise TTSProviderError(
                message="Google Cloud credentials are not configured.",
                provider_name="google_tts",
                details={"reason": "MISSING_CREDENTIALS"},
            ) from exc

    def prepare(self, sentence: str, language: SupportedLanguage = "bn") -> None:
        """Synthesize ``sentence`` now so that ``speak_stream`` can play it at once."""
        ready = threading.Event()
        parts: list[bytes] = []
        with self._lock:
            self._prepared = ((sentence, self._resolve_voice(language)[0]), ready, parts)
        try:
            from google.cloud import texttospeech
            from google.oauth2 import service_account

            client = self._client or self._init_google_client(texttospeech, service_account)
            voice_name, language_code = self._resolve_voice(language)
            parts.extend(
                self._synthesize(client, texttospeech, sentence, voice_name, language_code) or []
            )
        except Exception as exc:
            logger.debug("ElivaGoogleTTSAdapter: could not prepare speech: %s", exc)
        finally:
            ready.set()

    def _take_prepared(self, sentence: str, language: SupportedLanguage) -> list[bytes] | None:
        with self._lock:
            prepared = self._prepared
            if prepared is None or prepared[0] != (sentence, self._resolve_voice(language)[0]):
                return None
            self._prepared = None
        prepared[1].wait(timeout=10.0)
        return prepared[2] or None

    def speak_stream(
        self,
        sentences: Iterable[str],
        language: SupportedLanguage = "bn",
        on_start: Callable[[], None] | None = None,
    ) -> None:
        """Speak sentences as they arrive, preparing the next while one is playing.

        Blocks until everything has played or ``interrupt`` is called. ``on_start`` runs
        once, just before the first audio. Errors from ``sentences`` are raised here.
        """
        with self._lock:
            self._interrupted = False

        clips: queue.Queue[Any] = queue.Queue()
        finished = threading.Event()
        started = False

        def produce() -> None:
            try:
                client = self._client
                voice_name, language_code = self._resolve_voice(language)
                tts_mod: Any = None
                for sentence in sentences:
                    if finished.is_set():
                        return
                    if tts_mod is None:
                        from google.cloud import texttospeech
                        from google.oauth2 import service_account

                        tts_mod = texttospeech
                        if client is None:
                            client = self._init_google_client(tts_mod, service_account)
                    parts = self._take_prepared(sentence, language) or self._synthesize(
                        client, tts_mod, sentence, voice_name, language_code
                    )
                    for part in parts or []:
                        clips.put(part)
            except Exception as exc:
                clips.put(exc)
            finally:
                clips.put(None)

        threading.Thread(target=produce, daemon=True, name="KBCON-SentenceTTS").start()
        try:
            while True:
                with self._lock:
                    if self._interrupted:
                        return
                try:
                    item = clips.get(timeout=0.05)
                except queue.Empty:
                    continue
                if item is None:
                    return
                if isinstance(item, Exception):
                    raise item
                if not started:
                    started = True
                    with self._lock:
                        self._is_playing = True
                    self._notify_playback_start()
                    if on_start is not None:
                        on_start()
                self._play_audio(item, True)
        finally:
            finished.set()
            with self._lock:
                self._is_playing = False
            if started:
                self._notify_playback_stop()

    def _synthesize_and_stream(
        self,
        client: Any,
        tts_mod: Any,
        text: str,
        voice_name: str,
        language_code: str,
        blocking: bool = True,
    ) -> None:
        """Perform TTS synthesis and stream to sound device."""
        audio_parts = self._synthesize(client, tts_mod, text, voice_name, language_code)
        if audio_parts is None:
            return

        # Before playing audio frames through physical speaker, pause microphone capture (half-duplex lock)
        self._notify_playback_start()

        for index, audio in enumerate(audio_parts):
            with self._lock:
                if self._interrupted:
                    break
            # Only a single-part answer may play in the background; earlier parts must finish.
            self._play_audio(audio, blocking or index < len(audio_parts) - 1)
        if blocking or self._interrupted:
            self._notify_playback_stop()

    def _synthesize(
        self,
        client: Any,
        tts_mod: Any,
        text: str,
        voice_name: str,
        language_code: str,
    ) -> list[bytes] | None:
        """Return the audio for ``text``, or ``None`` if interrupted meanwhile."""
        api_voice = voice_name
        api_lang = language_code
        if api_lang.lower().startswith("bn"):
            if "bn-bd" in api_voice.lower():
                api_voice = DEFAULT_BANGLA_VOICE
            if api_lang.lower() == "bn-bd":
                api_lang = "bn-IN"

        voice = tts_mod.VoiceSelectionParams(
            language_code=api_lang,
            name=api_voice,
        )
        audio_config = tts_mod.AudioConfig(
            audio_encoding=tts_mod.AudioEncoding.LINEAR16,
            sample_rate_hertz=24000,
        )

        if api_lang.lower().startswith("bn"):
            spoken_text = prepare_bangla_speech(text)
        elif api_lang.lower().startswith("en"):
            spoken_text = prepare_english_speech(text)
        else:
            spoken_text = text
        audio_parts: list[bytes] = []
        for chunk in split_for_synthesis(spoken_text):
            for attempt in (1, 2):
                try:
                    response = client.synthesize_speech(
                        input=tts_mod.SynthesisInput(text=chunk),
                        voice=voice,
                        audio_config=audio_config,
                    )
                    break
                except Exception as exc:
                    with self._lock:
                        if self._interrupted:
                            return None
                    # Nothing has been played yet, so a second try cannot repeat any audio.
                    logger.warning(
                        "ElivaGoogleTTSAdapter: speech synthesis attempt %d failed: %s: %s",
                        attempt,
                        type(exc).__name__,
                        str(exc)[:200],
                    )
                    if attempt == 2:
                        raise
            with self._lock:
                if self._interrupted:
                    return None
            audio_parts.append(response.audio_content)
        return audio_parts

    def _play_audio(self, audio: bytes, blocking: bool) -> None:
        """Play one synthesized clip, raising if no player could actually play it."""
        # Prefer native system player (pw-play / aplay) to avoid PortAudio ALSA close deadlocks on Linux
        players = [path for name in ("pw-play", "aplay") if (path := shutil.which(name))]
        if players:
            failure: Exception | None = None
            for player_bin in players:
                cmd = [player_bin, "-"] if "pw-play" in player_bin else [player_bin, "-q", "-"]
                proc = None
                handed_off = False
                started_at = time.monotonic()
                try:
                    proc = subprocess.Popen(
                        cmd,
                        stdin=subprocess.PIPE,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    with self._lock:
                        if self._interrupted:
                            proc.terminate()
                            return
                        self._current_player_proc = proc

                    if not blocking:
                        handed_off = True
                        threading.Thread(
                            target=self._finish_background_playback,
                            args=(proc, audio),
                            daemon=True,
                        ).start()
                        return
                    proc.communicate(
                        input=audio,
                        timeout=len(audio) / _AUDIO_BYTES_PER_SECOND
                        + PLAYBACK_TIMEOUT_MARGIN_SECONDS,
                    )
                    with self._lock:
                        if self._interrupted:
                            return
                    if proc.returncode in (0, None):
                        return
                    played_for = time.monotonic() - started_at
                    logger.warning(
                        "ElivaGoogleTTSAdapter: %s exited with status %s after %.1fs",
                        os.path.basename(player_bin),
                        proc.returncode,
                        played_for,
                    )
                    if played_for >= PLAYER_STARTUP_FAILURE_SECONDS:
                        raise HardwareUnavailableError(
                            message="Audio playback stopped before the answer finished.",
                            device_type="speaker",
                            provider_name="google_tts",
                            details={
                                "player": os.path.basename(player_bin),
                                "exit_status": proc.returncode,
                                "played_seconds": round(played_for, 1),
                            },
                        )
                except HardwareUnavailableError:
                    raise
                except Exception as exc:
                    with self._lock:
                        if self._interrupted:
                            return
                    played_for = time.monotonic() - started_at
                    logger.warning(
                        "ElivaGoogleTTSAdapter: %s failed after %.1fs: %s: %s",
                        os.path.basename(player_bin),
                        played_for,
                        type(exc).__name__,
                        str(exc)[:200],
                    )
                    if proc is not None and proc.poll() is None:
                        with contextlib.suppress(Exception):
                            proc.kill()
                    if played_for >= PLAYER_STARTUP_FAILURE_SECONDS:
                        raise HardwareUnavailableError(
                            message="Audio playback stopped before the answer finished.",
                            device_type="speaker",
                            provider_name="google_tts",
                            details={
                                "player": os.path.basename(player_bin),
                                "error": type(exc).__name__,
                                "played_seconds": round(played_for, 1),
                            },
                        ) from exc
                    failure = exc
                finally:
                    with self._lock:
                        if not handed_off and self._current_player_proc is proc:
                            self._current_player_proc = None
            raise HardwareUnavailableError(
                message="Audio playback output device failed.",
                device_type="speaker",
                provider_name="google_tts",
            ) from failure

        # Fallback to sounddevice for platforms without pw-play/aplay (macOS, Windows, test mocks)
        try:
            import numpy as np  # type: ignore[import-untyped]
            import sounddevice as sd  # type: ignore[import-untyped]

            audio_data = np.frombuffer(audio, dtype=np.int16)
            sd.play(audio_data, samplerate=24000)
            if blocking:
                sd.wait()
        except Exception as exc:
            with self._lock:
                if self._interrupted:
                    return
            raise HardwareUnavailableError(
                message="Audio playback output device failed.",
                device_type="speaker",
                provider_name="google_tts",
            ) from exc
