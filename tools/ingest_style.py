import argparse
import asyncio
import json
import re
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent))

from src.llm.router import LLMRouter

BANK_PATH = Path("src/llm/style_bank.json")

SCRUB_PROMPT = """
Kamu adalah editor dataset gaya bahasa chat Indonesia.
Diberikan beberapa pasang chat asli antara User dan Target.
Tugasmu:
1. Hapus atau ganti SEMUA nama orang asli, panggilan nama (seperti nama teman/dosen/asisten), NIM, nama kelompok, dan konteks terlalu pribadi menjadi netral (atau hapus panggilannya saja).
2. PERTAHANKAN 100% gaya ketik asli Target: pemanjangan huruf, slang, kapitalisasi, tanda baca, ritme pemecahan baris (\n), dan tawa (wkwk/hehe/dll).
3. Abaikan pasangan yang terlalu teknis/hanya kirim link/tidak ada gaya obrolannya.
4. Keluarkan HANYA JSON array valid tanpa teks tambahan:
[
  {"mood": "santai/bercanda/sambat/empati/kabar_baik", "user": "...", "fren": "..."}
]
""".strip()

WA_PATTERN = re.compile(r"^\d{1,2}/\d{1,2}/\d{2,4},\s+\d{1,2}:\d{2}\s+-\s+([^:]+):\s+(.*)$")
LINE_PATTERN = re.compile(r"^\d{1,2}:\d{2}\t([^\t]+)\t(.*)$")


def parse_chat_file(file_path: Path) -> list[tuple[str, str]]:
    """Parse export chat WA atau LINE menjadi daftar (pengirim, pesan)."""
    lines = file_path.read_text(encoding="utf-8-sig", errors="ignore").splitlines()
    raw_msgs: list[tuple[str, str]] = []

    for line in lines:
        m = WA_PATTERN.match(line) or LINE_PATTERN.match(line)
        if not m:
            continue
        sender, text = m.group(1).strip(), m.group(2).strip()
        if not text or "<Media omitted>" in text or "http://" in text or "https://" in text:
            continue
        if "This message was deleted" in text or "[Sticker]" in text or "end-to-end encrypted" in text:
            continue
        text = text.replace("<This message was edited>", "").strip()
        if len(text) > 160:
            continue
        raw_msgs.append((sender, text))

    # Gabungkan pesan beruntun dari pengirim yang sama menjadi 1 giliran (maks 3 baris)
    merged: list[tuple[str, str]] = []
    for sender, text in raw_msgs:
        if merged and merged[-1][0] == sender:
            parts = merged[-1][1].split("\n")
            if len(parts) < 3:
                merged[-1] = (sender, merged[-1][1] + "\n" + text)
        else:
            merged.append((sender, text))
    return merged


def extract_pairs(merged: list[tuple[str, str]], target_name: str, max_pairs: int = 80) -> list[dict]:
    pairs = []
    target_lower = target_name.lower()
    for i in range(len(merged) - 1):
        s1, t1 = merged[i]
        s2, t2 = merged[i + 1]
        if target_lower not in s1.lower() and target_lower in s2.lower():
            if len(t1) >= 4 and len(t2) >= 3:
                pairs.append({"user": t1, "fren": t2})
    if len(pairs) > max_pairs:
        step = max(1, len(pairs) // max_pairs)
        pairs = pairs[::step][:max_pairs]
    return pairs


async def main():
    parser = argparse.ArgumentParser(description="Olah export chat WA/LINE menjadi Style-RAG bersih.")
    parser.add_argument("--file", required=True, help="Path file export chat (misal: raw_chats/wa.txt)")
    parser.add_argument("--target", required=True, help="Nama pengirim yang gayanya ingin ditiru")
    parser.add_argument("--max", type=int, default=60, help="Maksimal pasangan dialog yang diproses")
    args = parser.parse_args()

    file_path = Path(args.file)
    if not file_path.exists():
        print(f"File tidak ditemukan: {file_path}")
        return

    merged = parse_chat_file(file_path)
    pairs = extract_pairs(merged, args.target, max_pairs=args.max)
    print(f"Ditemukan {len(pairs)} kandidat pasangan dialog untuk target '{args.target}'.")

    router = LLMRouter()
    cleaned_all: list[dict] = []

    # Proses per batch 10 pasang agar rapi dan aman dari batas token
    batch_size = 10
    for i in range(0, len(pairs), batch_size):
        batch = pairs[i:i + batch_size]
        payload = json.dumps(batch, ensure_ascii=False)
        raw, provider = await router.generate_raw(
            system_prompt=SCRUB_PROMPT,
            user_message=f"Bersihkan dan anonimkan batch berikut:\n{payload}",
            temperature=0.2,
            max_tokens=2048,
        )
        match = re.search(r"\[.*\]", raw, re.DOTALL)
        if not match:
            print(f"Batch {i//batch_size + 1} gagal di-parse ({provider}), skip.")
            continue
        try:
            items = json.loads(match.group(0))
            for it in items:
                if isinstance(it, dict) and it.get("user") and it.get("fren"):
                    cleaned_all.append({
                        "mood": str(it.get("mood", "santai")),
                        "user": str(it["user"]).strip(),
                        "fren": str(it["fren"]).strip(),
                    })
            print(f"Batch {i//batch_size + 1} selesai via {provider} (+{len(items)} contoh).")
        except Exception as e:
            print(f"Error JSON batch {i//batch_size + 1}: {e}")

    existing = json.loads(BANK_PATH.read_text(encoding="utf-8-sig")) if BANK_PATH.exists() else []
    seen = {item["user"].lower() for item in existing}
    added = 0
    for item in cleaned_all:
        if item["user"].lower() not in seen:
            existing.append(item)
            seen.add(item["user"].lower())
            added += 1

    BANK_PATH.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nSelesai! {added} contoh baru ditambahkan. Total sekarang: {len(existing)} contoh di {BANK_PATH}.")


if __name__ == "__main__":
    asyncio.run(main())
