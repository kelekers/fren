import random
import re

# Peta tombol berdekatan di keyboard QWERTY untuk typo realistis
QWERTY_NEIGHBORS = {
    "a": "qwsz", "b": "vghn", "c": "xdfv", "d": "serfcx", "e": "wsdr",
    "f": "drtgvc", "g": "ftyhbv", "h": "gyujnb", "i": "ujko", "j": "huikmn",
    "k": "jiolm", "l": "kop", "m": "njk", "n": "bhjm", "o": "iklp",
    "p": "ol", "q": "wa", "r": "edft", "s": "awedxz", "t": "rfgy",
    "u": "yhji", "v": "cfgb", "w": "qase", "x": "zsdc", "y": "tghu", "z": "asx",
}

CLOSING_PATTERNS = {
    "oke", "ok", "okee", "okke", "sip", "sipp", "siap", "siapp", "yokk", "yok",
    "wkwk", "wkwkwk", "haha", "hehe", "nggih", "makasih", "makasi", "ty", "thanks",
    "aman", "amann", "gas", "gass", "mantap", "mantapp", "nice", "bener", "riil",
}


def is_closing_message(text: str) -> bool:
    """Deteksi pesan penutup singkat yang wajar jika cuma di-react emoji."""
    cleaned = re.sub(r"[^a-zA-Z0-9\s]", "", text.lower()).strip()
    words = cleaned.split()
    if not words or len(words) > 3:
        return False
    return any(w in CLOSING_PATTERNS for w in words)


def pick_reaction_emoji(user_text: str) -> str | None:
    """Pilih emoji reaksi standar Telegram berdasarkan nuansa pesan user."""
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


def inject_typo_and_correction(bubbles: list[str], chance: float = 0.12) -> list[str]:
    """
    Dengan peluang tertentu, sisipkan 1 typo QWERTY di salah satu bubble
    lalu tambahkan bubble ralat (*kata_benar) tepat setelahnya.
    """
    if not bubbles or random.random() > chance:
        return bubbles

    # Pilih bubble terakhir atau acak yang punya kata cukup panjang (4-10 huruf)
    target_idx = random.randrange(len(bubbles))
    words = bubbles[target_idx].split(" ")
    eligible = [
        i for i, w in enumerate(words)
        if w.isalpha() and w.islower() and 4 <= len(w) <= 10
    ]
    if not eligible:
        return bubbles

    word_idx = random.choice(eligible)
    original_word = words[word_idx]

    # Pilih 1 huruf di tengah kata untuk diganti huruf tetangga QWERTY
    char_idx = random.randint(1, len(original_word) - 2)
    orig_char = original_word[char_idx]
    neighbors = QWERTY_NEIGHBORS.get(orig_char)
    if not neighbors:
        return bubbles

    typo_char = random.choice(neighbors)
    typo_word = original_word[:char_idx] + typo_char + original_word[char_idx + 1:]

    words[word_idx] = typo_word
    new_bubbles = list(bubbles)
    new_bubbles[target_idx] = " ".join(words)

    # Tambahkan bubble koreksi tepat setelah bubble yang typo
    correction = f"*{original_word}" if random.random() < 0.7 else f"{original_word}*"
    new_bubbles.insert(target_idx + 1, correction)
    return new_bubbles
