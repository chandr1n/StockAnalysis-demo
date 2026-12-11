# -*- coding: utf-8 -*-
"""Embedding 封装: 本地 bge-m3 优先，Ollama nomic 回退。

设计:
- 懒加载: 首次 encode 才加载模型（bge-m3 约 14s、~2.5GB，进程内单例）
- 离线加载: 设置 HF_HUB_OFFLINE / TRANSFORMERS_OFFLINE，模型路径为本地目录
- 优雅降级: 模型不可用时 is_ready() 返回 False，调用方返回"RAG 未就绪"而非抛异常
- 可注入: retriever/store 接受任意实现相同接口的 embedder（测试用 FakeEmbedder）
"""

import os
from typing import List, Optional

from src.infrastructure.config.env_config import load_rag_config


class Embedder:
    """向量化器（本地 sentence-transformers 优先）。"""

    def __init__(self, config: Optional[dict] = None):
        self._cfg = config or load_rag_config()
        self._model = None
        self._mode = None          # "local" | "ollama" | None(未就绪)
        self._dim = self._cfg["embed_dim"]
        self._load_error: Optional[str] = None

    # ----- 能力探测 -----

    @property
    def dimension(self) -> int:
        return self._dim

    def is_ready(self) -> bool:
        """尝试加载/探测一次；成功 True。"""
        if self._mode is not None:
            return True
        self._ensure_model()
        return self._mode is not None

    def status(self) -> str:
        if self._mode == "local":
            model_path = str(self._cfg["embed_model_path"]).replace("\\", "/").rstrip("/")
            return f"local:{os.path.basename(model_path)} ({self._dim}d)"
        if self._mode == "ollama":
            return f"ollama:{self._cfg['fallback_ollama_model']} ({self._dim}d)"
        return f"未就绪（{self._load_error or '未初始化'}）"

    # ----- 编码 -----

    def encode(self, texts: List[str]) -> Optional[List[List[float]]]:
        """批量编码。不可用返回 None（调用方降级）。"""
        if not texts:
            return []
        self._ensure_model()
        if self._mode == "local":
            vecs = self._model.encode(
                texts, normalize_embeddings=True,
                batch_size=int(os.getenv("RAG_EMBED_BATCH", "16")),
                show_progress_bar=False,
            )
            return [v.tolist() for v in vecs]
        if self._mode == "ollama":
            return self._encode_ollama(texts)
        return None

    # ----- 内部 -----

    def _ensure_model(self) -> None:
        if self._mode is not None:
            return

        provider = self._cfg["embed_provider"]
        path = str(self._cfg["embed_model_path"])

        if provider == "local" and os.path.isdir(path):
            try:
                # 离线加载（本地目录，不访问 HuggingFace）
                os.environ.setdefault("HF_HUB_OFFLINE", "1")
                os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
                from sentence_transformers import SentenceTransformer
                self._model = SentenceTransformer(path, device="cpu")
                real_dim = int(self._model.get_sentence_embedding_dimension())
                if real_dim != self._dim:
                    # 以模型实际维度为准（配置偏差给出提示）
                    print(f"[rag] ⚠️ 配置维度 {self._dim} 与模型实际 {real_dim} 不一致，采用实际值")
                    self._dim = real_dim
                self._mode = "local"
                print(f"[rag] embedding 就绪: 本地 bge-m3 ({self._dim}d, {path})")
                return
            except Exception as e:  # noqa: BLE001
                self._load_error = f"本地模型加载失败: {e}"
                print(f"[rag] ⚠️ {self._load_error}，尝试 Ollama 回退")
        elif provider == "local":
            self._load_error = f"模型路径不存在: {path}"

        # 回退 Ollama
        try:
            import httpx
            r = httpx.post(
                f"{self._cfg['ollama_url']}/api/embed",
                json={"model": self._cfg["fallback_ollama_model"], "input": ["ping"]},
                timeout=30,
            )
            if r.status_code == 200:
                self._dim = self._cfg["fallback_ollama_dim"]
                self._mode = "ollama"
                print(f"[rag] embedding 就绪: Ollama {self._cfg['fallback_ollama_model']} ({self._dim}d)")
                return
            self._load_error = f"Ollama HTTP {r.status_code}"
        except Exception as e:  # noqa: BLE001
            self._load_error = f"Ollama 不可达: {e}"
        print(f"[rag] ❌ embedding 未就绪: {self._load_error}")

    def _encode_ollama(self, texts: List[str]) -> Optional[List[List[float]]]:
        try:
            import httpx
            r = httpx.post(
                f"{self._cfg['ollama_url']}/api/embed",
                json={"model": self._cfg["fallback_ollama_model"], "input": texts},
                timeout=120,
            )
            r.raise_for_status()
            return r.json()["embeddings"]
        except Exception as e:  # noqa: BLE001
            print(f"[rag] ⚠️ Ollama 编码失败: {e}")
            return None


class FakeEmbedder:
    """测试用确定性向量（无需加载模型）：字符级哈希归一化，语义无关但可验证链路。"""

    def __init__(self, dim: int = 8):
        self._dim = dim

    @property
    def dimension(self) -> int:
        return self._dim

    def is_ready(self) -> bool:
        return True

    def status(self) -> str:
        return f"fake ({self._dim}d)"

    def encode(self, texts: List[str]) -> List[List[float]]:
        import hashlib
        import math
        out = []
        for text in texts:
            digest = hashlib.sha256(text.encode("utf-8")).digest()
            vec = [((digest[i] / 255.0) * 2 - 1) for i in range(self._dim)]
            norm = math.sqrt(sum(x * x for x in vec)) or 1.0
            out.append([x / norm for x in vec])
        return out


# 进程内单例（避免重复加载 2.5GB 模型）
_default_embedder: Optional[Embedder] = None


def get_embedder(config: Optional[dict] = None) -> Embedder:
    global _default_embedder
    if _default_embedder is None or config is not None:
        _default_embedder = Embedder(config)
    return _default_embedder
