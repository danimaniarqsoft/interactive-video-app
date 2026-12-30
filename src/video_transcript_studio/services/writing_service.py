import difflib
import json
import re
import torch
from transformers import (
    AutoModelForCausalLM,
    AutoModelForSeq2SeqLM,
    AutoTokenizer,
    pipeline,
)

# Configurable model options for CPU
MODEL_QWEN = "Qwen/Qwen2.5-1.5B-Instruct"
MODEL_COEDIT = "grammarly/coedit-large"

SUPPORTED_MODELS = {
    "qwen": MODEL_QWEN,
    "coedit": MODEL_COEDIT,
}

# Small built-in list of very common English typos for instant live checking
COMMON_TYPOS = {
    "teh": "the",
    "adn": "and",
    "recieve": "receive",
    "definately": "definitely",
    "seperate": "separate",
    "occured": "occurred",
    "untill": "until",
    "wich": "which",
    "becuase": "because",
    "thier": "their",
    "alot": "a lot",
    "dont": "don't",
    "cant": "can't",
    "wont": "won't",
    "doesnt": "doesn't",
    "didnt": "didn't",
    "isnt": "isn't",
    "arent": "aren't",
    "wasnt": "wasn't",
    "werent": "weren't",
    "im": "I'm",
    "ive": "I've",
    "youre": "you're",
    "theyre": "they're",
    "langauge": "language",
    "goverment": "government",
    "enviroment": "environment",
    "improvment": "improvement",
    "writting": "writing",
    "engilsh": "English",
    "tommorow": "tomorrow",
    "bussiness": "business",
    "sucess": "success",
    "necesary": "necessary",
    "adress": "address",
    "begining": "beginning",
    "beleive": "believe",
    "calender": "calendar",
    "commitee": "committee",
    "embarass": "embarrass",
    "foriegn": "foreign",
    "grammer": "grammar",
    "independant": "independent",
    "knowlege": "knowledge",
    "noticable": "noticeable",
    "oportunity": "opportunity",
    "recomend": "recommend",
    "wierd": "weird",
}


