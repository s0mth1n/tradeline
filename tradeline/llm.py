"""Optional local open-weight model, run on this machine with llama.cpp. Nothing leaves the computer.
Set TRADELINE_MODEL to a .gguf file (we used Qwen2.5-1.5B-Instruct, 4-bit). Without it the suite runs on rules alone."""
import json
import os


class LocalLLM:
    name = "local"

    def __init__(self, model_path=None, n_ctx=2048, threads=None):
        path = model_path or os.environ.get("TRADELINE_MODEL")
        if not path or not os.path.isfile(path):
            raise ValueError("no local model file: set TRADELINE_MODEL to a .gguf path")
        from llama_cpp import Llama  # imported late so the rest of the suite needs nothing installed
        self.name = os.path.basename(path)
        self.llm = Llama(model_path=path, n_ctx=n_ctx, n_threads=threads or os.cpu_count() or 1, verbose=False)

    def json(self, system, user, schema, max_tokens=500):
        from llama_cpp import LlamaGrammar
        g = LlamaGrammar.from_json_schema(json.dumps(schema))
        r = self.llm.create_chat_completion(messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                                            grammar=g, temperature=0, max_tokens=max_tokens)
        try:
            return json.loads(r["choices"][0]["message"]["content"])
        except json.JSONDecodeError as e:
            raise ValueError(f"model returned invalid JSON: {e}")


def maybe_llm():
    """A LocalLLM if a model is configured and usable, else None."""
    try:
        return LocalLLM()
    except (ValueError, ImportError):
        return None
