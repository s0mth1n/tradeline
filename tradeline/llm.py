"""Optional model backends. The suite runs on rules alone without one; a model only reads documents in layouts
the rules do not know, and every word it returns is checked against the text before use.

Two backends, both optional:
  local: an open-weight model on this machine with llama.cpp (set TRADELINE_MODEL to a .gguf file;
         we used Qwen2.5-1.5B-Instruct, 4-bit). Nothing leaves the computer. This is the private deployment.
  nim:   NVIDIA NIM (build.nvidia.com) free tier, for testing and benchmarking (set TRADELINE_NIM_KEY and
         optionally TRADELINE_NIM_MODEL). Documents leave the machine, so this is not the private deployment.

TRADELINE_BACKEND picks one: local, nim, or auto (the default: NIM if its key is set, else local, else none)."""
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


class NimLLM:
    """NVIDIA NIM chat endpoint (OpenAI-compatible). No SDK needed: plain HTTPS POST, stdlib only.
    JSON mode only (no grammar constraint), so every caller still checks the output against the document text."""

    def __init__(self, model=None, api_key=None, base_url=None, timeout=60):
        self.name = model or os.environ.get("TRADELINE_NIM_MODEL", "meta/llama-3.1-8b-instruct")
        self.key = api_key or os.environ.get("TRADELINE_NIM_KEY")
        self.base = (base_url or os.environ.get("TRADELINE_NIM_BASE", "https://integrate.api.nvidia.com/v1")).rstrip("/")
        if not self.key:
            raise ValueError("no NIM key: set TRADELINE_NIM_KEY")
        self.timeout = timeout
        self.calls = 0

    def json(self, system, user, schema, max_tokens=500):
        import urllib.error
        import urllib.request
        sys_prompt = (system + " Answer with a single JSON object, nothing else, of exactly this shape: " + json.dumps(schema))
        body = {"model": self.name, "temperature": 0, "max_tokens": max_tokens,
                "messages": [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user}],
                "response_format": {"type": "json_object"}}
        req = urllib.request.Request(self.base + "/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Authorization": "Bearer " + self.key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                out = json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise ValueError(f"NIM error {e.code}: {e.read()[:200].decode('utf-8', 'replace')}")
        self.calls += 1
        try:
            return json.loads(out["choices"][0]["message"]["content"])
        except (KeyError, IndexError, json.JSONDecodeError) as e:
            raise ValueError(f"model returned invalid JSON: {e}")


def maybe_llm(backend=None):
    """A usable model backend or None. TRADELINE_BACKEND=local|nim|auto (default auto)."""
    which = (backend or os.environ.get("TRADELINE_BACKEND") or "auto").strip().lower()
    if which == "nim" or which == "auto" and os.environ.get("TRADELINE_NIM_KEY"):
        try:
            return NimLLM()
        except ValueError:
            if which == "nim":
                raise
    if which in ("local", "auto"):
        try:
            return LocalLLM()
        except (ValueError, ImportError):
            return None
    return None
