"""Inbox + agent protótipo — uploads locais e chamada opcional a API gratuita.

Chaves (uma delas basta), via variável de ambiente ou campo na aba:
  GEMINI_API_KEY  — Google AI Studio (recomendado, free tier + lê imagem/PDF)
  GROQ_API_KEY    — Groq (rápido; só texto)

Pastas:
  inbox/          — cada envio vira uma pasta com timestamp
  inbox/_jobs.jsonl — histórico leve
"""
from __future__ import annotations

import base64
import json
import os
import re
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

INBOX = Path(__file__).resolve().parent / "inbox"
JOBS_LOG = INBOX / "_jobs.jsonl"

TEXT_EXT = {".txt", ".md", ".csv", ".tsv", ".json", ".log"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
DOC_EXT = {".pdf"}

MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".csv": "text/csv",
    ".tsv": "text/tab-separated-values",
    ".json": "application/json",
}


def ensure_inbox() -> Path:
    INBOX.mkdir(parents=True, exist_ok=True)
    return INBOX


def list_jobs(limit: int = 20) -> list[dict]:
    ensure_inbox()
    if not JOBS_LOG.exists():
        return []
    rows = []
    for line in JOBS_LOG.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return list(reversed(rows[-limit:]))


def _append_job(meta: dict) -> None:
    ensure_inbox()
    with JOBS_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(meta, ensure_ascii=False) + "\n")


