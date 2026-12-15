"""TEMPORARY (BUG-013): do local ONNX vectors match the original model's vectors?

Hugging Face's API served sentence-transformers/all-MiniLM-L6-v2 through
sentence-transformers (mean pooling + normalise). If FastEmbed's ONNX port gives
the same vectors, ideas already stored in MongoDB need no re-embedding.
Prints numbers only. Removed before the PR.
"""
import numpy as np
from fastembed import TextEmbedding
from sentence_transformers import SentenceTransformer

NAME = "sentence-transformers/all-MiniLM-L6-v2"
texts = [
    "Build a habit tracker that reminds me to drink water",
    "An app that summarises my reading notes every week",
    "Startup idea: marketplace for second-hand lab equipment",
    "Write a children's book about a robot who learns to paint",
    "do I have any coding ideas?",
    "Plan. Trip to Japan in spring, budget 2000 EUR",
    "Mobile game where you grow a garden by walking",
    "ideas about cooking",
    "Recipe sharing site with weekly meal plans and shopping lists. Users rate recipes.",
    " ".join(["A very long idea description that keeps going to test truncation."] * 60),
]

reference = SentenceTransformer(NAME, device="cpu").encode(texts)  # same as the HF API
local = np.array(list(TextEmbedding(NAME).embed(texts)))

cos = (reference * local).sum(1) / (np.linalg.norm(reference, axis=1) * np.linalg.norm(local, axis=1))
print("| Text | Cosine (1.0 = identical) | Largest difference |")
print("|---|---|---|")
for text, c, a, b in zip(texts, cos, reference, local):
    print(f"| {text[:45]}{'…' if len(text) > 45 else ''} | {c:.6f} | {np.abs(a - b).max():.6f} |")
print()
print(f"- Lowest cosine: **{cos.min():.6f}**")
print(f"- Vector lengths: reference {np.linalg.norm(reference, axis=1).mean():.4f}, local {np.linalg.norm(local, axis=1).mean():.4f}")

# Does search rank the same way? Query vs ideas, both models.
query = "ideas about cooking"
for label, vecs in (("reference", reference), ("local", local)):
    q = vecs[texts.index(query)]
    order = np.argsort(-(vecs @ q))[:4]
    print(f"- Top 4 for '{query}' ({label}): {[int(i) for i in order]}")
