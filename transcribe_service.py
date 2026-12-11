import os
import json
import re
import torch
from faster_whisper import WhisperModel
from transformers import AutoModelForCausalLM, AutoTokenizer, pipeline


class TranscriptionService:
    """Lazy-loaded service for Whisper transcription and Qwen metadata extraction."""

    def __init__(self):
        self._whisper_model = None
        self._hf_pipe = None

    def _get_whisper(self):
        if self._whisper_model is None:
            print("--- Initializing Faster-Whisper Model Instance ---")
            self._whisper_model = WhisperModel("base", device="cpu", compute_type="int8")
        return self._whisper_model

    def _get_llm(self):
        if self._hf_pipe is None:
            print("--- Initializing Local Hugging Face LLM (Qwen 1.5B) ---")
            model_id = "Qwen/Qwen2.5-1.5B-Instruct"

            if torch.cuda.is_available():
                device_map = "cuda"
                torch_dtype = torch.float16
            elif torch.backends.mps.is_available():
                device_map = "mps"
                torch_dtype = torch.float16
            else:
                device_map = "cpu"
                torch_dtype = torch.float32

            tokenizer = AutoTokenizer.from_pretrained(model_id)
            model = AutoModelForCausalLM.from_pretrained(
                model_id,
                torch_dtype=torch_dtype,
                device_map=device_map
            )
            self._hf_pipe = pipeline("text-generation", model=model, tokenizer=tokenizer)
        return self._hf_pipe

    def _infer_metadata(self, transcript_text: str) -> dict:
        hf_pipe = self._get_llm()
        system_prompt = (
            "You are a helpful assistant that outputs ONLY raw JSON text matching the exact schema requested. "
            "Do not include markdown code block formatting tags like ```json or any trailing explanation. "
            "Return only raw, naked JSON code."
        )
        user_prompt = (
            f"Analyze this video transcript text and extract a descriptive title and category.\n\n"
            f"Expected JSON Schema Output Format:\n"
            f"{{\n"
            f"  \"title\": \"A short, descriptive, accurate title for the video content\",\n"
            f"  \"category\": \"One or two words representing the category (e.g., Education, Music, Tech, Travel)\"\n"
            f"}}\n\n"
            f"Transcript:\n"
            f"\"{transcript_text[:3000]}\""
        )

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ]

        outputs = hf_pipe(messages, max_new_tokens=150, temperature=0.1, do_sample=False)
        raw_response = outputs[0]["generated_text"][-1]["content"].strip()
        raw_response = raw_response.replace("```json", "").replace("```", "").strip()

        try:
            return json.loads(raw_response)
        except Exception:
            title_match = re.search(r'"title"\s*:\s*"([^"]+)"', raw_response)
            category_match = re.search(r'"category"\s*:\s*"([^"]+)"', raw_response)
            return {
                "title": title_match.group(1) if title_match else "Untitled Media",
                "category": category_match.group(1) if category_match else "General"
            }

    def process_media_file(self, file_path: str, custom_title: str = "", custom_category: str = "") -> dict:
        """
        Transcribes an audio or video file and returns metadata + word-level JSON transcript.
        """
        whisper_model = self._get_whisper()
        file_name = os.path.basename(file_path)

        segments, info = whisper_model.transcribe(file_path, word_timestamps=True, beam_size=5)
        segments_list = list(segments)

        transcript_dict = {
            "file_name": file_name,
            "detected_language": info.language,
            "language_probability": round(info.language_probability, 4),
            "words": []
        }

        full_transcript_text = ""
        for segment in segments_list:
            full_transcript_text += segment.text + " "
            if segment.words:
                for w in segment.words:
                    transcript_dict["words"].append({
                        "word": w.word.strip(),
                        "start": round(w.start, 2),
                        "end": round(w.end, 2),
                        "probability": round(w.probability, 4)
                    })

        # Infer title/category with LLM if user didn't supply both manually
        if not custom_title.strip() or not custom_category.strip():
            inferred = self._infer_metadata(full_transcript_text.strip())
            final_title = custom_title.strip() or inferred.get("title", os.path.splitext(file_name)[0])
            final_category = custom_category.strip() or inferred.get("category", "General")
        else:
            final_title = custom_title.strip()
            final_category = custom_category.strip()

        return {
            "title": final_title,
            "category": final_category,
            "transcript": transcript_dict
        }


# Singleton instance shared across Flask requests
transcription_service = TranscriptionService()