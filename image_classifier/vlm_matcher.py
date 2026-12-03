from PIL import Image

from base_matcher import CaptionMatcher, EMBED_MODEL

VLM_MODEL = "Qwen/Qwen2-VL-2B-Instruct"
PROMPT = ("Describe this illustration in one detailed sentence: the scene, the people, the setting, "
          "the action, and any words, titles, or labels written in the picture.")


class VlmCaptionMatcher(CaptionMatcher):

    def __init__(self, vlm_model=VLM_MODEL, embed_model=EMBED_MODEL, prompt=PROMPT, max_new_tokens=70):
        super().__init__(embed_model)
        self.vlm_model = vlm_model
        self.prompt = prompt
        self.max_new_tokens = max_new_tokens
        self.model_id = f"{vlm_model} + {embed_model}"
        self._torch = None
        self._model = None
        self._processor = None

    def load(self):
        """Load the Qwen2-VL captioner once (downloads on first use)."""
        if self._model is not None:
            return
        import torch
        from transformers import Qwen2VLForConditionalGeneration, AutoProcessor
        self._torch = torch
        self._model = Qwen2VLForConditionalGeneration.from_pretrained(self.vlm_model, torch_dtype=torch.float32)
        self._model.eval()
        self._processor = AutoProcessor.from_pretrained(self.vlm_model)

    def caption(self, image_path):
        """Return the VLM's detailed description of the image."""
        from qwen_vl_utils import process_vision_info
        image = Image.open(image_path).convert("RGB")
        messages = [{"role": "user", "content": [{"type": "image", "image": image},
                                                 {"type": "text", "text": self.prompt}]}]
        text = self._processor.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        image_inputs, video_inputs = process_vision_info(messages)
        inputs = self._processor(text=[text], images=image_inputs, videos=video_inputs,
                                 padding=True, return_tensors="pt")
        with self._torch.no_grad():
            out = self._model.generate(**inputs, max_new_tokens=self.max_new_tokens)
        trimmed = out[0][inputs.input_ids.shape[1]:]
        return self._processor.decode(trimmed, skip_special_tokens=True).strip()