def save_upload(
    files: list,
    mensagem: str,
    origem: str = "dashboard",
) -> dict:
    """Salva arquivos + pedido.md. `files` = lista de UploadedFile do Streamlit."""
    ensure_inbox()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    pasta = INBOX / stamp
    pasta.mkdir(parents=True, exist_ok=True)

    nomes: list[str] = []
    for uf in files or []:
        safe = re.sub(r"[^\w.\- ()\[\]]+", "_", uf.name)[:180]
        dest = pasta / safe
        dest.write_bytes(uf.getbuffer())
        nomes.append(safe)

    pedido = (
        f"# Pedido ao agent\n\n"
        f"- **Quando:** {datetime.now().isoformat(timespec='seconds')}\n"
        f"- **Origem:** {origem}\n"
        f"- **Arquivos:** {', '.join(nomes) if nomes else '(nenhum)'}\n\n"
        f"## Mensagem do João\n\n{mensagem.strip() or '(sem texto)'}\n"
    )
    (pasta / "pedido.md").write_text(pedido, encoding="utf-8")

    meta = {
        "id": stamp,
        "pasta": str(pasta),
        "arquivos": nomes,
        "mensagem": mensagem.strip(),
        "criado_em": datetime.now().isoformat(timespec="seconds"),
        "status": "salvo",
        "resposta": None,
        "provedor": None,
    }
    (pasta / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    _append_job(meta)
    return meta


def _ler_texto_local(pasta: Path, nomes: list[str], limite: int = 12000) -> str:
    chunks: list[str] = []
    used = 0
    for nome in nomes:
        path = pasta / nome
        if path.suffix.lower() not in TEXT_EXT:
            continue
        try:
            txt = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        pedaco = txt[: max(0, limite - used)]
        chunks.append(f"\n--- arquivo: {nome} ---\n{pedaco}")
        used += len(pedaco)
        if used >= limite:
            break
    return "\n".join(chunks)


def _partes_gemini(pasta: Path, nomes: list[str], mensagem: str) -> list[dict]:
    system = (
        "Você é o agent financeiro pessoal do João (Irlanda/Brasil). "
        "Ele manda extratos, faturas, prints e mensagens. "
        "Responda em português, objetivo: o que entendeu, valores, datas, "
        "o que atualizar no dashboard (dívidas, gastos, renda), e dúvidas. "
        "Não invente saldos. Se o arquivo for ilegível, diga."
    )
    texto_extra = _ler_texto_local(pasta, nomes)
    prompt = (
        f"{system}\n\n## Pedido do usuário\n{mensagem or '(sem texto)'}\n"
        f"\n## Arquivos nesta pasta\n{', '.join(nomes) if nomes else '(nenhum)'}\n"
        f"{texto_extra}"
    )
    parts: list[dict] = [{"text": prompt}]

    anexos = 0
    for nome in nomes:
        if anexos >= 4:
            break
        path = pasta / nome
        ext = path.suffix.lower()
        if ext not in IMAGE_EXT and ext not in DOC_EXT:
            continue
        data = path.read_bytes()
        if len(data) > 4_000_000:
            parts.append({
                "text": f"[arquivo {nome} grande demais para o protótipo — {len(data)} bytes]"
            })
            continue
        mime = MIME.get(ext, "application/octet-stream")
        parts.append({
            "inline_data": {
                "mime_type": mime,
                "data": base64.b64encode(data).decode("ascii"),
            }
        })
        anexos += 1
    return parts


def chamar_gemini(api_key: str, pasta: Path, nomes: list[str], mensagem: str) -> str:
    model = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent?key={api_key}"
    )
    body = {
        "contents": [{"role": "user", "parts": _partes_gemini(pasta, nomes, mensagem)}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 2048},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Gemini HTTP {e.code}: {err[:500]}") from e

    try:
        return raw["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError, TypeError) as e:
        raise RuntimeError(f"Resposta Gemini inesperada: {json.dumps(raw)[:400]}") from e


def chamar_groq(api_key: str, pasta: Path, nomes: list[str], mensagem: str) -> str:
    model = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")
    texto_extra = _ler_texto_local(pasta, nomes)
    prompt = (
        "Você é o agent financeiro pessoal do João. Responda em português, objetivo.\n\n"
        f"Pedido: {mensagem or '(sem texto)'}\n"
        f"Arquivos: {', '.join(nomes) if nomes else '(nenhum)'}\n"
        f"(Groq neste protótipo só lê texto/CSV; imagens/PDF ficam só listados.)\n"
        f"{texto_extra}"
    )
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.2,
        "max_tokens": 2048,
    }
    req = urllib.request.Request(
        "https://api.groq.com/openai/v1/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Groq HTTP {e.code}: {err[:500]}") from e
    return raw["choices"][0]["message"]["content"]


def resposta_offline(pasta: Path, nomes: list[str], mensagem: str) -> str:
    tipos: dict[str, int] = {}
    for n in nomes:
        ext = Path(n).suffix.lower() or "(sem ext)"
        tipos[ext] = tipos.get(ext, 0) + 1
    lista_tipos = ", ".join(f"{k}×{v}" for k, v in sorted(tipos.items())) or "nenhum arquivo"
    return (
        "### Modo fila (sem API key)\n\n"
        f"Pedido **salvo** em `{pasta.name}`.\n\n"
        f"- Arquivos: **{len(nomes)}** ({lista_tipos})\n"
        f"- Mensagem: {mensagem[:280] or '(vazia)'}\n\n"
        "Para o agent **ler de verdade** agora, cole uma chave gratuita na aba "
        "(Gemini recomendado — lê print/PDF).\n\n"
        "**Próximos passos manuais sugeridos:**\n"
        "1. Conferir se é extrato Nubank / Wise / AIB / payslip / print WhatsApp\n"
        "2. Atualizar planilha TSV ou `gastos.csv`\n"
        "3. Clicar **Atualizar dados do TSV** no painel\n"
    )


def processar_job(meta: dict, gemini_key: str = "", groq_key: str = "") -> dict:
    pasta = Path(meta["pasta"])
    nomes = list(meta.get("arquivos") or [])
    mensagem = meta.get("mensagem") or ""

    gemini_key = (gemini_key or os.environ.get("GEMINI_API_KEY", "")).strip()
    groq_key = (groq_key or os.environ.get("GROQ_API_KEY", "")).strip()

    try:
        if gemini_key:
            texto = chamar_gemini(gemini_key, pasta, nomes, mensagem)
            provedor = "gemini"
            status = "ok"
        elif groq_key:
            texto = chamar_groq(groq_key, pasta, nomes, mensagem)
            provedor = "groq"
            status = "ok"
        else:
            texto = resposta_offline(pasta, nomes, mensagem)
            provedor = "offline"
            status = "fila"
    except Exception as e:  # noqa: BLE001 — protótipo: mostra erro na UI
        texto = f"**Erro no agent:** {e}"
        provedor = "erro"
        status = "erro"

    meta = {
        **meta,
        "status": status,
        "provedor": provedor,
        "resposta": texto,
        "processado_em": datetime.now().isoformat(timespec="seconds"),
    }
    (pasta / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (pasta / "resposta.md").write_text(texto, encoding="utf-8")
    preview = {
        k: v for k, v in meta.items() if k != "resposta"
    }
    preview["resposta_preview"] = (texto or "")[:240]
    _append_job(preview)
    return meta