class WritingAssistantService:
    """Lazy-loading local Hugging Face writing assistant optimized for CPU."""

    def __init__(self):
        self._qwen_pipe = None
        self._coedit_tokenizer = None
        self._coedit_model = None

    def _get_qwen_pipeline(self):
        if self._qwen_pipe is None:
            print(f"--- Loading {MODEL_QWEN} on CPU for Writing Assistant ---")
            tokenizer = AutoTokenizer.from_pretrained(MODEL_QWEN)
            model = AutoModelForCausalLM.from_pretrained(
                MODEL_QWEN,
                dtype=torch.float32,
                device_map="cpu",
            )
            self._qwen_pipe = pipeline(
                "text-generation",
                model=model,
                tokenizer=tokenizer,
            )
        return self._qwen_pipe

    def _get_coedit_model(self):
        if self._coedit_model is None or self._coedit_tokenizer is None:
            print(f"--- Loading {MODEL_COEDIT} on CPU for Writing Assistant ---")
            self._coedit_tokenizer = AutoTokenizer.from_pretrained(MODEL_COEDIT)
            self._coedit_model = AutoModelForSeq2SeqLM.from_pretrained(MODEL_COEDIT)
        return self._coedit_tokenizer, self._coedit_model

    def live_check(self, text: str) -> list[dict]:
        """Fast, zero-LLM rule check called after the user pauses typing."""
        issues: list[dict] = []
        if not text or not text.strip():
            return issues

        # 1. Double spaces
        for match in re.finditer(r" {2,}", text):
            issues.append({
                "id": f"space-{match.start()}",
                "type": "Spacing",
                "original": match.group(0),
                "suggestion": " ",
                "explanation": "Extra spaces detected. Replace with a single space.",
            })

        # 2. Repeated consecutive words (e.g., "the the")
        for match in re.finditer(r"\b([A-Za-z]+)\s+\1\b", text, flags=re.IGNORECASE):
            word = match.group(1)
            issues.append({
                "id": f"repeat-{match.start()}",
                "type": "Typo",
                "original": match.group(0),
                "suggestion": word,
                "explanation": f"The word '{word}' is repeated twice in a row.",
            })

        # 3. Standalone lowercase 'i'
        for match in re.finditer(r"\bi\b", text):
            issues.append({
                "id": f"cap-i-{match.start()}",
                "type": "Grammar",
                "original": "i",
                "suggestion": "I",
                "explanation": "The pronoun 'I' is always capitalized in English.",
            })

        # 4. Common typos
        for match in re.finditer(r"\b[A-Za-z]+\b", text):
            raw = match.group(0)
            lower = raw.lower()
            if lower in COMMON_TYPOS:
                fix = COMMON_TYPOS[lower]
                if raw[0].isupper() and fix[0].islower():
                    fix = fix[0].upper() + fix[1:]
                issues.append({
                    "id": f"typo-{match.start()}",
                    "type": "Spelling",
                    "original": raw,
                    "suggestion": fix,
                    "explanation": f"Possible typo: '{raw}' should be '{fix}'.",
                })

        # 5. Stiff/unnatural phrasing like "I am to develop" -> "I am going to develop"
        for match in re.finditer(
            r"\b(I am|we are|you are|he is|she is|they are)\s+to\s+([a-z]+)\b",
            text,
            flags=re.IGNORECASE,
        ):
            subject_verb = match.group(1)
            action = match.group(2)
            # Skip common valid idioms
            if action.lower() in ("be", "blame", "say"):
                continue
            original_phrase = match.group(0)
            suggested_phrase = f"{subject_verb} going to {action}"
            issues.append({
                "id": f"natural-{match.start()}",
                "type": "Clarity",
                "original": original_phrase,
                "suggestion": suggested_phrase,
                "explanation": (
                    f"'{original_phrase}' sounds stiff or incomplete. "
                    f"Use '{suggested_phrase}' for natural future intent."
                ),
            })

        # Deduplicate identical original->suggestion pairs, keep first 12
        seen = set()
        unique_issues = []
        for item in issues:
            key = (item["type"], item["original"], item["suggestion"])
            if key not in seen:
                seen.add(key)
                unique_issues.append(item)
            if len(unique_issues) >= 12:
                break

        return unique_issues

    def suggest_improvements(
        self,
        text: str,
        model_key: str = "qwen",
        goal: str = "General",
    ) -> dict:
        """Runs the selected Hugging Face model and returns structured suggestions."""
        clean_text = (text or "").strip()
        if not clean_text:
            return {"model": model_key, "suggestions": []}

        if model_key == "coedit":
            return self._suggest_with_coedit(clean_text, goal)
        return self._suggest_with_qwen(clean_text, goal)

    def _suggest_with_qwen(self, text: str, goal: str) -> dict:
        qwen_pipe = self._get_qwen_pipeline()

        system_prompt = (
            "You are an expert English writing coach specializing in natural, fluent, "
            "full-sentence writing. Always copy the ENTIRE original sentence verbatim and "
            "rewrite the ENTIRE sentence in natural English. Return ONLY a raw JSON object "
            "with a 'suggestions' list. Do not include markdown fences or extra text."
        )

        user_prompt = (
            f"Analyze the following English text for the writing goal: '{goal}'.\n"
            f"Suggest up to 3 high-impact, full-sentence improvements covering Grammar, Clarity, Vocabulary, or Tone.\n\n"
            f"STRICT RULES:\n"
            f"1. 'original' MUST be an EXACT, COMPLETE sentence copied verbatim from the text (including punctuation).\n"
            f"2. 'suggestion' MUST be a complete, natural, fluent rewrite of that same sentence.\n"
            f"3. Do NOT suggest single-word or partial-phrase edits—always rewrite the full sentence.\n"
            f"4. Never output stiff phrasing like 'I am to develop'; use natural phrasing like 'I am going to develop'.\n\n"
            f"Example JSON format:\n"
            f'{{\n'
            f'  "suggestions": [\n'
            f'    {{\n'
            f'      "type": "Clarity",\n'
            f'      "original": "I am to develop a new application.",\n'
            f'      "suggestion": "I am going to develop a new application.",\n'
            f'      "explanation": "Adding \'going to\' makes the future intention sound natural and grammatically clear."\n'
            f'    }}\n'
            f'  ]\n'
            f'}}\n\n'
            f"Text to analyze:\n\"\"\"\n{text}\n\"\"\""
        )

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        outputs = qwen_pipe(
            messages,
            max_new_tokens=512,
            temperature=0.1,
            do_sample=False,
        )
        raw = outputs[0]["generated_text"][-1]["content"].strip()
        raw = raw.replace("```json", "").replace("```", "").strip()

        suggestions = []
        try:
            parsed = json.loads(raw)
            raw_list = parsed.get("suggestions", [])
            if isinstance(raw_list, list):
                for idx, item in enumerate(raw_list):
                    if not isinstance(item, dict):
                        continue
                    orig = str(item.get("original", "")).strip()
                    sugg = str(item.get("suggestion", "")).strip()
                    if orig and sugg and orig != sugg:
                        suggestions.append({
                            "id": f"qwen-{idx}",
                            "type": str(item.get("type", "Style")).strip() or "Style",
                            "original": orig,
                            "suggestion": sugg,
                            "explanation": str(item.get("explanation", "Improves clarity or natural flow.")).strip(),
                        })
        except Exception:
            # Regex fallback if Qwen produces slightly malformed JSON
            match = re.search(r"\{.*\}", raw, flags=re.DOTALL)
            if match:
                try:
                    parsed = json.loads(match.group(0))
                    for idx, item in enumerate(parsed.get("suggestions", [])):
                        orig = str(item.get("original", "")).strip()
                        sugg = str(item.get("suggestion", "")).strip()
                        if orig and sugg and orig != sugg:
                            suggestions.append({
                                "id": f"qwen-{idx}",
                                "type": str(item.get("type", "Style")).strip() or "Style",
                                "original": orig,
                                "suggestion": sugg,
                                "explanation": str(item.get("explanation", "")).strip(),
                            })
                except Exception:
                    pass

        return {"model": MODEL_QWEN, "suggestions": suggestions}

    def _suggest_with_coedit(self, text: str, goal: str) -> dict:
        tokenizer, model = self._get_coedit_model()

        # Clearer instructions prevent CoEdIT from picking stiff/unnatural shortcuts like "I am to..."
        prefix_map = {
            "Professional": "Fix the grammar and make this text sound natural and professional: ",
            "Academic": "Fix the grammar and make this text sound natural and academic: ",
            "TOEIC/IELTS": "Fix all grammatical errors and make this sentence sound natural and clear: ",
        }
        primary_prompt = (
            prefix_map.get(goal, "Fix all grammatical errors and make this sentence sound natural: ")
            + text
        )

        def generate_rewrite(prompt_text: str) -> str:
            inputs = tokenizer(prompt_text, return_tensors="pt", truncation=True, max_length=512)
            outputs = model.generate(
                **inputs,
                max_new_tokens=512,
                num_beams=4,               # Evaluates 4 full candidate sentences instead of 1 greedy guess
                early_stopping=True,       # Stops once the best beams finish
                repetition_penalty=1.1,    # Discourages awkward repeated/clipped phrasing
            )
            return tokenizer.decode(outputs[0], skip_special_tokens=True).strip()

        corrected = generate_rewrite(primary_prompt)

        # Fallback: if CoEdIT left the sentence identical, ask for a more natural paraphrase
        if not corrected or corrected == text:
            fallback_prompt = f"Rewrite this sentence to sound more natural and fluent: {text}"
            corrected = generate_rewrite(fallback_prompt)

        suggestions = []
        if corrected and corrected != text:
            ratio = difflib.SequenceMatcher(None, text, corrected).ratio()
            suggestions.append({
                "id": "coedit-0",
                "type": "Grammar & Rewrite",
                "original": text,
                "suggestion": corrected,
                "explanation": (
                    f"Proposed full rewrite by CoEdIT ({int(ratio * 100)}% similar) "
                    f"for your '{goal}' writing goal."
                ),
            })

        return {"model": MODEL_COEDIT, "suggestions": suggestions}


writing_service = WritingAssistantService()