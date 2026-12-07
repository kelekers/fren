import random
import re

CLOSING_PATTERNS = {
    "oke", "ok", "okee", "okke", "sip", "sipp", "siap", "siapp", "yokk", "yok",
    "wkwk", "wkwkwk", "haha", "hehe", "nggih", "makasih", "makasi", "ty", "thanks",
    "aman", "amann", "gas", "gass", "mantap", "mantapp", "nice", "bener", "riil",
}

# Kata slang/ekspresi yang tidak boleh di-typo biar tidak jadi aneh
SKIP_TYPO_WORDS = {
    "wkwk", "wkwkwk", "wkwkwkwk", "haha", "hahaha", "hehe", "hehehe",
    "anjay", "kocak", "gacor", "rispek", "walawe", "hadeu", "jujur", "riyal",
}


def is_closing_message(text: str) -> bool:
    cleaned = re.sub(r"[^a-zA-Z0-9\s]", "", text.lower()).strip()
    words = cleaned.split()
    if not words or len(words) > 3:
        return False
    return any(w in CLOSING_PATTERNS for w in words)


def pick_reaction_emoji(user_text: str) -> str | None:
    t = user_text.lower()
    if any(k in t for k in ["wkwk", "haha", "kocak", "ngakak", "aowk", "lucu"]):
        return "🤣"
    if any(k in t for k in ["makasih", "makasi", "thanks", "ty ", "tengku", "thank"]):
        return random.choice(["❤", "👍"])
    if any(k in t for k in ["capek", "pusing", "sedih", "stress", "demot", "nt", "sakit", "pilek"]):
        return "😭"
    if any(k in t for k in ["menang", "kelar", "selesai", "acc", "gacor", "berhasil"]):
        return random.choice(["🔥", "🎉"])
    if any(k in t for k in ["oke", "sip", "siap", "gas", "aman", "nggih", "yok"]):
        return random.choice(["👍", "🫡"])
    return None


def inject_smart_typo(bubbles: list[str], chance: float = 0.07) -> list[str]:
    """
    Sisipkan 1 typo natural (tukar 2 huruf bersebelahan) pada kata 5-10 huruf,
    lalu tambahkan bubble ralat (*kata_benar) tepat setelahnya.
    """
    if not bubbles or random.random() > chance:
        return bubbles

    target_idx = random.randrange(len(bubbles))
    words = bubbles[target_idx].split(" ")
    eligible = [
        i for i, w in enumerate(words)
        if w.isalpha() and w.islower() and 5 <= len(w) <= 10 and w not in SKIP_TYPO_WORDS
    ]
    if not eligible:
        return bubbles

    word_idx = random.choice(eligible)
    orig = words[word_idx]

    # Cari posisi 2 huruf bersebelahan yang berbeda di tengah kata
    swap_positions = [i for i in range(1, len(orig) - 2) if orig[i] != orig[i + 1]]
    if not swap_positions:
        return bubbles

    pos = random.choice(swap_positions)
    typo_word = orig[:pos] + orig[pos + 1] + orig[pos] + orig[pos + 2:]

    words[word_idx] = typo_word
    new_bubbles = list(bubbles)
    new_bubbles[target_idx] = " ".join(words)

    correction = f"*{orig}" if random.random() < 0.75 else f"{orig}*"
    new_bubbles.insert(target_idx + 1, correction)
    return new_bubbles
