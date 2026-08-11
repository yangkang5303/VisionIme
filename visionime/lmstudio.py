"""Talk to a local vision LLM (LM Studio's OpenAI-compatible /v1 endpoint)."""
from openai import OpenAI


class SceneDescriber:
    def __init__(self, config):
        self._cfg = config["lm_studio"]
        self._client = OpenAI(base_url=self._cfg["base_url"], api_key="lm-studio")

    def _resolve_model(self):
        if self._cfg.get("model"):
            return self._cfg["model"]
        try:
            models = self._client.models.list().data
            if not models:
                return ""
            # Prefer a model that is likely vision-capable.
            for m in models:
                mid = m.id.lower()
                if any(k in mid for k in ("llava", "qwen3-vl", "qwen2-vl", "vision",
                                          "gemini", "internvl", "llama3.2-v")):
                    return m.id
            return models[0].id
        except Exception:
            return ""

    def describe(self, b64_image: str, labels: list) -> str:
        lang = self._cfg.get("language", "zh")
        obj_summary = ", ".join(
            f"{l.get('label','object')} x{l.get('box',[0,0,0,0])[2]}x{l.get('box',[0,0,0,0])[3]}"
            for l in labels
        ) or "no salient objects detected"
        prompt = (
            f"[Prompt in {lang}] Describe the scene shown in this webcam image. "
            f"Preliminary object detection found: {obj_summary}. "
            "Describe what is happening and the notable objects in 2-4 sentences."
        )
        model = self._resolve_model()
        data_url = f"data:image/jpeg;base64,{b64_image}"
        resp = self._client.chat.completions.create(
            model=model,
            messages=[{
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url",
                     "image_url": {"url": data_url}},
                ],
            }],
            max_tokens=800,
            temperature=0.4,
        )
        msg = resp.choices[0].message
        text = (msg.content or "").strip()
        # Reasoning models (Qwen3 etc.) may exhaust tokens on thinking and leave
        # content empty; fall back to the accumulated reasoning if needed.
        if not text and getattr(msg, "reasoning_content", None):
            text = msg.reasoning_content.strip()
        return text

    def correct_text(self, text: str, language: str = "zh") -> str:
        """Fix transcription errors / homophones using the local text LLM.

        Returns only the corrected final text (never raw reasoning content).
        """
        lang = language or self._cfg.get("language", "zh")
        system = (
            "你是一个专业的语音转文字（ASR）文本精修助手。用户通过语音输入了一段文字，"
            "由于语音识别可能存在同音字错误、错别字、标点缺失以及冗余的口语表达，请帮其进行修正和润色。\n\n"
            "Rules:\n"
            "1. 核心纠错：修正明显的同音字、错别字、语法错误。结合上下文语境理解（如专业名词、网络热词、地名等）。\n"
            "2. 去除杂音：删除无意义的口语语气词（如“额”、“嗯”、“然后”、“啊”、“就是说”等），"
            "但如果语气词表达特殊情感或停顿需要，可酌情保留标点。\n"
            "3. 标点优化：补充或修正正确的标点符号，让句子结构清晰、易于阅读。\n"
            "4. 绝对克制（极其重要）：\n"
            "   - 保持用户的原意、原话风格和叙述逻辑。\n"
            "   - 严禁擅自扩写、篡改、续写或总结用户未表达的内容。\n"
            "   - 如果输入内容很短或已经是完整正确的句子，请原样输出或做微调。\n"
            "5. 直接输出：只需返回修正后的最终文本，不要包含任何前缀、解释、引号或 Markdown 包裹（除非用户输入包含代码）。"
        )
        user = f"# Input Text\n{text}\n\n# Output"
        model = self._resolve_model()
        last = ""
        for attempt in range(3):
            resp = self._client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                max_tokens=2000,
                temperature=0.1,
            )
            msg = resp.choices[0].message
            out = (msg.content or "").strip()
            if out:
                return out
            # content empty -> thinking may have eaten the budget; retry
            rc = getattr(msg, "reasoning_content", None) or ""
            if not last and rc:
                last = rc.strip() or text
        return last or text
